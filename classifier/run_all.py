"""
classifier/run_all.py

Builds every card, runs Takeaways, and caches the payload in data/classifier.db (table classifier_cache),
keyed by a data build id (changes when features.db changes).

  python -m classifier.run_all              build (or load) and print a summary
  python -m classifier.run_all --verbose    print every intermediate step
  python -m classifier.run_all --force      ignore the cache
  python -m classifier.run_all <account> --audit   candidate funnel per module + audit/<account>_<date>.csv
"""

import csv
import json
import os
import sqlite3
import sys
import time

from classifier import data as data_loader
from classifier import definitions as D
from classifier import general
from classifier import metrics
from classifier import stats_toolkit
from classifier import takeaways
from classifier import validation
from classifier.modules import (champ_pool, death_cost, duels, fights, lead_conversion, objectives,
                                profile, session_tilt, spikes)

CACHE_DB = os.path.join(D.BASE_DIR, "data", "classifier.db")
DESCRIPTIVE_MODULES = ["death_cost", "objectives", "fights"]
MODULES = [duels, profile, lead_conversion, death_cost, session_tilt, champ_pool, spikes, objectives, fights]


def say(text):
    print("[run_all] " + text)


def data_build_id():
    """Changes whenever features.db is rebuilt."""
    stat = os.stat(D.FEATURES_DB)
    return "%d-%d-%d" % (stat.st_mtime_ns, stat.st_size, code_version())


def code_version():
    """Newest modified time of the classifier code (seconds), so editing the code invalidates cached payloads."""
    newest = 0
    here = os.path.dirname(os.path.abspath(__file__))
    for folder in [here, os.path.join(here, "modules")]:
        for name in os.listdir(folder):
            if name.endswith(".py"):
                mtime = int(os.stat(os.path.join(folder, name)).st_mtime)
                if mtime > newest:
                    newest = mtime
    return newest


def set_verbose(flag):
    for module in MODULES + [takeaways, general, validation, stats_toolkit, metrics]:
        module.VERBOSE = flag


def build_payload(drop_newest=0):
    """drop_newest: leave my newest N games (whole matches) out of the run (used by the stability check)."""
    db = data_loader.open_db()
    game_rows = data_loader.load_game_rows(db)
    D.EXCLUDED_MATCHES = set()
    if drop_newest > 0:
        mine = []
        for g in game_rows:
            if g["is_me"] == 1 and g.get("game_start") is not None:
                mine.append((g["game_start"], g["match_id"]))
        mine.sort(reverse=True)
        for start, match_id in mine[:drop_newest]:
            D.EXCLUDED_MATCHES.add(match_id)
        kept = []
        for g in game_rows:
            if g["match_id"] not in D.EXCLUDED_MATCHES:
                kept.append(g)
        game_rows = kept
        say("dropped my newest %d games (%d player-games removed)" % (drop_newest, len(D.EXCLUDED_MATCHES)))
    status = validation.load_feature_status()
    lead_coefs = validation.load_lead_model()
    main_role, role_games = data_loader.main_role(game_rows)
    header = data_loader.header_info(db, game_rows)
    header["main_role"] = main_role
    header["role_games"] = role_games
    header["build_id"] = data_build_id()
    header["player_folder"] = D.SUBJECT
    header["built_at"] = time.strftime("%Y-%m-%d %H:%M")

    cards = []
    for module in MODULES:
        say("running " + module.MODULE)
        cards = cards + module.run(db=db, game_rows=game_rows, status=status, other_cards=cards)
    say("%d cards" % len(cards))
    for card in cards:
        if card["module"] in DESCRIPTIVE_MODULES:
            card["caveats"] = list(card["caveats"]) + [
                "Descriptive: this card uses a window longer than 14 minutes, so Takeaways do not use it. Takeaways "
                "use the minute-14 versions of these measures."]
    # per-game metrics are added as columns after the cards exist (so the profile cards do not pick them up)
    say("computing per-game metrics, effect sizes and validation")
    extra_general = metrics.attach_all(game_rows, db, status)
    for card in cards:
        if card["module"] != "duels" or card["role"] == "ALL":
            continue
        st = status.get((card["role"], "duel_selection_14"))
        if st is not None and st.get("redundant"):
            card["why"] = list(card["why"]) + ["Mostly explained by being ahead in lane."]

    result = takeaways.build_takeaways(cards, main_role, role_games, lead_coefs, status, game_rows, extra_general)
    for item in metrics.comparison_items(game_rows):
        takeaways.audit_row(item, item["module"], item["feature"], item["role"], "comparison_only", status="info")
    db.close()
    return {"header": header, "cards": cards, "takeaways": result}


