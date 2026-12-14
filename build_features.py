"""
build_features.py

Builds data/features.db from data/league.db, following docs/new_variables_ideas.

  - league.db is opened read-only and never changed. Raw JSON is never touched.
  - Every variable is measured at a fixed clock time (10 and 14 min) or from timeline events.
  - Diffs are against the lane opponent (same teamPosition, other team).
  - Missing challenges stay NULL. Zero-denominator shares stay NULL (the model step decides what to do).
  - No PUUIDs or names are stored: other players only exist as (match_id, participant_id) rows.

Run:  python build_features.py [player_folder]     then:  python analyze_features.py
  player_folder is the "subject" of the whole analysis (default Elder-Andre_jesus). Only that account gets
  is_me = 1 here; other tracked accounts count as ordinary players in the comparison pool, so the
  "your layer" results are never a mix of several accounts.
"""

import json
import warnings
warnings.filterwarnings("ignore")
import math
import os
import sqlite3
import sys

os.chdir(os.path.dirname(os.path.abspath(__file__)))

SRC = "data/league.db"
OUT = os.environ.get("FEATURES_DB", "data/features.db")
SUBJECT = sys.argv[1] if len(sys.argv) > 1 else "Elder-Andre_jesus"

ROLES = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]
MIN14 = 840000
MIN10 = 600000
MAP_MAX = 14800.0

# Lane zones (doc: rough polygons on the 0..14800 map). Check with the death map before trusting.
def in_top_lane(x, y):
    return x < 2500 or y > 12300


def in_bot_lane(x, y):
    return x > 12300 or y < 2500


def in_mid_lane(x, y):
    return abs(y - x) < 900


def own_lane_zone(role, x, y):
    """True/False, or None when the role has no lane (jungle)."""
    if role == "TOP":
        return in_top_lane(x, y)
    if role == "MIDDLE":
        return in_mid_lane(x, y)
    if role in ("BOTTOM", "UTILITY"):
        return in_bot_lane(x, y)
    return None


def side_of_map(team_id, x, y):
    """'own', 'enemy' or 'river' using the river line x + y = 14800."""
    d = (x + y) - MAP_MAX
    if abs(d) < 1200:
        return "river"
    blue_side = d < 0
    if team_id == 100:
        return "own" if blue_side else "enemy"
    return "own" if not blue_side else "enemy"


def zone_name(team_id, x, y):
    side = side_of_map(team_id, x, y)
    if side == "river":
        return "river"
    if side == "own":
        return "own half"
    if in_top_lane(x, y) or in_bot_lane(x, y) or in_mid_lane(x, y):
        return "enemy half"
    return "enemy jungle"


def say(text):
    print(text)
    sys.stdout.flush()


def jload(text):
    if text is None:
        return []
    return json.loads(text)


def dist(ax, ay, bx, by):
    return math.hypot(ax - bx, ay - by)


# ---------------------------------------------------------------
# Output schema
# ---------------------------------------------------------------
SCHEMA = """
CREATE TABLE lane_opponent (match_id TEXT, participant_id INTEGER, opp_participant_id INTEGER,
    PRIMARY KEY (match_id, participant_id));
CREATE TABLE frame_snapshots (match_id TEXT, participant_id INTEGER, t INTEGER,
    total_gold INTEGER, xp INTEGER, level INTEGER, minions_killed INTEGER, jungle_minions_killed INTEGER,
    cs INTEGER, x INTEGER, y INTEGER, opp_participant_id INTEGER,
    gold_diff INTEGER, xp_diff INTEGER, level_diff INTEGER, cs_diff INTEGER,
    PRIMARY KEY (match_id, participant_id, t));
CREATE TABLE deaths_classified (match_id TEXT, participant_id INTEGER, minute REAL, timestamp_ms INTEGER,
    x INTEGER, y INTEGER, n_enemies INTEGER, jungler_involved INTEGER, zone TEXT,
    gold_diff_prev_frame INTEGER, team_gold_diff_prev_frame INTEGER, objective_lost_60s INTEGER,
    is_gank_death INTEGER);
CREATE TABLE duels_v2 (match_id TEXT, event_index INTEGER, timestamp_ms INTEGER, minute REAL,
    winner_id INTEGER, loser_id INTEGER, tower_assisted INTEGER, level_diff INTEGER, gold_diff INTEGER,
    zone TEXT, p_win_winner REAL);
CREATE TABLE objective_presence (match_id TEXT, participant_id INTEGER, objective_event_index INTEGER,
    monster_type TEXT, minute REAL, present INTEGER);
CREATE TABLE offlane_takedowns (match_id TEXT, participant_id INTEGER, event_index INTEGER,
    minute REAL, kind TEXT, x INTEGER, y INTEGER, outside_own_lane INTEGER, in_top_or_bot_zone INTEGER);
CREATE TABLE first_back (match_id TEXT, participant_id INTEGER, timestamp_ms INTEGER, items_in_window INTEGER);
CREATE TABLE champ_comfort (match_id TEXT, participant_id INTEGER, prior_games INTEGER);
CREATE TABLE team_gold_curve (match_id TEXT, team_id INTEGER, frame_index INTEGER, team_gold INTEGER, gold_diff INTEGER);
CREATE TABLE team_gold_summary (match_id TEXT, team_id INTEGER, max_lead INTEGER, max_lead_minute INTEGER,
    max_deficit INTEGER, max_deficit_minute INTEGER, won INTEGER, threw INTEGER, comeback INTEGER);
CREATE TABLE fights (match_id TEXT, fight_id INTEGER, start_ms INTEGER, end_ms INTEGER, deaths INTEGER,
    kind TEXT, participants_json TEXT);
CREATE TABLE duel_model (term TEXT PRIMARY KEY, value REAL, n_rows INTEGER);
CREATE TABLE feature_meta (feature TEXT PRIMARY KEY, tier TEXT, description TEXT, source TEXT);
CREATE TABLE build_notes (note TEXT);
"""


