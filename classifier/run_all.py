"""
classifier/run_all.py

Builds every card, runs Takeaways, and caches the payload in data/classifier.db (table classifier_cache),
keyed by a data build id (changes when features.db changes).

  python -m classifier.run_all              build (or load) and print a summary
  python -m classifier.run_all --verbose    print every intermediate step
  python -m classifier.run_all --force      ignore the cache
"""

import json
import os
import sqlite3
import sys
import time

from classifier import data as data_loader
from classifier import definitions as D
from classifier import general
from classifier import stats_toolkit
from classifier import takeaways
from classifier import validation
from classifier.modules import (champ_pool, death_cost, duels, fights, lead_conversion, objectives,
                                profile, session_tilt, spikes)

CACHE_DB = os.path.join(D.BASE_DIR, "data", "classifier.db")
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
    for module in MODULES + [takeaways, general, validation, stats_toolkit]:
        module.VERBOSE = flag


def build_payload():
    db = data_loader.open_db()
    game_rows = data_loader.load_game_rows(db)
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

    result = takeaways.build_takeaways(cards, main_role, role_games, lead_coefs, status, game_rows)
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


if __name__ == "__main__":
    set_verbose("--verbose" in sys.argv)
    wanted = None
    for arg in sys.argv[1:]:
        if not arg.startswith("--"):
            wanted = arg
    result = get_payload(wanted, force=("--force" in sys.argv))
    print("player:", result["header"]["player_folder"])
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