def open_cache():
    db = sqlite3.connect(CACHE_DB)
    columns = [r[1] for r in db.execute("PRAGMA table_info(classifier_cache)")]
    if columns and "player" not in columns:
        db.execute("DROP TABLE classifier_cache")          # old single-player layout
    db.execute("CREATE TABLE IF NOT EXISTS classifier_cache "
               "(player TEXT, build_id TEXT, payload TEXT, created TEXT, PRIMARY KEY (player, build_id))")
    return db


def player_labels():
    """{folder: 'Name#Tag'} from data/players/roster.json."""
    labels = {}
    path = os.path.join(D.BASE_DIR, "data", "players", "roster.json")
    if os.path.exists(path):
        with open(path) as f:
            for entry in json.load(f):
                folder = entry["name"].replace(" ", "-") + "_" + entry["tag"].lower()
                labels[folder] = entry["name"] + "#" + entry["tag"]
    return labels


DEFAULT_PLAYER = "Elder-Andre_jesus"


def list_players():
    """Accounts that have a features database, default account first."""
    labels = player_labels()
    found = []
    if os.path.isdir(D.FEATURES_DIR):
        for name in sorted(os.listdir(D.FEATURES_DIR)):
            if name.endswith(".db") and not os.path.exists(os.path.join(D.FEATURES_DIR, name + "-journal")):
                folder = name[:-3]
                found.append({"folder": folder, "label": labels.get(folder, folder)})
    found.sort(key=lambda p: (p["folder"] != DEFAULT_PLAYER, p["label"].lower()))
    return found


def get_payload(player=None, force=False):
    players = list_players()
    if player is None or player not in [p["folder"] for p in players]:
        player = players[0]["folder"] if players else None
    if player is None:
        raise RuntimeError("no features databases found; run python build_all_players.py")
    D.set_subject(player)
    build_id = data_build_id()
    cache = open_cache()
    if not force:
        row = cache.execute("SELECT payload FROM classifier_cache WHERE player = ? AND build_id = ?",
                            (player, build_id)).fetchone()
        if row is not None:
            cache.close()
            payload = json.loads(row[0])
            payload["players"] = players
            return payload
    payload = build_payload()
    payload["header"]["player_folder"] = player
    cache.execute("DELETE FROM classifier_cache WHERE player = ?", (player,))
    cache.execute("INSERT INTO classifier_cache VALUES (?,?,?,?)",
                  (player, build_id, json.dumps(payload), time.strftime("%Y-%m-%d %H:%M:%S")))
    cache.commit()
    cache.close()
    payload["players"] = players
    return payload


def cards_for_role(payload, role):
    """'ALL' shows only the general (all-roles) cards; a role shows only that role's cards."""
    cards = []
    for card in payload["cards"]:
        if card["role"] != role:
            continue
        cards.append(card)
    order = {"confirmed": 0, "leaning": 1, "not_enough": 2}
    cards.sort(key=lambda c: order.get(c["confidence"], 3))
    return cards


STABILITY_RUNS = [("seed1", 1, 0), ("seed2", 2, 0), ("seed3", 3, 0), ("seed4", 4, 0), ("seed5", 5, 0),
                  ("seed1-minus20", 1, 20)]
GROUPS = ["general_pro", "general_con", "role_pro", "role_con"]
GROUP_TITLE = {"general_pro": "GENERAL STRENGTHS", "general_con": "GENERAL IMPROVEMENTS",
               "role_pro": "ROLE STRENGTHS", "role_con": "ROLE IMPROVEMENTS"}


def item_name(t):
    return "%s [%s]" % (t["feature"], t["role"] if t["role"] else "ALL")


def run_stability(player, payload):
    """
    Runs the full takeaways 6 times (seeds 1-5, plus seed 1 with my newest 20 games left out) and judges every final
    item of `payload`: stability = runs where it lands in the same group / 6.
      >= 5/6 normal, 3-4/6 badge "Borderline", <= 2/6 dropped (reason "unstable").
    Edits payload["takeaways"] in place and returns the table (list of dicts).
    """
    saved_seed = D.RANDOM_SEED
    run_groups = []
    for label, seed, drop in STABILITY_RUNS:
        D.RANDOM_SEED = seed
        say("stability run %s (seed %d, drop newest %d)" % (label, seed, drop))
        result = build_payload(drop)
        groups = {}
        for t in result["takeaways"]["items"]:
            groups[item_name(t)] = t["group"]
        run_groups.append((label, groups))
    D.RANDOM_SEED = saved_seed
    D.EXCLUDED_MATCHES = set()

    table = []
    unstable = []
    kept_items = []
    for group in GROUPS:
        keep = []
        for t in payload["takeaways"][group]:
            name = item_name(t)
            same = 0
            missing = []
            for label, groups in run_groups:
                if groups.get(name) == group:
                    same += 1
                else:
                    missing.append(label)
            if same >= 5:
                action = "normal"
            elif same >= 3:
                action = "borderline"
                t["badge"] = "Borderline" if not t["badge"] else t["badge"] + " \u00b7 Borderline"
            else:
                action = "dropped: unstable"
            table.append({"item": name, "group": group, "stability": "%d/6" % same, "missing_runs": ";".join(missing),
                          "action": action})
            t["stability"] = "%d/6" % same
            if action.startswith("dropped"):
                unstable.append(t)
            else:
                keep.append(t)
                kept_items.append(t)
        payload["takeaways"][group] = keep
    payload["takeaways"]["items"] = kept_items
    payload["takeaways"]["stability"] = table
    payload["takeaways"]["unstable"] = unstable
    return table


