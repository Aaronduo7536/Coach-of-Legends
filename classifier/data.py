"""
classifier/data.py

Loads rows from data/features.db for the modules. Read-only.
Names are never loaded; players are (match_id, participant_id) rows with an is_me flag.
"""

import sqlite3

from classifier import definitions as D


def open_db():
    uri = "file:" + D.FEATURES_DB.replace("\\", "/") + "?mode=ro"
    db = sqlite3.connect(uri, uri=True)
    db.row_factory = sqlite3.Row
    return db


def load_game_rows(db):
    """One dict per eligible player-game (all 10 players, is_me flagged)."""
    rows = []
    for r in db.execute("SELECT * FROM player_game_features WHERE eligible = 1 AND team_position IN "
                        "('TOP','JUNGLE','MIDDLE','BOTTOM','UTILITY')"):
        rows.append(dict(r))
    return rows


def main_role(game_rows):
    """The role you play most (is_me rows only). Returns (role, games_by_role dict)."""
    counts = {}
    for r in game_rows:
        if r["is_me"] != 1:
            continue
        role = r["team_position"]
        counts[role] = counts.get(role, 0) + 1
    best = None
    best_n = -1
    for role in D.ROLES:
        n = counts.get(role, 0)
        if n > best_n:
            best = role
            best_n = n
    return best, counts


def header_info(db, game_rows):
    mine = [r for r in game_rows if r["is_me"] == 1]
    starts = [r["game_start"] for r in mine if r["game_start"] is not None]
    player = "You"
    for row in db.execute("SELECT note FROM build_notes"):
        note = row[0]
        if note.startswith("subject account"):
            player = note.split(":", 1)[1].strip().strip("'\"")
    return {"player": player, "games": len(mine),
            "first_game_ms": min(starts) if starts else None,
            "last_game_ms": max(starts) if starts else None}


def load_duel_rows(db, game_rows):
    """
    Two perspective rows per strict duel (tower_assisted = 0):
      winner: y = 1, level_diff, gold_diff        loser: y = 0, negated diffs
    Returns list of dicts with match_id, pid, event_index, role, is_me, y, level_diff, gold_per_1000.
    Rows whose player has no usable role are dropped.
    """
    info = {}
    for r in game_rows:
        info[(r["match_id"], r["participant_id"])] = (r["team_position"], r["is_me"])
    out = []
    kept = 0
    dropped = 0
    for d in db.execute("SELECT match_id, event_index, timestamp_ms, winner_id, loser_id, level_diff, gold_diff "
                        "FROM duels_v2 WHERE tower_assisted = 0"):
        for pid, y, sign in [(d["winner_id"], 1, 1), (d["loser_id"], 0, -1)]:
            key = (d["match_id"], pid)
            if key not in info:
                dropped += 1
                continue
            role, is_me = info[key]
            out.append({"match_id": d["match_id"], "pid": pid, "event_index": d["event_index"],
                        "ts": d["timestamp_ms"], "role": role,
                        "is_me": is_me, "y": y,
                        "level_diff": sign * (d["level_diff"] or 0),
                        "gold_per_1000": sign * (d["gold_diff"] or 0) / 1000.0})
            kept += 1
    return out
