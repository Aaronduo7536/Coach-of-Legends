"""
dashboard/app.py

Local, read-only dashboard on top of data/league.db.

  - Opens the database with mode=ro. It cannot change anything.
  - Listens on 127.0.0.1 only. No Riot calls, no API key.
  - Never sends PUUIDs (or other private columns) to the browser.
    Riot IDs (name#tag) are shown so you can see who you played with.
    Your own row shows as "You".

Run:  python dashboard/app.py     then open  http://127.0.0.1:5000
"""

import hashlib
import json
import os
import sqlite3
import sys
import threading

from flask import Flask, jsonify, render_template, request, send_from_directory

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "..", "data", "league.db")
DB_URI = "file:" + os.path.abspath(DB_PATH).replace("\\", "/") + "?mode=ro"

sys.path.insert(0, os.path.abspath(os.path.join(BASE_DIR, "..")))
from classifier import definitions as classifier_definitions   # noqa: E402
from classifier import run_all as classifier_run_all           # noqa: E402

app = Flask(__name__, static_folder="static", template_folder="templates")
app.config["TEMPLATES_AUTO_RELOAD"] = True

DEFAULT_PLAYER = "Elder-Andre_jesus"   # tracked account shown first (folder name in data/players)
REMAKE_SECONDS = 300   # a game shorter than 5 minutes counts as a remake

# Columns that are never sent to the browser.
PRIVATE_COLUMNS = set([
    "puuid", "summoner_id", "raw_json", "player_folder",
])

# Identifier-style numeric columns. They are numbers, but averaging them is
# meaningless, so they are left out of the "All stats" table and the comparison.
# (Augment ids are here too: no augment win rates are computed anywhere.)
ID_COLUMNS = set([
    "participant_id", "team_id", "champion_id", "profile_icon", "is_me",
    "summoner1_id", "summoner2_id", "role_bound_item", "player_subteam_id",
    "item0", "item1", "item2", "item3", "item4", "item5", "item6",
    "player_augment1", "player_augment2", "player_augment3",
    "player_augment4", "player_augment5", "player_augment6",
])

ROLE_NAMES = {
    "TOP": "Top", "JUNGLE": "Jungle", "MIDDLE": "Mid",
    "BOTTOM": "Bot", "UTILITY": "Support", "": "No role",
}

# Per-game derived stats, computed in SQL. p = participants row, m = matches row.
CS_EXPR = "(p.total_minions_killed + p.neutral_minions_killed)"
TEAM_KILLS_EXPR = ("(SELECT SUM(t.kills) FROM participants t "
                   "WHERE t.match_id = p.match_id AND t.team_id = p.team_id)")
CS_AT_10_EXPR = ("(SELECT f.minions_killed + f.jungle_minions_killed FROM timeline_frames f "
                 "WHERE f.match_id = p.match_id AND f.participant_id = p.participant_id AND f.frame_index = 10)")
# frame_index 10 is the 10:00 snapshot because every timeline has a 60000 ms frame interval
DERIVED_STATS = [
    ("cs_total", CS_EXPR),
    ("cs_per_min", CS_EXPR + " * 60.0 / m.game_duration"),
    ("vision_score_per_min", "p.vision_score * 60.0 / m.game_duration"),
    ("damage_to_champions_per_min", "p.total_damage_dealt_to_champions * 60.0 / m.game_duration"),
    ("gold_per_min", "p.gold_earned * 60.0 / m.game_duration"),
    ("kills_per_min", "p.kills * 60.0 / m.game_duration"),
    ("deaths_per_min", "p.deaths * 60.0 / m.game_duration"),
    ("assists_per_min", "p.assists * 60.0 / m.game_duration"),
    ("kda", "(p.kills + p.assists) * 1.0 / MAX(p.deaths, 1)"),
    ("kill_participation", "(p.kills + p.assists) * 1.0 / NULLIF(" + TEAM_KILLS_EXPR + ", 0)"),
    ("cs_at_10_min", CS_AT_10_EXPR),
    ("game_minutes", "m.game_duration / 60.0"),
]


def say(text):
    print("[dashboard] " + text)
    sys.stdout.flush()


def get_db():
    db = sqlite3.connect(DB_URI, uri=True)
    db.row_factory = sqlite3.Row
    return db


def queue_label(queue_id):
    if queue_id == 420:
        return "Ranked Solo/Duo"
    if queue_id == 440:
        return "Ranked Flex"
    return "Queue " + str(queue_id)


def role_label(team_position):
    if team_position is None:
        return ROLE_NAMES[""]
    if team_position in ROLE_NAMES:
        return ROLE_NAMES[team_position]
    return team_position


def team_label(team_id):
    if team_id == 100:
        return "Blue"
    if team_id == 200:
        return "Red"
    return "Team " + str(team_id)


def numeric_participant_columns(db):
    """Every INTEGER/REAL column in participants, minus identifier columns."""
    columns = []
    for row in db.execute("PRAGMA table_info(participants)"):
        name = row["name"]
        kind = row["type"]
        if kind != "INTEGER" and kind != "REAL":
            continue
        if name in ID_COLUMNS:
            continue
        columns.append(name)
    return columns


# ---------------------------------------------------------------
# Filters
# ---------------------------------------------------------------
def parse_filters():
    filters = {}
    filters["queue"] = request.args.get("queue", "")
    filters["role"] = request.args.get("role", "")
    filters["champion"] = request.args.get("champion", "")
    filters["patch"] = request.args.get("patch", "")
    filters["exclude_remakes"] = request.args.get("exclude_remakes", "1")
    filters["player"] = request.args.get("player", "")     # opaque token, not a PUUID
    filters["side"] = request.args.get("side", "")         # "", "with" or "against"
    filters["me"] = request.args.get("me", "")             # tracked account (data/players folder name)
    return filters


