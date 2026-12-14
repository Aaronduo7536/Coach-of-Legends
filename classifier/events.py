"""
classifier/events.py

Loads timeline data (kills, level-ups, items, objectives, frames) from data/league.db, read-only,
for the matches that appear in features.db.  Everything is cached in memory after the first call.
Names are never loaded.
"""

import json
import sqlite3

from classifier import definitions as D

_cache = {}


def say(text):
    print("[events] " + text)


def open_league():
    uri = "file:" + D.LEAGUE_DB.replace("\\", "/") + "?mode=ro"
    db = sqlite3.connect(uri, uri=True)
    db.row_factory = sqlite3.Row
    return db


def respawn_seconds(level, minute):
    """Approximate death timer."""
    if level is None or level < 1:
        level = 1
    if level > 18:
        level = 18
    base = D.BASE_RESPAWN[int(level) - 1]
    extra = 0.0
    if minute > 15:
        extra = (min(minute, 30) - 15) * D.TIME_INCREASE_PER_MIN
    return base * (1.0 + extra)


def load_frames():
    """{(match_id, participant_id, frame_index): dict(x, y, current_gold, total_gold, xp, level)}"""
    if "frames" in _cache:
        return _cache["frames"]
    db = open_league()
    frames = {}
    for r in db.execute("SELECT match_id, participant_id, frame_index, x, y, current_gold, total_gold, xp, level "
                        "FROM timeline_frames"):
        frames[(r["match_id"], r["participant_id"], int(r["frame_index"]))] = {
            "x": r["x"], "y": r["y"], "current_gold": r["current_gold"], "total_gold": r["total_gold"],
            "xp": r["xp"], "level": r["level"]}
    db.close()
    _cache["frames"] = frames
    return frames


def frame_near(frames, match_id, pid, timestamp_ms):
    """Closest per-minute frame to a time (frames are 60 s apart)."""
    index = int(round(timestamp_ms / 60000.0))
    for candidate in [index, index - 1, index + 1]:
        f = frames.get((match_id, pid, candidate))
        if f is not None:
            return f
    return None