def main():
    say("=== build_features.py ===")
    if not os.path.exists(SRC):
        print("FATAL: run build_db.py first")
        sys.exit(1)
    src = sqlite3.connect("file:" + os.path.abspath(SRC).replace("\\", "/") + "?mode=ro", uri=True)
    src.row_factory = sqlite3.Row

    for suffix in ("", "-journal"):
        if os.path.exists(OUT + suffix):
            os.remove(OUT + suffix)
    out = sqlite3.connect(OUT)
    out.executescript(SCHEMA)
    notes = []

    # ---- matches and participants (hygiene)
    matches = {}
    for r in src.execute("SELECT match_id, game_duration, game_start_timestamp, patch, queue_id FROM matches"):
        matches[r["match_id"]] = dict(r)

    parts = {}   # match_id -> {pid: dict}
    for r in src.execute(
            "SELECT match_id, participant_id, team_id, team_position, champion_name, is_me, player_folder, win, puuid, "
            "game_ended_in_early_surrender, team_early_surrendered, vision_wards_bought_in_game, "
            "total_damage_dealt_to_champions, gold_earned, total_enemy_jungle_minions_killed, "
            "summoner1_id, summoner1_casts, summoner2_id, summoner2_casts FROM participants"):
        parts.setdefault(r["match_id"], {})[r["participant_id"]] = dict(r)

    challenges = {}  # (match_id, pid) -> {name: value}
    for r in src.execute("SELECT match_id, participant_id, challenge_name, value FROM participant_challenges"):
        challenges.setdefault((r["match_id"], r["participant_id"]), {})[r["challenge_name"]] = r["value"]

    # eligibility: drop remakes and rows without a usable role / lane opponent
    eligible = {}   # (match_id, pid) -> bool
    drop_remake = 0
    for mid, plist in parts.items():
        m = matches[mid]
        remake = m["game_duration"] < 300 or any(
            p["game_ended_in_early_surrender"] == 1 for p in plist.values())
        if remake:
            drop_remake += 1
        counts = {}
        for p in plist.values():
            if p["team_position"] in ROLES:
                counts[(p["team_position"], p["team_id"])] = counts.get((p["team_position"], p["team_id"]), 0) + 1
        for pid, p in plist.items():
            ok = not remake and p["team_position"] in ROLES
            if ok:
                other_team = 200 if p["team_id"] == 100 else 100
                ok = counts.get((p["team_position"], p["team_id"]), 0) == 1 and \
                    counts.get((p["team_position"], other_team), 0) == 1
            eligible[(mid, pid)] = ok
    notes.append("remake matches dropped: " + str(drop_remake))
    notes.append("player rows with no usable role or lane opponent: " +
                 str(sum(1 for v in eligible.values() if not v)))

    # ---- 1. lane_opponent
    opp = {}   # (mid, pid) -> opp pid
    for mid, plist in parts.items():
        for pid, p in plist.items():
            if p["team_position"] not in ROLES:
                continue
            found = [q["participant_id"] for q in plist.values()
                     if q["team_position"] == p["team_position"] and q["team_id"] != p["team_id"]]
            if len(found) == 1:
                opp[(mid, pid)] = found[0]
                out.execute("INSERT INTO lane_opponent VALUES (?, ?, ?)", (mid, pid, found[0]))
    say("lane_opponent: " + str(len(opp)) + " rows")

    # ---- load frames
    frames = {}   # mid -> {frame_index: {pid: row dict}}
    for r in src.execute("SELECT match_id, frame_index, timestamp_ms, participant_id, total_gold, xp, level, "
                         "minions_killed, jungle_minions_killed, x, y FROM timeline_frames"):
        frames.setdefault(r["match_id"], {}).setdefault(r["frame_index"], {})[r["participant_id"]] = dict(r)

    events = {}   # mid -> list of dict (ordered)
    for r in src.execute("SELECT match_id, event_index, timestamp_ms, type, participant_id, killer_id, victim_id, "
                         "assisting_participant_ids_json, x, y, team_id, killer_team_id, monster_type, "
                         "building_type, item_id, victim_damage_received_json, creator_id "
                         "FROM timeline_events WHERE type IN ('CHAMPION_KILL','ELITE_MONSTER_KILL','BUILDING_KILL',"
                         "'TURRET_PLATE_DESTROYED','ITEM_PURCHASED','WARD_PLACED','WARD_KILL') ORDER BY match_id, event_index"):
        events.setdefault(r["match_id"], []).append(dict(r))

    # ---- 2. frame_snapshots at t = 10 and 14
    snap = {}   # (mid, pid, t) -> dict
    for mid, fr in frames.items():
        for t in (10, 14):
            if t not in fr:
                continue
            stamp = None
            for pid, row in fr[t].items():
                stamp = row["timestamp_ms"]
            for pid, row in fr[t].items():
                cs = (row["minions_killed"] or 0) + (row["jungle_minions_killed"] or 0)
                snap[(mid, pid, t)] = {
                    "total_gold": row["total_gold"], "xp": row["xp"], "level": row["level"],
                    "minions_killed": row["minions_killed"], "jungle_minions_killed": row["jungle_minions_killed"],
                    "cs": cs, "x": row["x"], "y": row["y"]}
    for (mid, pid, t), s in snap.items():
        o = opp.get((mid, pid))
        d = {"gold_diff": None, "xp_diff": None, "level_diff": None, "cs_diff": None}
        if o is not None and (mid, o, t) in snap:
            so = snap[(mid, o, t)]
            d = {"gold_diff": s["total_gold"] - so["total_gold"], "xp_diff": s["xp"] - so["xp"],
                 "level_diff": s["level"] - so["level"], "cs_diff": s["cs"] - so["cs"]}
        s.update(d)
        s["opp"] = o
        out.execute("INSERT INTO frame_snapshots VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (mid, pid, t, s["total_gold"], s["xp"], s["level"], s["minions_killed"],
                     s["jungle_minions_killed"], s["cs"], s["x"], s["y"], o,
                     d["gold_diff"], d["xp_diff"], d["level_diff"], d["cs_diff"]))
    say("frame_snapshots: " + str(len(snap)) + " rows")

    # helper: gold of a participant at a frame
    def gold_at(mid, frame_index, pid):
        fr = frames.get(mid, {}).get(frame_index)
        if fr is None or pid not in fr:
            return None
        return fr[pid]["total_gold"]

    def level_at(mid, frame_index, pid):
        fr = frames.get(mid, {}).get(frame_index)
        if fr is None or pid not in fr:
            return None
        return fr[pid]["level"]

    def team_gold(mid, frame_index, team_id):
        fr = frames.get(mid, {}).get(frame_index)
        if fr is None:
            return None
        total = 0
        for pid, row in fr.items():
            if parts[mid].get(pid, {}).get("team_id") == team_id:
                total += row["total_gold"]
        return total

    # ---- 9. team_gold_curve / summary
    team_summary = {}
    for mid, fr in frames.items():
        if mid not in parts:
            continue
        diffs = {100: [], 200: []}
        for fi in sorted(fr.keys()):
            g100 = team_gold(mid, fi, 100)
            g200 = team_gold(mid, fi, 200)
            out.execute("INSERT INTO team_gold_curve VALUES (?,?,?,?,?)", (mid, 100, fi, g100, g100 - g200))
            out.execute("INSERT INTO team_gold_curve VALUES (?,?,?,?,?)", (mid, 200, fi, g200, g200 - g100))
            diffs[100].append((fi, g100 - g200))
            diffs[200].append((fi, g200 - g100))
        winners = {}
        for p in parts[mid].values():
            winners[p["team_id"]] = p["win"]
        for team_id in (100, 200):
            series = diffs[team_id]
            if not series:
                continue
            best = max(series, key=lambda a: a[1])
            worst = min(series, key=lambda a: a[1])
            won = winners.get(team_id)
            max_lead = best[1] if best[1] > 0 else 0
            max_def = -worst[1] if worst[1] < 0 else 0
            threw = 1 if (won == 0 and best[1] >= 3000) else 0
            comeback = 1 if (won == 1 and worst[1] <= -3000) else 0
            team_summary[(mid, team_id)] = (max_lead, max_def)
            out.execute("INSERT INTO team_gold_summary VALUES (?,?,?,?,?,?,?,?,?)",
                        (mid, team_id, max_lead, best[0], max_def, worst[0], won, threw, comeback))

    # ---- 3. deaths_classified
    deaths_by = {}   # (mid, pid) -> list of dict
    for mid, evs in events.items():
        if mid not in parts:
            continue
        plist = parts[mid]
        for e in evs:
            if e["type"] != "CHAMPION_KILL":
                continue
            victim = e["victim_id"]
            if victim not in plist:
                continue
            my_team = plist[victim]["team_id"]
            killer = e["killer_id"]
            assists = jload(e["assisting_participant_ids_json"])
            enemy_ids = []
            if killer in plist and plist[killer]["team_id"] != my_team:
                enemy_ids.append(killer)
            for a in assists:
                if a in plist and plist[a]["team_id"] != my_team:
                    enemy_ids.append(a)
            jung = 1 if any(plist[i]["team_position"] == "JUNGLE" for i in enemy_ids) else 0
            ts = e["timestamp_ms"]
            prev_frame = int(ts // 60000)
            o = opp.get((mid, victim))
            gd = None
            if o is not None:
                a, b = gold_at(mid, prev_frame, victim), gold_at(mid, prev_frame, o)
                if a is not None and b is not None:
                    gd = a - b
            tg_me, tg_en = team_gold(mid, prev_frame, my_team), team_gold(mid, prev_frame, 200 if my_team == 100 else 100)
            tgd = None if tg_me is None or tg_en is None else tg_me - tg_en
            lost = 0
            for e2 in evs:
                if e2["timestamp_ms"] <= ts or e2["timestamp_ms"] > ts + 60000:
                    continue
                if e2["type"] == "ELITE_MONSTER_KILL" and e2["killer_team_id"] not in (None, my_team):
                    lost = 1
                    break
                if e2["type"] == "BUILDING_KILL" and e2["team_id"] == my_team:
                    lost = 1
                    break
            x, y = e["x"], e["y"]
            zone = zone_name(my_team, x, y) if x is not None else None
            gank = 1 if (ts < MIN14 and (len(enemy_ids) >= 2 or jung == 1)) else 0
            row = {"minute": ts / 60000.0, "ts": ts, "x": x, "y": y, "n_enemies": len(enemy_ids),
                   "jung": jung, "zone": zone, "gd": gd, "tgd": tgd, "lost": lost, "gank": gank}
            deaths_by.setdefault((mid, victim), []).append(row)
            out.execute("INSERT INTO deaths_classified VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (mid, victim, row["minute"], ts, x, y, len(enemy_ids), jung, zone, gd, tgd, lost, gank))
    say("deaths_classified: " + str(sum(len(v) for v in deaths_by.values())) + " rows")

    # ---- 4. duels_v2 (rows first, model after)
    duel_rows = []   # dicts
    for mid, evs in events.items():
        if mid not in parts:
            continue
        plist = parts[mid]
        for e in evs:
            if e["type"] != "CHAMPION_KILL":
                continue
            k, v = e["killer_id"], e["victim_id"]
            if k not in plist or v not in plist or plist[k]["team_id"] == plist[v]["team_id"]:
                continue
            assists = jload(e["assisting_participant_ids_json"])
            if len(assists) > 0:
                continue   # not a 1v1
            received = jload(e["victim_damage_received_json"])
            tower = 1 if any(x.get("type") == "TOWER" for x in received) else 0
            ts = e["timestamp_ms"]
            pf = int(ts // 60000)
            lk, lv = level_at(mid, pf, k), level_at(mid, pf, v)
            gk, gv = gold_at(mid, pf, k), gold_at(mid, pf, v)
            lvl = None if lk is None or lv is None else lk - lv
            gd = None if gk is None or gv is None else gk - gv
            zone = zone_name(plist[v]["team_id"], e["x"], e["y"]) if e["x"] is not None else None
            duel_rows.append({"mid": mid, "idx": e["event_index"], "ts": ts, "winner": k, "loser": v,
                              "tower": tower, "lvl": lvl, "gd": gd, "zone": zone})
    # expected-win model on strict duels, both perspectives (winner row y=1, mirror row y=0)
    strict = [d for d in duel_rows if d["tower"] == 0 and d["lvl"] is not None and d["gd"] is not None]
    beta = (0.0, 0.0, 0.0)
    try:
        import numpy as np
        from sklearn.linear_model import LogisticRegression
        X = []
        y = []
        for d in strict:
            X.append([d["lvl"], d["gd"] / 1000.0])
            y.append(1)
            X.append([-d["lvl"], -d["gd"] / 1000.0])
            y.append(0)
        model = LogisticRegression(C=1e6, max_iter=1000)
        model.fit(np.array(X, dtype=float), np.array(y))
        beta = (float(model.intercept_[0]), float(model.coef_[0][0]), float(model.coef_[0][1]))
    except Exception as problem:   # sklearn missing
        notes.append("duel model not fitted: " + str(problem))
    out.execute("INSERT INTO duel_model VALUES ('intercept', ?, ?)", (beta[0], len(strict) * 2))
    out.execute("INSERT INTO duel_model VALUES ('level_diff', ?, ?)", (beta[1], len(strict) * 2))
    out.execute("INSERT INTO duel_model VALUES ('gold_diff_per_1000', ?, ?)", (beta[2], len(strict) * 2))
    say("duel model on " + str(len(strict)) + " strict duels: " + str([round(b, 3) for b in beta]))

    def p_win(lvl, gd):
        z = beta[0] + beta[1] * lvl + beta[2] * gd / 1000.0
        return 1.0 / (1.0 + math.exp(-z))

    duels_of = {}   # (mid, pid) -> list of (y, p, minute)
    for d in duel_rows:
        p = None
        if d["tower"] == 0 and d["lvl"] is not None and d["gd"] is not None:
            p = p_win(d["lvl"], d["gd"])
            duels_of.setdefault((d["mid"], d["winner"]), []).append((1, p, d["ts"]))
            duels_of.setdefault((d["mid"], d["loser"]), []).append((0, 1 - p, d["ts"]))
        out.execute("INSERT INTO duels_v2 VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (d["mid"], d["idx"], d["ts"], d["ts"] / 60000.0, d["winner"], d["loser"], d["tower"],
                     d["lvl"], d["gd"], d["zone"], p))

    # ---- 5. objective_presence + obj_share inputs
    OBJ_TYPES = ("DRAGON", "HORDE", "RIFTHERALD", "BARON_NASHOR")
    presence = {}      # (mid, pid) -> [present, total]
    team_obj_before20 = {}   # (mid, team) -> count of dragons/grubs/heralds before 20:00
    for mid, evs in events.items():
        if mid not in parts:
            continue
        plist = parts[mid]
        for e in evs:
            if e["type"] != "ELITE_MONSTER_KILL" or e["monster_type"] not in OBJ_TYPES:
                continue
            team = e["killer_team_id"]
            if team is None:
                continue
            if e["monster_type"] != "BARON_NASHOR" and e["timestamp_ms"] < 1200000:
                team_obj_before20[(mid, team)] = team_obj_before20.get((mid, team), 0) + 1
            assists = jload(e["assisting_participant_ids_json"])
            pit_x, pit_y = e["x"], e["y"]
            fi = int(round(e["timestamp_ms"] / 60000.0))
            for pid, p in plist.items():
                if p["team_id"] != team:
                    continue
                present = 1 if (e["killer_id"] == pid or pid in assists) else 0
                if not present and pit_x is not None:
                    fr = frames.get(mid, {}).get(fi) or frames.get(mid, {}).get(fi - 1)
                    if fr and pid in fr and fr[pid]["x"] is not None:
                        if dist(fr[pid]["x"], fr[pid]["y"], pit_x, pit_y) <= 3000:
                            present = 1
                rec = presence.setdefault((mid, pid), [0, 0])
                rec[0] += present
                rec[1] += 1
                out.execute("INSERT INTO objective_presence VALUES (?,?,?,?,?,?)",
                            (mid, pid, e["event_index"], e["monster_type"], e["timestamp_ms"] / 60000.0, present))

    # ---- 6. offlane takedowns, early takedowns, solo-lane kills
    takedown14 = {}   # (mid, pid) -> dict counts
    for mid, evs in events.items():
        if mid not in parts:
            continue
        plist = parts[mid]
        for e in evs:
            if e["type"] != "CHAMPION_KILL" or e["timestamp_ms"] >= MIN14:
                continue
            involved = []
            if e["killer_id"] in plist:
                involved.append((e["killer_id"], "kill"))
            for a in jload(e["assisting_participant_ids_json"]):
                if a in plist:
                    involved.append((a, "assist"))
            for pid, kind in involved:
                x, y = e["x"], e["y"]
                role = plist[pid]["team_position"]
                outside = None
                tb = None
                if x is not None:
                    z = own_lane_zone(role, x, y)
                    outside = None if z is None else (0 if z else 1)
                    tb = 1 if (in_top_lane(x, y) or in_bot_lane(x, y)) else 0
                rec = takedown14.setdefault((mid, pid), {"all": 0, "outside": 0, "topbot": 0})
                rec["all"] += 1
                if outside == 1:
                    rec["outside"] += 1
                if tb == 1:
                    rec["topbot"] += 1
                out.execute("INSERT INTO offlane_takedowns VALUES (?,?,?,?,?,?,?,?,?)",
                            (mid, pid, e["event_index"], e["timestamp_ms"] / 60000.0, kind, x, y, outside, tb))

    # ---- wards before 14:00
    wards14 = {}
    wardkills14 = {}
    for mid, evs in events.items():
        for e in evs:
            if e["timestamp_ms"] >= MIN14:
                continue
            if e["type"] == "WARD_PLACED" and e["creator_id"]:
                wards14[(mid, e["creator_id"])] = wards14.get((mid, e["creator_id"]), 0) + 1
            if e["type"] == "WARD_KILL" and e["killer_id"]:
                wardkills14[(mid, e["killer_id"])] = wardkills14.get((mid, e["killer_id"]), 0) + 1

    # ---- plates before 14:00
    plates14 = {}
    for mid, evs in events.items():
        for e in evs:
            if e["type"] == "TURRET_PLATE_DESTROYED" and e["timestamp_ms"] < MIN14 and e["killer_id"]:
                plates14[(mid, e["killer_id"])] = plates14.get((mid, e["killer_id"]), 0) + 1

    # ---- 7. first_back
    first_back = {}
    for mid, evs in events.items():
        if mid not in parts:
            continue
        buys = {}
        for e in evs:
            if e["type"] == "ITEM_PURCHASED" and e["participant_id"] in parts[mid] and e["timestamp_ms"] > 90000:
                buys.setdefault(e["participant_id"], []).append(e["timestamp_ms"])
        for pid, stamps in buys.items():
            first = min(stamps)
            n_window = sum(1 for s in stamps if s <= first + 30000)
            first_back[(mid, pid)] = first
            out.execute("INSERT INTO first_back VALUES (?,?,?,?)", (mid, pid, first, n_window))

    # ---- 8. champ_comfort (running count by puuid + champion; puuids are not stored)
    comfort = {}
    seen = {}
    order = sorted(matches.keys(), key=lambda m: matches[m]["game_start_timestamp"])
    for mid in order:
        for pid, p in parts.get(mid, {}).items():
            key = (p["puuid"], p["champion_name"])
            comfort[(mid, pid)] = seen.get(key, 0)
            out.execute("INSERT INTO champ_comfort VALUES (?,?,?)", (mid, pid, comfort[(mid, pid)]))
        for pid, p in parts.get(mid, {}).items():
            key = (p["puuid"], p["champion_name"])
            seen[key] = seen.get(key, 0) + 1

    # ---- 10. fights
    fight_in = {}    # (mid, pid) -> set of fight ids (teamfights only)
    team_fights = {}  # (mid, team) -> set of fight ids with any member of team involved
    for mid, evs in events.items():
        if mid not in parts:
            continue
        plist = parts[mid]
        kills = [e for e in evs if e["type"] == "CHAMPION_KILL" and e["x"] is not None]
        kills.sort(key=lambda e: e["timestamp_ms"])
        clusters = []
        for e in kills:
            placed = False
            for c in clusters:
                last = c[-1]
                if e["timestamp_ms"] - last["timestamp_ms"] <= 15000 and \
                        any(dist(e["x"], e["y"], o["x"], o["y"]) <= 2500 for o in c):
                    c.append(e)
                    placed = True
                    break
            if not placed:
                clusters.append([e])
        fid = 0
        for c in clusters:
            kind = "teamfight" if len(c) >= 3 else ("skirmish" if len(c) == 2 else "pick")
            members = set()
            for e in c:
                for pid in [e["killer_id"], e["victim_id"]] + jload(e["assisting_participant_ids_json"]):
                    if pid in plist:
                        members.add(pid)
            out.execute("INSERT INTO fights VALUES (?,?,?,?,?,?,?)",
                        (mid, fid, c[0]["timestamp_ms"], c[-1]["timestamp_ms"], len(c), kind,
                         json.dumps(sorted(members))))
            if kind == "teamfight":
                for pid in members:
                    fight_in.setdefault((mid, pid), set()).add(fid)
                    team_fights.setdefault((mid, plist[pid]["team_id"]), set()).add(fid)
            fid += 1

    # ---- feature_meta
    meta = [
        ("gold_diff_14", "B", "totalGold(me) - totalGold(lane opp) at minute 14", "timeline frames"),
        ("xp_diff_14", "B", "xp(me) - xp(lane opp) at minute 14", "timeline frames"),
        ("lane_lead_14", "B", "z(gold_diff_14) + z(xp_diff_14) within role (top/mid)", "derived"),
        ("bot_lead_14", "B", "(ADC+support gold) - (enemy ADC+support) at minute 14", "timeline frames"),
        ("lead_primary", "B", "the role's main lead: lane_lead_14 (top/mid), gold_diff_14 (jungle), bot_lead_14 (bot/support)", "derived"),
        ("early_deaths_14", "A", "deaths before 14:00", "timeline events"),
        ("cs_10", "A", "minions + jungle minions at minute 10", "timeline frames"),
        ("cs_diff_10", "B", "cs_10 minus lane opponent", "timeline frames"),
        ("gank_deaths_14", "A", "deaths before 14:00 to 2+ enemies or involving the enemy jungler", "deaths_classified"),
        ("deaths_enemy_side", "A", "share of deaths in the enemy half (NULL if no deaths)", "deaths_classified"),
        ("objective_costing_deaths", "A", "deaths followed by an enemy elite monster or my building lost within 60 s", "deaths_classified"),
        ("deaths_while_ahead", "A", "deaths when gold lead vs lane opp at prior frame > +1000", "deaths_classified"),
        ("duel_score_shrunk", "B", "sum(win - expected) / (n + 10) over strict duels", "duels_v2"),
        ("duel_score_shrunk_14", "B", "duel_score_shrunk using only duels before 14:00 (leak-safe)", "duels_v2"),
        ("duels_per_game", "A", "strict 1v1 duels (won + lost)", "duels_v2"),
        ("duels_14", "A", "strict duels before 14:00", "duels_v2"),
        ("tower_dives", "A", "1v1 kills where a tower dealt damage (not strict duels)", "duels_v2"),
        ("control_wards", "A", "visionWardsBoughtInGame", "participants"),
        ("vision_per_min", "A", "challenges.visionScorePerMinute", "challenges"),
        ("plates_14", "B", "turret plates destroyed by me before 14:00", "timeline events"),
        ("obj_presence", "A", "share of my team's dragons/grubs/heralds/barons I was part of or near", "objective_presence"),
        ("offlane_takedowns_14", "A", "kills+assists before 14:00 outside my lane zone (NULL for jungle)", "offlane_takedowns"),
        ("tp_impact_14", "A", "top only: offlane_takedowns_14", "offlane_takedowns"),
        ("tp_casts", "A", "casts of the Teleport summoner (id 12)", "participants"),
        ("roam_takedowns_14", "A", "mid only: takedowns before 14:00 in top or bot zones", "offlane_takedowns"),
        ("early_takedowns_14", "A", "kills + assists before 14:00", "timeline events"),
        ("champ_comfort", "A", "my prior games on this champion in the dataset", "champ_comfort"),
        ("first_back_time", "A", "ms timestamp of first purchase after 90 s", "first_back"),
        ("dmg_per_gold", "C", "damage to champions / gold earned", "participants"),
        ("kill_participation", "C", "challenges.killParticipation", "challenges"),
        ("damage_taken_share", "C", "challenges.damageTakenOnTeamPercentage", "challenges"),
        ("jg_cs_10", "A", "challenges.jungleCsBefore10Minutes", "challenges"),
        ("counter_jungle", "A", "enemy jungle minions + scuttle crabs", "participants + challenges"),
        ("obj_share", "A", "jungle: my team's dragons/grubs/heralds before 20:00 / all taken", "events"),
        ("objective_costing_deaths_14", "A", "objective_costing_deaths restricted to deaths before 14:00 (leak-safe)", "deaths_classified"),
        ("deaths_enemy_side_14", "A", "deaths_enemy_side restricted to deaths before 14:00 (NULL if none)", "deaths_classified"),
        ("wards_placed_14", "A", "wards placed before 14:00 (leak-safe vision)", "timeline events"),
        ("ward_kills_14", "A", "wards destroyed before 14:00", "timeline events"),
        ("late_deaths", "A", "deaths after 20:00 per 10 minutes in that window (NULL if game < 20 min)", "deaths_classified"),
        ("ward_takedowns", "A", "challenges.wardTakedowns", "challenges"),
        ("solo_kills", "C", "challenges.soloKills", "challenges"),
        ("teamfight_participation", "A", "share of my team's teamfights I was in", "fights"),
        ("cs_per_min_14_25", "A", "CS per minute between minute 14 and 25 (NULL if game < 25 min)", "timeline frames"),
    ]
    for m in meta:
        out.execute("INSERT INTO feature_meta VALUES (?,?,?,?)", m)

    # ---- 5. player_game_features: one wide row per (match_id, participant_id)
    say("building player_game_features...")
    cols = [
        "match_id TEXT", "participant_id INTEGER", "team_id INTEGER", "side INTEGER", "team_position TEXT",
        "champion_name TEXT", "is_me INTEGER", "win INTEGER", "queue_id INTEGER", "patch TEXT",
        "game_start INTEGER", "game_duration INTEGER", "eligible INTEGER",
        "gold_diff_14 REAL", "xp_diff_14 REAL", "cs_10 REAL", "cs_diff_10 REAL", "bot_lead_14 REAL",
        "early_deaths_14 REAL", "gank_deaths_14 REAL", "deaths_enemy_side REAL", "objective_costing_deaths REAL",
        "deaths_while_ahead REAL", "late_deaths REAL", "n_deaths REAL",
        "duel_score_shrunk REAL", "duel_score_shrunk_14 REAL", "duels_per_game REAL", "duels_14 REAL", "duel_wins REAL", "duel_expected REAL",
        "tower_dives REAL",
        "control_wards REAL", "vision_per_min REAL", "plates_14 REAL", "obj_presence REAL",
        "offlane_takedowns_14 REAL", "tp_impact_14 REAL", "tp_casts REAL", "roam_takedowns_14 REAL",
        "early_takedowns_14 REAL", "champ_comfort REAL", "first_back_time REAL",
        "dmg_per_gold REAL", "kill_participation REAL", "damage_taken_share REAL", "jg_cs_10 REAL",
        "counter_jungle REAL", "obj_share REAL", "ward_takedowns REAL", "solo_kills REAL",
        "teamfight_participation REAL", "cs_per_min_14_25 REAL",
        "objective_costing_deaths_14 REAL", "deaths_enemy_side_14 REAL", "wards_placed_14 REAL", "ward_kills_14 REAL",
        "lane_lead_14 REAL", "lead_primary REAL",
    ]
    out.execute("CREATE TABLE player_game_features (" + ", ".join(cols) +
                ", PRIMARY KEY (match_id, participant_id))")
    names = [c.split(" ")[0] for c in cols]

    rows = {}
    for mid, plist in parts.items():
        m = matches[mid]
        duration = m["game_duration"]
        has14 = 14 in frames.get(mid, {})
        for pid, p in plist.items():
            ch = challenges.get((mid, pid), {})
            role = p["team_position"]
            s14 = snap.get((mid, pid, 14))
            s10 = snap.get((mid, pid, 10))
            r = dict.fromkeys(names)
            r.update({"match_id": mid, "participant_id": pid, "team_id": p["team_id"],
                      "side": 1 if p["team_id"] == 100 else 0, "team_position": role,
                      "champion_name": p["champion_name"], "is_me": 1 if p["player_folder"] == SUBJECT else 0, "win": p["win"],
                      "queue_id": m["queue_id"], "patch": m["patch"], "game_start": m["game_start_timestamp"],
                      "game_duration": duration, "eligible": 1 if eligible[(mid, pid)] else 0})
            if s14 is not None:
                r["gold_diff_14"] = s14["gold_diff"]
                r["xp_diff_14"] = s14["xp_diff"]
                # bot lead: pair sum
                if role in ("BOTTOM", "UTILITY"):
                    mate_role = "UTILITY" if role == "BOTTOM" else "BOTTOM"
                    mates = [q for q, qq in plist.items() if qq["team_id"] == p["team_id"] and qq["team_position"] == mate_role]
                    mine = s14["total_gold"]
                    theirs_pid = opp.get((mid, pid))
                    mate_opp = opp.get((mid, mates[0])) if mates else None
                    if mates and theirs_pid is not None and mate_opp is not None and \
                            (mid, mates[0], 14) in snap and (mid, mate_opp, 14) in snap and (mid, theirs_pid, 14) in snap:
                        mine = mine + snap[(mid, mates[0], 14)]["total_gold"]
                        theirs = snap[(mid, theirs_pid, 14)]["total_gold"] + snap[(mid, mate_opp, 14)]["total_gold"]
                        r["bot_lead_14"] = mine - theirs
            if s10 is not None:
                r["cs_10"] = s10["cs"]
                r["cs_diff_10"] = s10["cs_diff"]

            # deaths
            ds = deaths_by.get((mid, pid), [])
            r["n_deaths"] = len(ds)
            r["early_deaths_14"] = sum(1 for d in ds if d["ts"] < MIN14) if has14 else None
            r["gank_deaths_14"] = sum(d["gank"] for d in ds) if has14 else None
            if len(ds) > 0:
                enemy = sum(1 for d in ds if d["zone"] in ("enemy half", "enemy jungle"))
                r["deaths_enemy_side"] = enemy / len(ds)
            r["objective_costing_deaths"] = sum(d["lost"] for d in ds)
            early = [d for d in ds if d["ts"] < MIN14]
            if has14:
                r["objective_costing_deaths_14"] = sum(d["lost"] for d in early)
                r["wards_placed_14"] = wards14.get((mid, pid), 0)
                r["ward_kills_14"] = wardkills14.get((mid, pid), 0)
                if early:
                    r["deaths_enemy_side_14"] = sum(1 for d in early if d["zone"] in ("enemy half", "enemy jungle")) / len(early)
            r["deaths_while_ahead"] = sum(1 for d in ds if d["gd"] is not None and d["gd"] > 1000)
            if duration >= 1200:
                window_min = (duration - 1200) / 60.0
                late = sum(1 for d in ds if d["ts"] >= 1200000)
                if window_min >= 1.0:
                    r["late_deaths"] = late / (window_min / 10.0)

            # duels
            du = duels_of.get((mid, pid), [])
            n = len(du)
            r["duels_per_game"] = n
            r["duels_14"] = sum(1 for d in du if d[2] < MIN14)
            r["duel_wins"] = sum(d[0] for d in du)
            r["duel_expected"] = sum(d[1] for d in du)
            r["duel_score_shrunk"] = (r["duel_wins"] - r["duel_expected"]) / (n + 10.0)
            early_du = [d for d in du if d[2] < MIN14]
            if has14:
                r["duel_score_shrunk_14"] = (sum(d[0] for d in early_du) - sum(d[1] for d in early_du)) / (len(early_du) + 10.0)
            r["tower_dives"] = sum(1 for d in duel_rows if d["mid"] == mid and d["winner"] == pid and d["tower"] == 1)

            r["control_wards"] = p["vision_wards_bought_in_game"]
            r["vision_per_min"] = ch.get("visionScorePerMinute")
            r["plates_14"] = plates14.get((mid, pid), 0) if has14 else None
            pr = presence.get((mid, pid))
            if pr and pr[1] > 0:
                r["obj_presence"] = pr[0] / pr[1]
            t14 = takedown14.get((mid, pid), {"all": 0, "outside": 0, "topbot": 0})
            if has14:
                if role != "JUNGLE":
                    r["offlane_takedowns_14"] = t14["outside"]
                if role == "TOP":
                    r["tp_impact_14"] = t14["outside"]
                if role == "MIDDLE":
                    r["roam_takedowns_14"] = t14["topbot"]
                r["early_takedowns_14"] = t14["all"]
            tp = 0
            if p["summoner1_id"] == 12:
                tp += p["summoner1_casts"] or 0
            if p["summoner2_id"] == 12:
                tp += p["summoner2_casts"] or 0
            r["tp_casts"] = tp
            r["champ_comfort"] = comfort.get((mid, pid))
            r["first_back_time"] = first_back.get((mid, pid))
            if p["gold_earned"]:
                r["dmg_per_gold"] = p["total_damage_dealt_to_champions"] / p["gold_earned"]
            r["kill_participation"] = ch.get("killParticipation")
            r["damage_taken_share"] = ch.get("damageTakenOnTeamPercentage")
            r["jg_cs_10"] = ch.get("jungleCsBefore10Minutes")
            if p["total_enemy_jungle_minions_killed"] is not None and ch.get("scuttleCrabKills") is not None:
                r["counter_jungle"] = p["total_enemy_jungle_minions_killed"] + ch.get("scuttleCrabKills")
            mine_obj = team_obj_before20.get((mid, p["team_id"]), 0)
            their_obj = team_obj_before20.get((mid, 200 if p["team_id"] == 100 else 100), 0)
            if mine_obj + their_obj > 0:
                r["obj_share"] = mine_obj / (mine_obj + their_obj)
            r["ward_takedowns"] = ch.get("wardTakedowns")
            r["solo_kills"] = ch.get("soloKills")
            tf = team_fights.get((mid, p["team_id"]))
            if tf:
                r["teamfight_participation"] = len(fight_in.get((mid, pid), set())) / len(tf)
            f14, f25 = frames.get(mid, {}).get(14), frames.get(mid, {}).get(25)
            if f14 and f25 and pid in f14 and pid in f25:
                c14 = f14[pid]["minions_killed"] + f14[pid]["jungle_minions_killed"]
                c25 = f25[pid]["minions_killed"] + f25[pid]["jungle_minions_killed"]
                r["cs_per_min_14_25"] = (c25 - c14) / 11.0
            rows[(mid, pid)] = r

    # lane_lead_14 = z(gold_diff_14) + z(xp_diff_14) with mean/SD per role over eligible rows
    def mean_sd(values):
        values = [v for v in values if v is not None]
        if len(values) < 2:
            return 0.0, 1.0
        mu = sum(values) / len(values)
        var = sum((v - mu) ** 2 for v in values) / (len(values) - 1)
        return mu, math.sqrt(var) if var > 0 else 1.0

    stats = {}
    for role in ROLES:
        sel = [r for r in rows.values() if r["team_position"] == role and r["eligible"] == 1]
        stats[role] = (mean_sd([r["gold_diff_14"] for r in sel]), mean_sd([r["xp_diff_14"] for r in sel]))
    for r in rows.values():
        role = r["team_position"]
        if role in ROLES and r["gold_diff_14"] is not None and r["xp_diff_14"] is not None:
            (gm, gs), (xm, xs) = stats[role]
            r["lane_lead_14"] = (r["gold_diff_14"] - gm) / gs + (r["xp_diff_14"] - xm) / xs
        if role in ("TOP", "MIDDLE"):
            r["lead_primary"] = r["lane_lead_14"]
        elif role == "JUNGLE":
            r["lead_primary"] = r["gold_diff_14"]
        elif role in ("BOTTOM", "UTILITY"):
            r["lead_primary"] = r["bot_lead_14"]

    marks = ",".join("?" * len(names))
    for key in rows:
        out.execute("INSERT INTO player_game_features (" + ",".join(names) + ") VALUES (" + marks + ")",
                    [rows[key][n] for n in names])

    # ---- missing-field audit (doc: drop any challenge field missing in more than 10% of games)
    total_rows = len(rows)
    audit = []
    for name in ("vision_per_min", "kill_participation", "damage_taken_share", "jg_cs_10", "ward_takedowns", "solo_kills"):
        missing = sum(1 for r in rows.values() if r[name] is None)
        audit.append(name + " missing " + str(missing) + "/" + str(total_rows)
                     + (" -> DROP" if missing / total_rows > 0.10 else " (ok)"))
    notes.extend(audit)
    notes.append("patches in sample: " + ", ".join(sorted(set(m["patch"] for m in matches.values()))))
    notes.append("role-quest keys: none found in match or timeline JSON (open question answered)")
    notes.append("duo flag: not derivable from the data; queue 420 vs 440 is the only control")
    for n in notes:
        out.execute("INSERT INTO build_notes VALUES (?)", (n,))
        say("  note: " + n)
    out.execute("INSERT INTO build_notes VALUES (?)", ("subject account for 'your layer': " + SUBJECT,))

    out.commit()
    n_ok = sum(1 for r in rows.values() if r["eligible"] == 1)
    say("player_game_features: " + str(len(rows)) + " rows (" + str(n_ok) + " eligible)")
    out.close()
    src.close()
    say("Done. Next: python analyze_features.py")


main()