def tracked_folders(db):
    """Folder names of every tracked account that has games, most games first."""
    rows = db.execute("SELECT player_folder FROM participants WHERE is_me = 1 AND player_folder IS NOT NULL "
                      "GROUP BY player_folder ORDER BY COUNT(*) DESC").fetchall()
    return [r[0] for r in rows]


def pick_me(db, wanted):
    """The tracked account to show. An unknown or empty value falls back to the default, never to 'everyone'."""
    folders = tracked_folders(db)
    if wanted in folders:
        return wanted
    if DEFAULT_PLAYER in folders:
        return DEFAULT_PLAYER
    return folders[0] if folders else ""


# ---------------------------------------------------------------
# Other players: an opaque token stands in for the PUUID in URLs
# ---------------------------------------------------------------
TOKEN_TO_PUUID = {}


def player_token(puuid):
    return hashlib.sha256(puuid.encode("utf-8")).hexdigest()[:12]


def resolve_player(db, token):
    if len(TOKEN_TO_PUUID) == 0:
        for row in db.execute("SELECT DISTINCT puuid FROM participants"):
            TOKEN_TO_PUUID[player_token(row["puuid"])] = row["puuid"]
    return TOKEN_TO_PUUID.get(token)


def display_name(row):
    """Riot ID as name#tag. Falls back to the champion if the player has no Riot ID saved."""
    game_name = row["riot_id_game_name"]
    tag_line = row["riot_id_tagline"]
    if game_name:
        if tag_line:
            return game_name + "#" + tag_line
        return game_name
    return row["champion_name"] + " (no Riot ID)"


def build_conditions(filters, db, include_player=True):
    """WHERE conditions on p (participants) and m (matches), my games only."""
    conditions = ["p.is_me = 1", "p.player_folder = ?"]
    params = [pick_me(db, filters["me"])]

    if filters["queue"] != "":
        conditions.append("m.queue_id = ?")
        params.append(int(filters["queue"]))

    if filters["role"] != "":
        if filters["role"] == "NONE":
            conditions.append("p.team_position = ''")
        else:
            conditions.append("p.team_position = ?")
            params.append(filters["role"])

    if filters["champion"] != "":
        conditions.append("p.champion_name = ?")
        params.append(filters["champion"])

    if filters["patch"] != "":
        conditions.append("m.patch = ?")
        params.append(filters["patch"])

    if filters["exclude_remakes"] == "1":
        conditions.append("m.game_duration >= " + str(REMAKE_SECONDS))
        conditions.append("p.game_ended_in_early_surrender = 0")
        conditions.append("p.team_early_surrendered = 0")

    if include_player and filters["player"] != "":
        puuid = resolve_player(db, filters["player"])
        if puuid is None:
            conditions.append("1 = 0")
        else:
            side_sql = ""
            if filters["side"] == "with":
                side_sql = " AND o.team_id = p.team_id"
            if filters["side"] == "against":
                side_sql = " AND o.team_id <> p.team_id"
            conditions.append("EXISTS (SELECT 1 FROM participants o WHERE o.match_id = p.match_id "
                              "AND o.puuid = ?" + side_sql + ")")
            params.append(puuid)

    return " AND ".join(conditions), params


FROM_GAMES = "FROM participants p JOIN matches m ON m.match_id = p.match_id"


def round_or_none(value, digits):
    if value is None:
        return None
    return round(value, digits)


# ---------------------------------------------------------------
# Pages and filter options
# ---------------------------------------------------------------
@app.route("/")
def classifier_page():
    """Home page: Classifier (labels + Takeaways). The old games explorer moved to /games."""
    return render_template("classifier.html")


@app.route("/games")
def index_page():
    return render_template("index.html")


@app.route("/compare")
def compare_page():
    """Two tracked accounts side by side: the Stats page numbers and the Overview labels and Takeaways."""
    return render_template("compare.html")


# get_payload sets one global "current account" in classifier.data before it builds,
# so two requests at once (the Compare page asks for two accounts) must not overlap.
CLASSIFIER_LOCK = threading.Lock()


@app.route("/api/classifier")
def api_classifier():
    """Cards for one account and role (default: All roles) plus the takeaways. Cached by account and data build id."""
    role = request.args.get("role", "") or "ALL"
    player = request.args.get("player", "") or None
    if role != "ALL" and role not in classifier_definitions.ROLES:
        return jsonify({"error": "unknown role"}), 400
    try:
        with CLASSIFIER_LOCK:
            payload = classifier_run_all.get_payload(player)
    except RuntimeError as problem:
        return jsonify({"error": str(problem)}), 500
    return jsonify({
        "header": payload["header"],
        "role": role,
        "players": payload["players"],
        "cards": classifier_run_all.cards_for_role(payload, role),
        "takeaways": payload["takeaways"],
    })


@app.route("/about")
def about_page():
    """The original landing page (index.html in the project folder), kept as a separate page."""
    project_folder = os.path.abspath(os.path.join(BASE_DIR, ".."))
    return send_from_directory(project_folder, "index.html")


# ---------------------------------------------------------------
# Rift performance model (data/features.db, built by build_features.py + analyze_features.py)
# Only role distributions and your own rows; no PUUIDs or names exist in that file.
# ---------------------------------------------------------------
FEATURES_PATH = os.path.abspath(os.path.join(BASE_DIR, "..", "data", "features.db"))
FEATURE_TABLES = ["effect_sizes", "correlations", "vif", "model_summary", "model_coefs", "calibration",
                  "my_layer", "lead_model", "throws", "duel_profile", "archetypes", "profile_stats",
                  "feature_meta", "build_notes", "duel_model"]