def write_stability_csv(player, table):
    folder = os.path.join(D.BASE_DIR, "audit")
    if not os.path.isdir(folder):
        os.makedirs(folder)
    path = os.path.join(folder, "%s_stability.csv" % player)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["item", "group", "stability", "missing_runs", "action"])
        for row in table:
            writer.writerow([row["item"], row["group"], row["stability"], row["missing_runs"], row["action"]])
    return path


def write_takeaways_text(player, payload):
    """Every final takeaway as plain text (title, role, badge, description) so the wording can be read without a browser."""
    folder = os.path.join(D.BASE_DIR, "audit")
    if not os.path.isdir(folder):
        os.makedirs(folder)
    path = os.path.join(folder, "%s_takeaways.txt" % player)
    lines = []
    lines.append("Takeaways for %s (built %s)" % (player, payload["header"].get("built_at", "")))
    lines.append("")
    for group in GROUPS:
        lines.append("== " + GROUP_TITLE[group])
        if len(payload["takeaways"][group]) == 0:
            lines.append("(none)")
        for t in payload["takeaways"][group]:
            badge = ""
            if t["badge"]:
                badge = " [" + t["badge"] + "]"
            lines.append("- %s (%s)%s" % (t["title"], t["role_label"], badge))
            lines.append("  " + t["description"])
        lines.append("")
    if payload["takeaways"].get("session_rule"):
        lines.append("Session rule: " + payload["takeaways"]["session_rule"])
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


AUDIT_COLUMNS = ["module", "feature", "role", "z", "d", "d_source", "implied_d", "d_inc", "d_inc_lo", "d_inc_hi",
                 "delta_wr", "conf", "conf_method", "val_ci", "val_null", "val_time", "val_inc", "validated", "tier",
                 "own_p", "own_n", "own_time", "score", "status", "group", "concept", "redundant", "reason", "suspicious",
                 "note"]


def fmt_cell(value):
    if value is None:
        return ""
    if isinstance(value, float):
        return "%.3f" % value
    return str(value)