def frame_before(frames, match_id, pid, timestamp_ms):
    """The last frame at or before a time."""
    index = int(timestamp_ms // 60000)
    while index >= 0:
        f = frames.get((match_id, pid, index))
        if f is not None:
            return f
        index -= 1
    return None


def load_kills():
    """{match_id: [ {ts, killer, victim, assists, x, y, bounty} ] } sorted by time."""
    if "kills" in _cache:
        return _cache["kills"]
    db = open_league()
    kills = {}
    for r in db.execute("SELECT match_id, timestamp_ms, killer_id, victim_id, assisting_participant_ids_json, x, y, bounty "
                        "FROM timeline_events WHERE type = 'CHAMPION_KILL' ORDER BY match_id, timestamp_ms"):
        assists = []
        if r["assisting_participant_ids_json"]:
            assists = json.loads(r["assisting_participant_ids_json"])
        kills.setdefault(r["match_id"], []).append({
            "ts": r["timestamp_ms"], "killer": r["killer_id"], "victim": r["victim_id"],
            "assists": assists, "x": r["x"], "y": r["y"], "bounty": r["bounty"] or 0})
    db.close()
    _cache["kills"] = kills
    return kills


def load_level_ups():
    """{(match_id, pid): {level: timestamp_ms}} first time each level was reached."""
    if "levels" in _cache:
        return _cache["levels"]
    db = open_league()
    out = {}
    for r in db.execute("SELECT match_id, participant_id, level, timestamp_ms FROM timeline_events "
                        "WHERE type = 'LEVEL_UP' ORDER BY timestamp_ms"):
        key = (r["match_id"], r["participant_id"])
        levels = out.setdefault(key, {})
        if r["level"] not in levels:
            levels[r["level"]] = r["timestamp_ms"]
    db.close()
    _cache["levels"] = out
    return out


def load_item_purchases():
    """{(match_id, pid): [(timestamp_ms, item_id)]} in time order."""
    if "items" in _cache:
        return _cache["items"]
    db = open_league()
    out = {}
    for r in db.execute("SELECT match_id, participant_id, item_id, timestamp_ms FROM timeline_events "
                        "WHERE type = 'ITEM_PURCHASED' ORDER BY timestamp_ms"):
        out.setdefault((r["match_id"], r["participant_id"]), []).append((r["timestamp_ms"], r["item_id"]))
    db.close()
    _cache["items"] = out
    return out


def derive_completed_items():
    """
    No item data file ships with the project, so the completed-item set is derived from the games:
    an item is 'completed' when it is in many final inventories and is rarely destroyed (components get
    consumed when they are combined, consumables get used up).  Boots and trinkets are excluded.
    Anything in definitions.COMPLETED_ITEMS (hand-kept) is added on top.
    """
    if "completed" in _cache:
        return _cache["completed"]
    db = open_league()
    final_count = {}
    for r in db.execute("SELECT item0, item1, item2, item3, item4, item5 FROM participants"):
        for item in r:
            if item:
                final_count[item] = final_count.get(item, 0) + 1
    bought = {}
    for r in db.execute("SELECT item_id, COUNT(*) AS n FROM timeline_events WHERE type = 'ITEM_PURCHASED' GROUP BY item_id"):
        bought[r["item_id"]] = r["n"]
    destroyed = {}
    for r in db.execute("SELECT item_id, COUNT(*) AS n FROM timeline_events WHERE type = 'ITEM_DESTROYED' GROUP BY item_id"):
        destroyed[r["item_id"]] = r["n"]
    db.close()
    boots = set([1001, 3005, 3006, 3009, 3010, 3020, 3047, 3111, 3117, 3158, 2422])
    trinkets = set([3340, 3363, 3364, 3330])
    consumables = set([2003, 2031, 2033, 2055, 2138, 2139, 2140])
    completed = set()
    for item, n_final in final_count.items():
        if n_final < 25 or item in boots or item in trinkets or item < 2000 or item in consumables:
            continue
        n_bought = bought.get(item, 0)
        n_destroyed = destroyed.get(item, 0)
        if n_bought == 0:
            continue
        if n_destroyed / float(n_bought) > 0.25:
            continue
        completed.add(item)
    completed = completed.union(D.COMPLETED_ITEMS)
    say("derived %d completed items" % len(completed))
    _cache["completed"] = completed
    return completed


def load_objectives():
    """
    {match_id: [ {ts, x, y, kind, taken_by_team, lost_by_team} ]}   kinds: elite, tower, plate
    taken_by_team is the team that gained it.
    """
    if "objectives" in _cache:
        return _cache["objectives"]
    db = open_league()
    out = {}
    for r in db.execute("SELECT match_id, timestamp_ms, x, y, killer_team_id, monster_type FROM timeline_events "
                        "WHERE type = 'ELITE_MONSTER_KILL' ORDER BY timestamp_ms"):
        team = r["killer_team_id"]
        if team is None:
            continue
        lost = 200 if team == 100 else 100
        out.setdefault(r["match_id"], []).append({
            "ts": r["timestamp_ms"], "x": r["x"], "y": r["y"], "kind": "elite",
            "monster": r["monster_type"], "taken_by_team": team, "lost_by_team": lost})
    for r in db.execute("SELECT match_id, timestamp_ms, x, y, team_id, building_type, type FROM timeline_events "
                        "WHERE (type = 'BUILDING_KILL' AND building_type = 'TOWER_BUILDING') "
                        "OR type = 'TURRET_PLATE_DESTROYED' ORDER BY timestamp_ms"):
        lost = r["team_id"]
        if lost is None:
            continue
        taken = 200 if lost == 100 else 100
        kind = "plate" if r["type"] == "TURRET_PLATE_DESTROYED" else "tower"
        out.setdefault(r["match_id"], []).append({
            "ts": r["timestamp_ms"], "x": r["x"], "y": r["y"], "kind": kind, "monster": None,
            "taken_by_team": taken, "lost_by_team": lost})
    db.close()
    _cache["objectives"] = out
    return out


def load_fights():
    """{match_id: [ {id, start, end, deaths, participants} ]} for teamfights (3+ kills)."""
    if "fights" in _cache:
        return _cache["fights"]
    from classifier import data as data_loader
    db = data_loader.open_db()
    out = {}
    for r in db.execute("SELECT match_id, fight_id, start_ms, end_ms, deaths, participants_json FROM fights "
                        "WHERE deaths >= 3"):
        out.setdefault(r["match_id"], []).append({
            "id": r["fight_id"], "start": r["start_ms"], "end": r["end_ms"], "deaths": r["deaths"],
            "participants": json.loads(r["participants_json"])})
    db.close()
    _cache["fights"] = out
    return out


def load_team_gold():
    """{(match_id, team_id, frame_index): gold_diff} from features.db."""
    if "team_gold" in _cache:
        return _cache["team_gold"]
    from classifier import data as data_loader
    db = data_loader.open_db()
    out = {}
    for r in db.execute("SELECT match_id, team_id, frame_index, gold_diff FROM team_gold_curve"):
        out[(r["match_id"], r["team_id"], r["frame_index"])] = r["gold_diff"]
    db.close()
    _cache["team_gold"] = out
    return out


def player_index(game_rows):
    """{(match_id, pid): row} for the eligible player rows."""
    index = {}
    for r in game_rows:
        index[(r["match_id"], r["participant_id"])] = r
    return index


def distance(x1, y1, x2, y2):
    dx = x1 - x2
    dy = y1 - y2
    return (dx * dx + dy * dy) ** 0.5


def objective_value(obj):
    """Gold-equivalent value of an objective from definitions.V_OBJ."""
    if obj["kind"] == "tower":
        return D.V_OBJ["tower"]
    if obj["kind"] == "plate":
        return D.V_OBJ["plate"]
    monster = obj.get("monster")
    if monster == "DRAGON":
        return D.V_OBJ["dragon"]
    if monster == "RIFTHERALD":
        return D.V_OBJ["herald"]
    if monster == "HORDE":
        return D.V_OBJ["grubs"]
    return D.V_OBJ.get("baron", 500)