@app.route("/features")
def features_page():
    return render_template("features.html")


LEAD_NAMES = ("lane_lead_14", "bot_lead_14", "jg_gold_diff_14")


def simple_results(db, result):
    """
    The plain metric for every (role, feature) shown on the Variables page: average value in games won vs lost,
    over all eligible players of that role (you and everyone else).  Lead features read the role's own lead column.
    """
    columns = [r[1] for r in db.execute("PRAGMA table_info(player_game_features)")]
    pairs = set()
    for table in ("effect_sizes", "model_coefs", "my_layer", "lead_model"):
        for row in result[table]:
            pairs.add((row["role"], row["feature"]))
    out = []
    for role, feature in sorted(pairs):
        column = "lead_primary" if feature in LEAD_NAMES else feature
        if column not in columns:
            continue
        r = db.execute(
            "SELECT AVG(CASE WHEN win = 1 THEN " + column + " END), AVG(CASE WHEN win = 0 THEN " + column + " END), "
            "SUM(win = 1 AND " + column + " IS NOT NULL), SUM(win = 0 AND " + column + " IS NOT NULL) "
            "FROM player_game_features WHERE eligible = 1 AND team_position = ?", (role,)).fetchone()
        out.append({"role": role, "feature": feature, "win_avg": r[0], "loss_avg": r[1], "n_win": r[2], "n_loss": r[3]})
    return out