def print_audit(player):
    """Funnel table per module, then every candidate to audit/<account>_<date>.csv."""
    names = []
    for module in MODULES:
        names.append(module.MODULE)
    names.insert(0, "general")
    for row in takeaways.AUDIT_ROWS:
        if row["module"] not in names:
            names.append(row["module"])
    table = takeaways.audit_tables(names)
    print()
    print("%-16s %10s %10s %9s %7s %9s %8s  %s" % ("module", "candidates", "passed dir", "confirmed", "likely",
                                                     "relative", "in slots", "group"))
    for line in table:
        print("%-16s %10d %10d %9d %7d %9d %8d  %s" % (line["module"], line["candidates"], line["passed_direction"],
                                                       line["confirmed"], line["likely"], line["relative"],
                                                       line["slots"], ", ".join(line["groups"])))
    print()
    for line in table:
        if line["candidates"] == 0:
            info = takeaways.AUDIT_INFO.get(line["module"], {"cards": 0, "with_inputs": 0})
            print("note: %s has no candidates (%d cards, %d carry takeaway inputs)"
                  % (line["module"], info["cards"], info["with_inputs"]))
    print()
    print("per-game metric coverage (games with a value):")
    for name in sorted(metrics.COVERAGE):
        print("  %-22s mine %4d  pool %5d" % (name, metrics.COVERAGE[name]["mine"], metrics.COVERAGE[name]["pool"]))
    print()
    print("validation of per-game metrics (role rows): ci / null / time / inc -> validated")
    for row in takeaways.AUDIT_ROWS:
        if row["role"] == "ALL" or row["val_ci"] == "":
            continue
        if row["feature"] not in D.METRIC_INFO and row["feature"] not in D.COMPARISON_METRICS:
            continue
        print("  %-20s %-8s d %-6s d_inc %-6s [%s, %s]  %s / %s / %s / %s -> %s" % (
            row["feature"], row["role"], fmt_cell(row["d"]), fmt_cell(row["d_inc"]), fmt_cell(row["d_inc_lo"]),
            fmt_cell(row["d_inc_hi"]), row["val_ci"], row["val_null"], row["val_time"], row["val_inc"], row["validated"]))
    print()
    print("drop reasons:")
    counts = {}
    for row in takeaways.AUDIT_ROWS:
        if row["status"] != "dropped":
            continue
        key = (row["module"], row["reason"])
        counts[key] = counts.get(key, 0) + 1
    for key in sorted(counts):
        print("  %-16s %-16s %d" % (key[0], key[1], counts[key]))

    folder = os.path.join(D.BASE_DIR, "audit")
    if not os.path.isdir(folder):
        os.makedirs(folder)
    path = os.path.join(folder, "%s_%s.csv" % (player, time.strftime("%Y-%m-%d")))
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(AUDIT_COLUMNS)
        for row in takeaways.AUDIT_ROWS:
            cells = []
            for column in AUDIT_COLUMNS:
                cells.append(fmt_cell(row.get(column)))
            writer.writerow(cells)
    print()
    print("wrote %d rows to %s" % (len(takeaways.AUDIT_ROWS), path))
    print()
    print("suspicious rows (implied_d > %.2f or |delta_wr| > %.0f):" % (takeaways.SUSPICIOUS_D, takeaways.SUSPICIOUS_DELTA))
    flagged = 0
    for row in takeaways.AUDIT_ROWS:
        if not row["suspicious"]:
            continue
        flagged += 1
        print("  %-8s %-20s %-8s z %s d %s implied_d %s delta_wr %s conf %s (%s) d_source: %s"
              % (row["module"], row["feature"], row["role"], fmt_cell(row["z"]), fmt_cell(row["d"]),
                 fmt_cell(row["implied_d"]), fmt_cell(row["delta_wr"]), fmt_cell(row["conf"]), row["conf_method"],
                 row["d_source"]))
    if flagged == 0:
        print("  none")


if __name__ == "__main__":
    set_verbose("--verbose" in sys.argv)
    wanted = None
    for arg in sys.argv[1:]:
        if not arg.startswith("--"):
            wanted = arg
    result = get_payload(wanted, force=("--force" in sys.argv or "--audit" in sys.argv or "--stability" in sys.argv))
    print("player:", result["header"]["player_folder"])
    if "--audit" in sys.argv:
        print_audit(result["header"]["player_folder"])
        print("wrote", write_takeaways_text(result["header"]["player_folder"], result))
        sys.exit(0)
    if "--stability" in sys.argv:
        player_folder = result["header"]["player_folder"]
        D.set_subject(player_folder)
        table = run_stability(player_folder, result)
        print()
        print("%-40s %-12s %-9s %-12s %s" % ("item", "group", "stability", "action", "missing from runs"))
        for row in table:
            print("%-40s %-12s %-9s %-12s %s" % (row["item"], row["group"], row["stability"], row["action"],
                                                  row["missing_runs"]))
        print("wrote", write_stability_csv(player_folder, table))
        print("wrote", write_takeaways_text(player_folder, result))
        # store the filtered payload so the dashboard shows the same takeaways (the cache key is unchanged)
        stored = dict(result)
        stored.pop("players", None)
        cache = open_cache()
        cache.execute("DELETE FROM classifier_cache WHERE player = ?", (player_folder,))
        cache.execute("INSERT INTO classifier_cache VALUES (?,?,?,?)",
                      (player_folder, data_build_id(), json.dumps(stored), time.strftime("%Y-%m-%d %H:%M:%S")))
        cache.commit()
        cache.close()
        sys.exit(0)
    print()
    for card in result["cards"]:
        print("%-8s %-8s %-28s %s" % (card["role"], card["module"], card["label"], card["confidence"]))
    for name in ["general_pro", "general_con", "role_pro", "role_con"]:
        print("\n== " + name.upper())
        for t in result["takeaways"][name]:
            badge = "  [" + t["badge"] + "]" if t["badge"] else ""
            print("- %s (%s)%s %+.1f pp score %.2f conf %.2f\n    %s" % (
                t["title"], t["role_label"], badge, t["delta_wr"], t["score"], t["conf"], t["description"]))
    if result["takeaways"]["session_rule"]:
        print("\nSession rule: " + result["takeaways"]["session_rule"])