@app.route("/api/features")
def api_features():
    if not os.path.exists(FEATURES_PATH):
        return jsonify({"error": "data/features.db not found. Run build_features.py then analyze_features.py."}), 404
    db = sqlite3.connect("file:" + FEATURES_PATH.replace("\\", "/") + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    result = {}
    try:
        for name in FEATURE_TABLES:
            result[name] = [dict(r) for r in db.execute("SELECT * FROM " + name)]
    except sqlite3.OperationalError:
        db.close()
        return jsonify({"error": "features.db is missing result tables. Run analyze_features.py."}), 404
    result["simple"] = simple_results(db, result)
    db.close()
    say("features: " + str(len(result["effect_sizes"])) + " effect sizes")
    return jsonify(result)


# ---------------------------------------------------------------
# Quick stats: a simple, role-aware summary for the main page (no model math).
# Reads the same filters as everything else, joined to data/features.db.
# fmt: n0 / n1 / n2 = decimals, pct = a 0..1 share, sgn = signed number
# ---------------------------------------------------------------
QUICK_STATS = {
    "": [("gold_diff_14", "Gold diff @14", "sgn0", "your gold minus your lane opponent's at 14:00"),
         ("cs_10", "CS @10", "n1", "minions + jungle monsters at 10:00"),
         ("early_deaths_14", "Deaths before 14:00", "n2", "lower is better"),
         ("plates_14", "Plates before 14:00", "n2", "turret plates you destroyed"),
         ("solo_kills", "Solo kills / game", "n2", ""),
         ("kill_participation", "Kill participation", "pct", ""),
         ("vision_per_min", "Vision / min", "n2", ""),
         ("control_wards", "Control wards", "n1", "bought per game"),
         ("obj_presence", "Objective presence", "pct", "share of your team's dragons, grubs, heralds and barons you took part in or stood next to"),
         ("teamfight_participation", "Teamfight presence", "pct", "share of your team's teamfights you were in")],
    "TOP": [("gold_diff_14", "Gold diff @14", "sgn0", "your gold minus your lane opponent's at 14:00"),
            ("xp_diff_14", "XP diff @14", "sgn0", "your XP minus your lane opponent's at 14:00"),
            ("cs_10", "CS @10", "n1", "minions at 10:00"),
            ("cs_diff_10", "CS diff @10", "sgn1", "your CS minus your lane opponent's at 10:00"),
            ("early_deaths_14", "Deaths before 14:00", "n2", "lower is better"),
            ("gank_deaths_14", "Caught deaths before 14:00", "n2", "killed by 2+ enemies or involving the enemy jungler"),
            ("plates_14", "Plates before 14:00", "n2", "turret plates you destroyed"),
            ("solo_kills", "Solo kills / game", "n2", ""),
            ("offlane_takedowns_14", "Roams / TP plays before 14:00", "n2", "kills and assists outside top lane"),
            ("tp_casts", "Teleport casts", "n1", "per game")],
    "JUNGLE": [("gold_diff_14", "Gold diff @14", "sgn0", "your gold minus the enemy jungler's at 14:00"),
               ("jg_cs_10", "Jungle CS before 10:00", "n1", "monsters killed in your own jungle by 10:00"),
               ("early_takedowns_14", "Kills + assists before 14:00", "n2", ""),
               ("early_deaths_14", "Deaths before 14:00", "n2", "lower is better"),
               ("counter_jungle", "Enemy-jungle CS", "n1", "monsters you killed in the enemy jungle plus Scuttle Crabs (invading and stealing camps)"),
               ("obj_share", "Early objective share", "pct", "your team's dragons, grubs and heralds before 20:00 as a share of all taken"),
               ("obj_presence", "Objective presence", "pct", ""),
               ("vision_per_min", "Vision / min", "n2", "")],
    "MIDDLE": [("gold_diff_14", "Gold diff @14", "sgn0", "your gold minus your lane opponent's at 14:00"),
               ("xp_diff_14", "XP diff @14", "sgn0", ""),
               ("cs_10", "CS @10", "n1", ""),
               ("cs_diff_10", "CS diff @10", "sgn1", ""),
               ("early_deaths_14", "Deaths before 14:00", "n2", "lower is better"),
               ("roam_takedowns_14", "Roam takedowns before 14:00", "n2", "kills and assists in top or bot lanes"),
               ("plates_14", "Plates before 14:00", "n2", ""),
               ("obj_presence", "Objective presence", "pct", ""),
               ("control_wards", "Control wards", "n1", "bought per game")],
    "BOTTOM": [("bot_lead_14", "Bot lane gold lead @14", "sgn0", "you + support vs enemy ADC + support"),
               ("cs_10", "CS @10", "n1", ""),
               ("cs_diff_10", "CS diff @10", "sgn1", ""),
               ("early_deaths_14", "Deaths before 14:00", "n2", "lower is better"),
               ("late_deaths", "Late deaths / 10 min", "n2", "deaths after 20:00"),
               ("deaths_enemy_side", "Deaths in enemy half", "pct", "share of your deaths"),
               ("obj_presence", "Objective presence", "pct", ""),
               ("dmg_per_gold", "Damage per gold", "n2", "")],
    "UTILITY": [("bot_lead_14", "Bot lane gold lead @14", "sgn0", "you + ADC vs enemy bot lane"),
                ("vision_per_min", "Vision / min", "n2", ""),
                ("control_wards", "Control wards", "n1", "bought per game"),
                ("ward_takedowns", "Ward takedowns", "n1", ""),
                ("early_takedowns_14", "Kills + assists before 14:00", "n2", ""),
                ("early_deaths_14", "Deaths before 14:00", "n2", ""),
                ("obj_presence", "Objective presence", "pct", "")],
}


@app.route("/api/quick")
def api_quick():
    filters = parse_filters()
    if not os.path.exists(FEATURES_PATH):
        return jsonify({"available": False})
    db = get_db()
    db.execute("ATTACH DATABASE ? AS f", ("file:" + FEATURES_PATH.replace("\\", "/") + "?mode=ro",))
    where, params = build_conditions(filters, db)
    base = (FROM_GAMES + " JOIN f.player_game_features g ON g.match_id = p.match_id "
            "AND g.participant_id = p.participant_id WHERE " + where)
    role = filters["role"] if filters["role"] in QUICK_STATS else ""
    stats = QUICK_STATS[role]

    parts = ["COUNT(*)", "AVG(p.win)", "SUM(g.duels_per_game)", "SUM(g.duel_wins)", "SUM(g.duel_expected)"]
    for key, label, kind, tip in stats:
        col = "g." + key
        parts.append("AVG(" + col + ")")
        parts.append("AVG(CASE WHEN p.win = 1 THEN " + col + " END)")
        parts.append("AVG(CASE WHEN p.win = 0 THEN " + col + " END)")
        parts.append("COUNT(" + col + ")")
    row = db.execute("SELECT " + ", ".join(parts) + " " + base, params).fetchone()
    games, win_rate, duels, duel_wins, duel_exp = row[0], row[1], row[2] or 0, row[3] or 0, row[4] or 0

    # win rate when ahead / behind at 14:00 (your own lane gold lead)
    lead_col = "g.bot_lead_14" if role in ("BOTTOM", "UTILITY") else "g.gold_diff_14"
    lead = {}
    for name, cond in (("ahead", lead_col + " > 0"), ("behind", lead_col + " <= 0")):
        r = db.execute("SELECT COUNT(*), AVG(p.win) " + base + " AND " + cond, params).fetchone()
        lead[name] = {"games": r[0], "win_rate": round_or_none(r[1], 4)}

    cards = []
    position = 5
    for key, label, kind, tip in stats:
        avg, a_win, a_loss, n = row[position], row[position + 1], row[position + 2], row[position + 3]
        position += 4
        cards.append({"key": key, "label": label, "kind": kind, "tip": tip, "avg": round_or_none(avg, 4),
                      "in_wins": round_or_none(a_win, 4), "in_losses": round_or_none(a_loss, 4), "n": n})
    db.close()
    say("quick: " + str(games) + " games, role " + (role or "all"))
    return jsonify({
        "available": True, "role": role, "role_label": role_label(role) if role else "All roles",
        "games": games, "win_rate": round_or_none(win_rate, 4),
        "duels": int(duels), "duel_wins": int(duel_wins),
        "duel_win_rate": round_or_none(duel_wins / duels, 4) if duels else None,
        "duel_expected_rate": round_or_none(duel_exp / duels, 4) if duels else None,
        "lead": lead, "cards": cards,
    })


@app.route("/api/filters")
def api_filters():
    db = get_db()
    me = pick_me(db, request.args.get("me", ""))
    accounts = []
    for folder in tracked_folders(db):
        # name from the account's most recent game (accounts get renamed over time)
        info = db.execute("SELECT p.riot_id_game_name AS g, p.riot_id_tagline AS t, "
                          "(SELECT COUNT(*) FROM participants WHERE player_folder = ?) AS games "
                          "FROM participants p JOIN matches m ON m.match_id = p.match_id "
                          "WHERE p.player_folder = ? AND p.riot_id_game_name <> '' "
                          "ORDER BY m.game_start_timestamp DESC LIMIT 1", (folder, folder)).fetchone()
        if info is None:
            info = {"g": None, "t": None,
                    "games": db.execute("SELECT COUNT(*) FROM participants WHERE player_folder = ?", (folder,)).fetchone()[0]}
        label = folder
        if info["g"]:
            label = info["g"] + ("#" + info["t"] if info["t"] else "")
        accounts.append({"value": folder, "label": label, "games": info["games"]})
    queues = []
    for row in db.execute("SELECT m.queue_id AS queue_id, COUNT(*) AS games " + FROM_GAMES +
                          " WHERE p.is_me = 1 AND p.player_folder = ? GROUP BY m.queue_id ORDER BY games DESC", (me,)):
        queues.append({"value": row["queue_id"], "label": queue_label(row["queue_id"]), "games": row["games"]})

    roles = []
    for row in db.execute("SELECT p.team_position AS role, COUNT(*) AS games FROM participants p "
                          "WHERE p.is_me = 1 AND p.player_folder = ? GROUP BY p.team_position ORDER BY games DESC", (me,)):
        value = row["role"]
        if value == "":
            value = "NONE"
        roles.append({"value": value, "label": role_label(row["role"]), "games": row["games"]})

    champions = []
    for row in db.execute("SELECT p.champion_name AS champion, COUNT(*) AS games FROM participants p "
                          "WHERE p.is_me = 1 AND p.player_folder = ? GROUP BY p.champion_name ORDER BY games DESC, champion", (me,)):
        champions.append({"value": row["champion"], "label": row["champion"], "games": row["games"]})

    patches = []
    for row in db.execute("SELECT m.patch AS patch, COUNT(*) AS games " + FROM_GAMES +
                          " WHERE p.is_me = 1 AND p.player_folder = ? GROUP BY m.patch ORDER BY m.game_start_timestamp DESC", (me,)):
        patches.append({"value": row["patch"], "label": row["patch"], "games": row["games"]})

    players = []
    for row in db.execute("SELECT o.puuid AS puuid, o.riot_id_game_name AS riot_id_game_name, o.riot_id_tagline AS riot_id_tagline, "
                          "o.champion_name AS champion_name, MAX(m.game_start_timestamp) AS last_seen, COUNT(*) AS games "
                          "FROM participants p JOIN matches m ON m.match_id = p.match_id "
                          "JOIN participants o ON o.match_id = p.match_id AND o.puuid <> p.puuid "
                          "WHERE p.is_me = 1 AND p.player_folder = ? GROUP BY o.puuid HAVING COUNT(*) >= 2 "
                          "ORDER BY games DESC, last_seen DESC", (me,)):
        players.append({"value": player_token(row["puuid"]), "label": display_name(row), "games": row["games"]})

    db.close()
    say("filters: " + str(len(players)) + " repeat players, " + str(len(queues)) + " queues, " + str(len(roles)) + " roles, "
        + str(len(champions)) + " champions, " + str(len(patches)) + " patches")
    return jsonify({"me": me, "accounts": accounts, "queues": queues, "roles": roles, "champions": champions, "patches": patches,
                    "players": players})


# ---------------------------------------------------------------
# KPI cards
# ---------------------------------------------------------------
@app.route("/api/kpis")
def api_kpis():
    filters = parse_filters()
    db = get_db()
    where, params = build_conditions(filters, db)

    sql = ("SELECT COUNT(*) AS games, "
           "AVG(p.win) AS win_rate, "
           "SUM(p.kills) AS kills, SUM(p.deaths) AS deaths, SUM(p.assists) AS assists, "
           "AVG(" + dict(DERIVED_STATS)["cs_per_min"] + ") AS cs_per_min, "
           "AVG(" + dict(DERIVED_STATS)["vision_score_per_min"] + ") AS vision_per_min, "
           "AVG(" + dict(DERIVED_STATS)["damage_to_champions_per_min"] + ") AS damage_per_min, "
           "AVG(" + dict(DERIVED_STATS)["gold_per_min"] + ") AS gold_per_min, "
           "AVG(" + dict(DERIVED_STATS)["kill_participation"] + ") AS kill_participation, "
           "AVG(p.deaths) AS deaths_per_game, "
           "AVG(" + CS_AT_10_EXPR + ") AS cs_at_10, "
           "COUNT(" + CS_AT_10_EXPR + ") AS cs_at_10_games "
           + FROM_GAMES + " WHERE " + where)
    row = db.execute(sql, params).fetchone()
    db.close()

    games = row["games"]
    kda = None
    avg_kills = None
    avg_deaths = None
    avg_assists = None
    if games > 0:
        avg_kills = row["kills"] / games
        avg_deaths = row["deaths"] / games
        avg_assists = row["assists"] / games
        deaths = row["deaths"]
        if deaths < 1:
            deaths = 1
        kda = (row["kills"] + row["assists"]) / deaths

    result = {
        "games": games,
        "win_rate": round_or_none(row["win_rate"], 4),
        "kda": round_or_none(kda, 3),
        "avg_kills": round_or_none(avg_kills, 2),
        "avg_deaths": round_or_none(avg_deaths, 2),
        "avg_assists": round_or_none(avg_assists, 2),
        "cs_per_min": round_or_none(row["cs_per_min"], 3),
        "vision_per_min": round_or_none(row["vision_per_min"], 3),
        "damage_per_min": round_or_none(row["damage_per_min"], 1),
        "gold_per_min": round_or_none(row["gold_per_min"], 1),
        "kill_participation": round_or_none(row["kill_participation"], 4),
        "deaths_per_game": round_or_none(row["deaths_per_game"], 3),
        "cs_at_10": round_or_none(row["cs_at_10"], 2),
        "cs_at_10_games": row["cs_at_10_games"],
    }
    say("kpis: " + str(games) + " games")
    return jsonify(result)


# ---------------------------------------------------------------
# All stats table
# ---------------------------------------------------------------
def stat_row(name, source, values):
    avg_all = values[0]
    avg_win = values[1]
    avg_loss = values[2]
    difference = None
    if avg_win is not None and avg_loss is not None:
        difference = avg_win - avg_loss
    return {
        "stat": name,
        "source": source,
        "avg_all": round_or_none(avg_all, 4),
        "avg_win": round_or_none(avg_win, 4),
        "avg_loss": round_or_none(avg_loss, 4),
        "difference": round_or_none(difference, 4),
        "n": values[3],
        "n_win": values[4],
        "n_loss": values[5],
    }


def aggregate_expressions(db, expressions, where, params):
    """
    expressions: list of (name, source, sql expression).
    One query computes avg all/win/loss and counts for every expression.
    """
    parts = []
    for item in expressions:
        expr = item[2]
        parts.append("AVG(" + expr + ")")
        parts.append("AVG(CASE WHEN p.win = 1 THEN " + expr + " END)")
        parts.append("AVG(CASE WHEN p.win = 0 THEN " + expr + " END)")
        parts.append("COUNT(" + expr + ")")
        parts.append("COUNT(CASE WHEN p.win = 1 THEN " + expr + " END)")
        parts.append("COUNT(CASE WHEN p.win = 0 THEN " + expr + " END)")
    sql = "SELECT " + ", ".join(parts) + " " + FROM_GAMES + " WHERE " + where
    row = db.execute(sql, params).fetchone()

    rows = []
    position = 0
    for item in expressions:
        values = []
        for offset in range(6):
            values.append(row[position + offset])
        position = position + 6
        rows.append(stat_row(item[0], item[1], values))
    return rows


@app.route("/api/stats")
def api_stats():
    filters = parse_filters()
    db = get_db()
    where, params = build_conditions(filters, db)

    expressions = []
    for name, expr in DERIVED_STATS:
        expressions.append((name, "derived", expr))
    for column in numeric_participant_columns(db):
        expressions.append((column, "participants", "p." + column))
    rows = aggregate_expressions(db, expressions, where, params)

    challenge_sql = (
        "SELECT c.challenge_name AS name, AVG(c.value) AS avg_all, "
        "AVG(CASE WHEN p.win = 1 THEN c.value END) AS avg_win, "
        "AVG(CASE WHEN p.win = 0 THEN c.value END) AS avg_loss, "
        "COUNT(c.value) AS n, "
        "COUNT(CASE WHEN p.win = 1 THEN c.value END) AS n_win, "
        "COUNT(CASE WHEN p.win = 0 THEN c.value END) AS n_loss "
        + FROM_GAMES +
        " JOIN participant_challenges c ON c.match_id = p.match_id AND c.participant_id = p.participant_id"
        " WHERE " + where + " GROUP BY c.challenge_name ORDER BY c.challenge_name")
    challenge_count = 0
    for row in db.execute(challenge_sql, params):
        values = [row["avg_all"], row["avg_win"], row["avg_loss"], row["n"], row["n_win"], row["n_loss"]]
        rows.append(stat_row(row["name"], "challenge", values))
        challenge_count = challenge_count + 1

    games = db.execute("SELECT COUNT(*) " + FROM_GAMES + " WHERE " + where, params).fetchone()[0]
    db.close()
    say("stats: " + str(len(rows)) + " stats (" + str(challenge_count) + " challenges) over " + str(games) + " games")
    return jsonify({"games": games, "stats": rows})


# ---------------------------------------------------------------
# Players you have played with or against
# ---------------------------------------------------------------
def win_rate_or_none(wins, games):
    if games == 0:
        return None
    return round(wins / games, 4)


@app.route("/api/players")
def api_players():
    filters = parse_filters()
    db = get_db()
    where, params = build_conditions(filters, db, include_player=False)
    sql = ("SELECT o.riot_id_game_name AS riot_id_game_name, o.riot_id_tagline AS riot_id_tagline, "
           "o.champion_name AS champion_name, o.puuid AS puuid, "
           "MAX(m.game_start_timestamp) AS last_seen, "
           "SUM(CASE WHEN o.team_id = p.team_id THEN 1 ELSE 0 END) AS with_games, "
           "SUM(CASE WHEN o.team_id = p.team_id AND p.win = 1 THEN 1 ELSE 0 END) AS with_wins, "
           "SUM(CASE WHEN o.team_id <> p.team_id THEN 1 ELSE 0 END) AS against_games, "
           "SUM(CASE WHEN o.team_id <> p.team_id AND p.win = 1 THEN 1 ELSE 0 END) AS against_wins, "
           "COUNT(*) AS total "
           + FROM_GAMES +
           " JOIN participants o ON o.match_id = p.match_id AND o.puuid <> p.puuid"
           " WHERE " + where + " GROUP BY o.puuid HAVING COUNT(*) >= 2 ORDER BY total DESC, last_seen DESC")
    players = []
    for row in db.execute(sql, params):
        players.append({
            "token": player_token(row["puuid"]),
            "name": display_name(row),
            "total": row["total"],
            "with_games": row["with_games"],
            "with_win_rate": win_rate_or_none(row["with_wins"], row["with_games"]),
            "against_games": row["against_games"],
            "against_win_rate": win_rate_or_none(row["against_wins"], row["against_games"]),
        })
    db.close()
    say("players: " + str(len(players)) + " players seen in 2+ games")
    return jsonify({"players": players})


# ---------------------------------------------------------------
# Game list
# ---------------------------------------------------------------
@app.route("/api/games")
def api_games():
    filters = parse_filters()
    db = get_db()
    where, params = build_conditions(filters, db)
    sql = ("SELECT m.match_id AS match_id, m.game_date AS game_date, m.game_start_timestamp AS started, "
           "m.queue_id AS queue_id, p.champion_name AS champion, p.team_position AS role, p.win AS win, "
           "p.kills AS kills, p.deaths AS deaths, p.assists AS assists, "
           + CS_EXPR + " AS cs, m.game_duration AS duration, m.patch AS patch, "
           "p.game_ended_in_early_surrender AS early_surrender "
           + FROM_GAMES + " WHERE " + where + " ORDER BY m.game_start_timestamp DESC")
    games = []
    for row in db.execute(sql, params):
        games.append({
            "match_id": row["match_id"],
            "date": row["game_date"],
            "started": row["started"],
            "queue_id": row["queue_id"],
            "queue": queue_label(row["queue_id"]),
            "champion": row["champion"],
            "role": role_label(row["role"]),
            "win": row["win"],
            "kills": row["kills"],
            "deaths": row["deaths"],
            "assists": row["assists"],
            "cs": row["cs"],
            "duration": row["duration"],
            "patch": row["patch"],
            "remake": (row["duration"] < REMAKE_SECONDS or row["early_surrender"] == 1),
        })
    db.close()
    say("games: " + str(len(games)) + " rows")
    return jsonify({"games": games})


# ---------------------------------------------------------------
# Game detail
# ---------------------------------------------------------------
def clean_participant_row(row):
    """A participants row as a dict with every identifying column removed."""
    result = {}
    for key in row.keys():
        if key in PRIVATE_COLUMNS:
            continue
        result[key] = row[key]
    return result


def pretty_name(text):
    if text is None:
        return ""
    return text.replace("_", " ").lower()


@app.route("/api/game/<match_id>")
def api_game(match_id):
    db = get_db()
    match = db.execute("SELECT * FROM matches WHERE match_id = ?", (match_id,)).fetchone()
    if match is None:
        db.close()
        return jsonify({"error": "no such match"}), 404

    player_rows = db.execute("SELECT * FROM participants WHERE match_id = ? ORDER BY participant_id",
                             (match_id,)).fetchall()
    me = None
    wanted = pick_me(db, request.args.get("me", ""))
    for row in player_rows:
        if row["is_me"] == 1 and (me is None or row["player_folder"] == wanted):
            me = row
    if me is None:
        db.close()
        return jsonify({"error": "none of your games has this id"}), 404

    pair = db.execute("SELECT opp_participant_id FROM v_lane_pairs WHERE match_id = ? AND my_participant_id = ?",
                      (match_id, me["participant_id"])).fetchone()
    opp_id = None
    if pair is not None:
        opp_id = pair["opp_participant_id"]
    opp = None
    for row in player_rows:
        if row["participant_id"] == opp_id:
            opp = row

    my_id = me["participant_id"]
    my_team = me["team_id"]

    # label for each player: champion + role + team. Never a name.
    by_id = {}
    for row in player_rows:
        by_id[row["participant_id"]] = row

    def who(participant_id):
        if participant_id == my_id:
            return "You"
        if participant_id in by_id:
            row = by_id[participant_id]
            return row["champion_name"] + " (" + role_label(row["team_position"]) + ", " + team_label(row["team_id"]) + ")"
        return "a minion or turret"

    # ---- header
    header = {
        "match_id": match_id,
        "queue": queue_label(match["queue_id"]),
        "queue_id": match["queue_id"],
        "patch": match["patch"],
        "date": match["game_date"],
        "duration": match["game_duration"],
        "win": me["win"],
        "result": "Victory" if me["win"] == 1 else "Defeat",
        "game_mode": match["game_mode"],
        "remake": (match["game_duration"] < REMAKE_SECONDS or me["game_ended_in_early_surrender"] == 1),
    }

    # ---- scoreboard
    scoreboard = []
    for row in player_rows:
        name = "You"
        if row["participant_id"] != my_id:
            name = display_name(row)
        is_opp = (row["participant_id"] == opp_id)
        scoreboard.append({
            "participant_id": row["participant_id"],
            "name": name,
            "is_me": (row["participant_id"] == my_id),
            "is_opponent": is_opp,
            "champion": row["champion_name"],
            "role": role_label(row["team_position"]),
            "team_id": row["team_id"],
            "team": team_label(row["team_id"]),
            "side": "Your team" if row["team_id"] == my_team else "Enemy team",
            "win": row["win"],
            "kills": row["kills"], "deaths": row["deaths"], "assists": row["assists"],
            "cs": row["total_minions_killed"] + row["neutral_minions_killed"],
            "gold": row["gold_earned"],
            "damage": row["total_damage_dealt_to_champions"],
            "vision": row["vision_score"],
            "items": [row["item0"], row["item1"], row["item2"], row["item3"], row["item4"], row["item5"], row["item6"]],
            "placement": row["placement"],
        })

    # ---- me vs lane opponent, every numeric participants column plus every challenge
    comparison = []
    if opp is not None:
        for column in numeric_participant_columns(db):
            mine = me[column]
            theirs = opp[column]
            difference = None
            if mine is not None and theirs is not None:
                difference = mine - theirs
            comparison.append({"stat": column, "source": "participants", "you": mine,
                               "opponent": theirs, "difference": round_or_none(difference, 4)})

        my_challenges = {}
        for row in db.execute("SELECT challenge_name, value FROM participant_challenges "
                              "WHERE match_id = ? AND participant_id = ?", (match_id, my_id)):
            my_challenges[row["challenge_name"]] = row["value"]
        opp_challenges = {}
        for row in db.execute("SELECT challenge_name, value FROM participant_challenges "
                              "WHERE match_id = ? AND participant_id = ?", (match_id, opp_id)):
            opp_challenges[row["challenge_name"]] = row["value"]
        names = set()
        for name in my_challenges:
            names.add(name)
        for name in opp_challenges:
            names.add(name)
        for name in sorted(names):
            mine = my_challenges.get(name)       # absent stays None, never 0
            theirs = opp_challenges.get(name)
            difference = None
            if mine is not None and theirs is not None:
                difference = mine - theirs
            comparison.append({"stat": name, "source": "challenge", "you": mine,
                               "opponent": theirs, "difference": round_or_none(difference, 4)})

    # ---- charts: timeline_frames for me and the lane opponent
    def series_for(participant_id):
        series = {"minute": [], "total_gold": [], "cs": [], "xp": []}
        sql = ("SELECT minute, total_gold, minions_killed, jungle_minions_killed, xp FROM timeline_frames "
               "WHERE match_id = ? AND participant_id = ? ORDER BY frame_index")
        for row in db.execute(sql, (match_id, participant_id)):
            series["minute"].append(row["minute"])
            series["total_gold"].append(row["total_gold"])
            series["cs"].append(row["minions_killed"] + row["jungle_minions_killed"])
            series["xp"].append(row["xp"])
        return series

    charts = {"you": series_for(my_id), "opponent": None, "you_label": "You", "opponent_label": None}
    if opp is not None:
        charts["opponent"] = series_for(opp_id)
        charts["opponent_label"] = opp["champion_name"] + " (lane opponent)"

    # ---- event timeline
    events = []
    event_sql = ("SELECT event_index, minute, type, killer_id, victim_id, assisting_participant_ids_json, "
                 "team_id, killer_team_id, building_type, tower_type, lane_type, monster_type, monster_sub_type "
                 "FROM timeline_events WHERE match_id = ? AND type IN "
                 "('CHAMPION_KILL', 'BUILDING_KILL', 'ELITE_MONSTER_KILL', 'TURRET_PLATE_DESTROYED') "
                 "ORDER BY event_index")
    for row in db.execute(event_sql, (match_id,)):
        minute = row["minute"]
        kind = None
        text = ""
        involved = False
        event_type = row["type"]

        assists = []
        if row["assisting_participant_ids_json"]:
            assists = json.loads(row["assisting_participant_ids_json"])

        if event_type == "CHAMPION_KILL":
            killer = row["killer_id"]
            victim = row["victim_id"]
            if killer == my_id:
                kind = "kill"
                text = "You killed " + who(victim)
            elif victim == my_id:
                kind = "death"
                text = who(killer) + " killed you"
            elif my_id in assists:
                kind = "assist"
                text = "You assisted: " + who(killer) + " killed " + who(victim)
            else:
                continue
            involved = True

        elif event_type == "BUILDING_KILL":
            lost_team = row["team_id"]
            took_team = 100
            if lost_team == 100:
                took_team = 200
            side = "Your team" if took_team == my_team else "Enemy team"
            what = pretty_name(row["tower_type"]) if row["building_type"] == "TOWER_BUILDING" else pretty_name(row["building_type"])
            lane = pretty_name(row["lane_type"])
            text = side + " destroyed " + what + (" (" + lane + ")" if lane else "")
            kind = "turret" if row["building_type"] == "TOWER_BUILDING" else "objective"
            if row["killer_id"] == my_id or my_id in assists:
                involved = True
                text = text + " - you took part"

        elif event_type == "ELITE_MONSTER_KILL":
            side = "Your team" if row["killer_team_id"] == my_team else "Enemy team"
            monster = pretty_name(row["monster_type"])
            sub_type = pretty_name(row["monster_sub_type"])
            text = side + " killed " + monster + (" (" + sub_type + ")" if sub_type else "")
            kind = "objective"
            if row["killer_id"] == my_id or my_id in assists:
                involved = True
                text = text + " - you took part"

        elif event_type == "TURRET_PLATE_DESTROYED":
            killer = row["killer_id"]
            side = "Enemy team"
            if killer in by_id and by_id[killer]["team_id"] == my_team:
                side = "Your team"
            elif killer not in by_id and row["team_id"] != my_team:
                side = "Your team"
            lane = pretty_name(row["lane_type"])
            text = side + " took a turret plate" + (" (" + lane + ")" if lane else "")
            kind = "plate"
            if killer == my_id:
                involved = True
                text = text + " - you"

        early_death = (kind == "death" and minute is not None and minute < 10.0)
        events.append({"minute": minute, "kind": kind, "text": text, "involved": involved,
                       "early_death": early_death})

    db.close()
    say("game " + match_id + ": " + str(len(scoreboard)) + " players, " + str(len(comparison))
        + " compared stats, " + str(len(events)) + " events")
    return jsonify({
        "header": header,
        "scoreboard": scoreboard,
        "my_participant_id": my_id,
        "opponent_participant_id": opp_id,
        "comparison": comparison,
        "charts": charts,
        "events": events,
    })


@app.route("/api/participant/<match_id>/<int:participant_id>")
def api_participant(match_id, participant_id):
    """Every participants column for one player (identifying columns removed)."""
    db = get_db()
    row = db.execute("SELECT * FROM participants WHERE match_id = ? AND participant_id = ?",
                     (match_id, participant_id)).fetchone()
    if row is None:
        db.close()
        return jsonify({"error": "no such player"}), 404
    fields = clean_participant_row(row)
    db.close()
    say("raw fields: " + match_id + " player " + str(participant_id) + " (" + str(len(fields)) + " columns)")
    return jsonify({"fields": fields})


def main():
    if not os.path.exists(DB_PATH):
        print("ERROR: " + DB_PATH + " not found. Run build_db.py first.")
        sys.exit(1)
    # prove the connection really is read-only before serving anything
    db = get_db()
    try:
        db.execute("CREATE TABLE _write_test (x INTEGER)")
        print("ERROR: the database is writable. It must be opened read-only.")
        sys.exit(1)
    except sqlite3.OperationalError:
        say("database opened read-only: " + os.path.abspath(DB_PATH))
    db.close()
    say("open http://127.0.0.1:5000 in your browser (Ctrl+C to stop)")
    app.run(host="127.0.0.1", port=5000, debug=False)


if __name__ == "__main__":
    main()
