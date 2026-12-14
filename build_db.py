"""
build_db.py

Builds data/league.db (SQLite) from the raw Riot JSON files.
Rebuilt from scratch on every run. The raw files are NEVER modified.

Rules this script follows:
  - Nothing is filtered, summarized, or averaged. No comparisons are stored.
  - Every scalar field gets its own typed column. Columns are discovered by
    scanning ALL files first, so fields Riot adds later get a column too.
  - Every original object is also stored whole in a raw_json column.
  - SHA-256 of every raw file is taken before and after. A change is a hard failure.
  - PUUIDs and other players' names are never printed.

Run:  python build_db.py     then:  python verify_db.py
"""

import datetime
import hashlib
import json
import os
import sqlite3
import sys

os.chdir(os.path.dirname(os.path.abspath(__file__)))

DATA_FOLDER = "data"
MATCH_FOLDER = os.path.join(DATA_FOLDER, "matches")
TIMELINE_FOLDER = os.path.join(DATA_FOLDER, "timelines")
PLAYERS_FOLDER = os.path.join(DATA_FOLDER, "players")
DB_PATH = os.path.join(DATA_FOLDER, "league.db")
VIEWS_FILE = "views.sql"
INGEST_FILE = "riot_ingest.py"

# How the nested dicts inside a timeline participant frame / event are flattened.
# key in the JSON -> prefix for the new column names ("" means no prefix).
FRAME_EXPAND = {
    "championStats": "champion_stats_",
    "damageStats": "damage_stats_",
    "position": "",
}
EVENT_EXPAND = {"position": ""}


# ---------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------
def say(text):
    print(text)
    sys.stdout.flush()


def die(text):
    print("FATAL: " + text)
    sys.exit(1)


def sha256_of_file(path):
    digest = hashlib.sha256()
    in_file = open(path, "rb")
    while True:
        chunk = in_file.read(1024 * 1024)
        if not chunk:
            break
        digest.update(chunk)
    in_file.close()
    return digest.hexdigest()


def load_json_file(path):
    in_file = open(path, "r", encoding="utf-8")
    data = json.load(in_file)
    in_file.close()
    return data


def list_json_files(folder):
    names = []
    if os.path.isdir(folder):
        for name in os.listdir(folder):
            if name.endswith(".json"):
                names.append(name)
    names.sort()
    return names


def list_raw_files():
    """Every raw file we promise not to touch, as sorted relative paths with /."""
    paths = []
    for name in list_json_files(MATCH_FOLDER):
        paths.append(MATCH_FOLDER + "/" + name)
    for name in list_json_files(TIMELINE_FOLDER):
        paths.append(TIMELINE_FOLDER + "/" + name)
    if os.path.isdir(PLAYERS_FOLDER):
        for folder_name in sorted(os.listdir(PLAYERS_FOLDER)):
            for file_name in ("account.json", "matches.json"):
                candidate = PLAYERS_FOLDER + "/" + folder_name + "/" + file_name
                if os.path.exists(candidate):
                    paths.append(candidate)
    if os.path.exists(INGEST_FILE):
        paths.append(INGEST_FILE)
    paths.sort()
    return paths


def hash_all(paths):
    hashes = {}
    for path in paths:
        hashes[path] = sha256_of_file(path)
    return hashes


def type_name(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "dict"
    return "other"


def snake_case(name):
    """allInPings -> all_in_pings, PlayerScore0 -> player_score0, summoner1Id -> summoner1_id"""
    result = ""
    for i in range(len(name)):
        ch = name[i]
        if ch.isupper():
            if i > 0 and (name[i - 1].islower() or name[i - 1].isdigit()):
                result = result + "_"
            result = result + ch.lower()
        elif ch.isalnum() or ch == "_":
            result = result + ch
        else:
            result = result + "_"
    return result


def quote(name):
    return '"' + name + '"'


# ---------------------------------------------------------------
# Flattening: JSON object -> list of (column, json_path, stored_value, type_name)
# ---------------------------------------------------------------
def make_entry(column, path, value):
    kind = type_name(value)
    if isinstance(value, bool):
        stored = 1 if value else 0
    elif isinstance(value, (list, dict)):
        stored = json.dumps(value)
        kind = "json"
    else:
        stored = value
    return (column, path, stored, kind)


def flatten_object(obj, expand_map, overrides, skip_keys, path_prefix):
    """
    Scalars become one column each. Lists and dicts become <name>_json columns,
    except keys listed in expand_map, whose dict values are split into columns.
    overrides gives an exact column name for a key.
    """
    entries = []
    for key in obj:
        if key in skip_keys:
            continue
        value = obj[key]
        if key in expand_map and isinstance(value, dict):
            prefix = expand_map[key]
            for sub_key in value:
                column = prefix + snake_case(sub_key)
                path = path_prefix + key + "." + sub_key
                entries.append(make_entry(column, path, value[sub_key]))
        else:
            if key in overrides:
                column = overrides[key]
            else:
                column = snake_case(key)
                if isinstance(value, (list, dict)):
                    column = column + "_json"
            entries.append(make_entry(column, path_prefix + key, value))
    return entries


# ---------------------------------------------------------------
# Schema discovery (pass 1)
# ---------------------------------------------------------------
def new_schema(table_name, reserved_names):
    return {
        "table": table_name,
        "reserved": reserved_names,
        "order": [],
        "paths": {},
        "types": {},
    }


def add_to_schema(schema, entries):
    for entry in entries:
        column = entry[0]
        path = entry[1]
        kind = entry[3]
        if column in schema["reserved"]:
            die("column name '" + column + "' from '" + path + "' clashes with a reserved column in " + schema["table"])
        if column in schema["paths"]:
            if schema["paths"][column] != path:
                die("two JSON fields map to column '" + column + "' in " + schema["table"]
                    + ": '" + schema["paths"][column] + "' and '" + path + "'")
        else:
            schema["paths"][column] = path
            schema["types"][column] = set()
            schema["order"].append(column)
        schema["types"][column].add(kind)


def sql_type_for(kinds):
    seen = set()
    for kind in kinds:
        if kind != "null":
            seen.add(kind)
    if len(seen) == 0:
        return ""
    if seen == set(["str"]) or seen == set(["json"]):
        return "TEXT"
    only_ints = True
    only_numbers = True
    for kind in seen:
        if kind != "int" and kind != "bool":
            only_ints = False
        if kind != "int" and kind != "bool" and kind != "float":
            only_numbers = False
    if only_ints:
        return "INTEGER"
    if only_numbers:
        return "REAL"
    return ""   # mixed types: no affinity, SQLite stores each value as it came


def count_field(counts, source, field_name, value):
    key = (source, field_name, type_name(value))
    if key in counts:
        counts[key] = counts[key] + 1
    else:
        counts[key] = 1


def count_object_fields(counts, source, obj, expand_map):
    for key in obj:
        value = obj[key]
        count_field(counts, source, key, value)
        if key in expand_map and isinstance(value, dict):
            for sub_key in value:
                count_field(counts, source, key + "." + sub_key, value[sub_key])


# ---------------------------------------------------------------
# Table creation and row insertion
# ---------------------------------------------------------------
def create_table_from_schema(db, name, lead_defs, schema, tail_defs, constraints):
    parts = []
    for text in lead_defs:
        parts.append(text)
    for column in schema["order"]:
        parts.append((quote(column) + " " + sql_type_for(schema["types"][column])).strip())
    for text in tail_defs:
        parts.append(text)
    for text in constraints:
        parts.append(text)
    sql = "CREATE TABLE " + name + " (\n  " + ",\n  ".join(parts) + "\n)"
    db.execute(sql)


def lead_names_from_defs(lead_defs):
    names = []
    for text in lead_defs:
        names.append(text.split(" ")[0].strip('"'))
    return names


def build_insert_sql(table, lead_names, schema, tail_names):
    columns = []
    for name in lead_names:
        columns.append(name)
    for name in schema["order"]:
        columns.append(name)
    for name in tail_names:
        columns.append(name)
    quoted = []
    marks = []
    for name in columns:
        quoted.append(quote(name))
        marks.append("?")
    return "INSERT INTO " + table + " (" + ", ".join(quoted) + ") VALUES (" + ", ".join(marks) + ")"


def build_values(schema, entries, lead_values, tail_values):
    by_column = {}
    for entry in entries:
        by_column[entry[0]] = entry[2]
    values = []
    for value in lead_values:
        values.append(value)
    for column in schema["order"]:
        if column in by_column:
            values.append(by_column[column])
        else:
            values.append(None)
    for value in tail_values:
        values.append(value)
    return values


def to_number_or_none(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    return None


def derive_patch(game_version):
    # DERIVED: first two parts of gameVersion, e.g. "16.9.123.4567" -> "16.9"
    if not isinstance(game_version, str):
        return None
    parts = game_version.split(".")
    if len(parts) >= 2:
        return parts[0] + "." + parts[1]
    return game_version


def derive_game_date(start_ms):
    # DERIVED: UTC calendar date of gameStartTimestamp (epoch milliseconds)
    if not isinstance(start_ms, (int, float)):
        return None
    moment = datetime.datetime.fromtimestamp(start_ms / 1000.0, datetime.timezone.utc)
    return moment.strftime("%Y-%m-%d")


def derive_minute(timestamp_ms):
    # DERIVED: timestamp_ms / 60000
    if not isinstance(timestamp_ms, (int, float)):
        return None
    return timestamp_ms / 60000.0


MATCH_OVERRIDES = {
    "matchId": "match_id",
    "dataVersion": "data_version",
    "participants": "participant_puuids_json",
}
TIMELINE_META_OVERRIDES = {
    "matchId": "match_id",
    "dataVersion": "data_version",
    "participants": "metadata_participants_json",
}
EVENT_OVERRIDES = {"timestamp": "timestamp_ms"}


def match_entries(match):
    entries = flatten_object(match["metadata"], {}, MATCH_OVERRIDES, set(), "metadata.")
    info_entries = flatten_object(match["info"], {}, {}, set(["participants", "teams"]), "info.")
    for entry in info_entries:
        entries.append(entry)
    return entries


def timeline_entries(timeline):
    entries = flatten_object(timeline["metadata"], {}, TIMELINE_META_OVERRIDES, set(), "metadata.")
    info_entries = flatten_object(timeline["info"], {}, {}, set(["frames"]), "info.")
    for entry in info_entries:
        entries.append(entry)
    return entries


# ---------------------------------------------------------------
# Main build
# ---------------------------------------------------------------
def main():
    say("=== build_db.py ===")

    # ---- Step 1: hash the raw files before we do anything
    say("Step 1: hashing raw files (before)...")
    raw_paths = list_raw_files()
    hashes_before = hash_all(raw_paths)
    say("  hashed " + str(len(raw_paths)) + " files")

    # ---- Step 2: tracked players (account.json files)
    say("Step 2: reading tracked players...")
    tracked = {}     # puuid -> player folder name
    player_index_files = []   # (folder name, path to matches.json)
    if os.path.isdir(PLAYERS_FOLDER):
        for folder_name in sorted(os.listdir(PLAYERS_FOLDER)):
            account_path = PLAYERS_FOLDER + "/" + folder_name + "/account.json"
            index_path = PLAYERS_FOLDER + "/" + folder_name + "/matches.json"
            if os.path.exists(account_path):
                account = load_json_file(account_path)
                tracked[account["puuid"]] = folder_name
            if os.path.exists(index_path):
                player_index_files.append((folder_name, index_path))
    say("  tracked players: " + str(len(tracked)))

    # ---- Step 3: which matches and timelines exist
    say("Step 3: listing match and timeline files...")
    match_names = list_json_files(MATCH_FOLDER)
    timeline_names = list_json_files(TIMELINE_FOLDER)
    match_ids = []
    for name in match_names:
        match_ids.append(name[:-5])
    timeline_ids = set()
    for name in timeline_names:
        timeline_ids.add(name[:-5])
    say("  " + str(len(match_ids)) + " match files, " + str(len(timeline_ids)) + " timeline files")

    log_rows = []   # (match_id, severity, message)
    bad_matches = set()
    bad_timelines = set()

    # ---- Step 4: pass 1, scan every file to discover all columns and fields
    say("Step 4: pass 1, scanning files to discover every field...")
    schema_matches = new_schema("matches", set(["patch", "game_date", "raw_json"]))
    schema_participants = new_schema("participants", set(["match_id", "is_me", "player_folder", "raw_json"]))
    schema_teams = new_schema("teams", set(["match_id", "raw_json"]))
    schema_timelines = new_schema("timelines", set(["frame_count", "event_count"]))
    schema_frames = new_schema("timeline_frames", set(["match_id", "frame_index", "timestamp_ms", "minute", "raw_json"]))
    schema_events = new_schema("timeline_events", set(["match_id", "event_index", "frame_index", "minute", "raw_json"]))
    field_counts = {}

    number = 0
    for match_id in match_ids:
        number = number + 1
        try:
            match = load_json_file(MATCH_FOLDER + "/" + match_id + ".json")
        except Exception as problem:
            bad_matches.add(match_id)
            log_rows.append((match_id, "error", "match file could not be parsed: " + str(problem)))
            continue

        add_to_schema(schema_matches, match_entries(match))
        count_object_fields(field_counts, "match_metadata", match["metadata"], {})
        count_object_fields(field_counts, "match_info", match["info"], {})

        for participant in match["info"]["participants"]:
            add_to_schema(schema_participants, flatten_object(participant, {}, {}, set(), ""))
            count_object_fields(field_counts, "participant", participant, {})
            challenges = participant.get("challenges")
            if isinstance(challenges, dict):
                for challenge_name in challenges:
                    count_field(field_counts, "challenges", challenge_name, challenges[challenge_name])
            perks = participant.get("perks")
            if isinstance(perks, dict):
                count_object_fields(field_counts, "perks", perks, {})
                stat_perks = perks.get("statPerks")
                if isinstance(stat_perks, dict):
                    for stat_key in stat_perks:
                        count_field(field_counts, "perks", "statPerks." + stat_key, stat_perks[stat_key])
                for style in perks.get("styles", []):
                    count_object_fields(field_counts, "perks_style", style, {})
                    for selection in style.get("selections", []):
                        count_object_fields(field_counts, "perks_selection", selection, {})

        for team in match["info"]["teams"]:
            add_to_schema(schema_teams, flatten_object(team, {}, {}, set(), ""))
            count_object_fields(field_counts, "team", team, {})
            objectives = team.get("objectives")
            if isinstance(objectives, dict):
                for objective_name in objectives:
                    count_field(field_counts, "team_objectives", objective_name, objectives[objective_name])
                    if isinstance(objectives[objective_name], dict):
                        for sub_key in objectives[objective_name]:
                            count_field(field_counts, "team_objectives", objective_name + "." + sub_key,
                                        objectives[objective_name][sub_key])

        if number % 25 == 0:
            say("  scanned " + str(number) + " of " + str(len(match_ids)) + " matches")

    number = 0
    for timeline_id in sorted(timeline_ids):
        number = number + 1
        try:
            timeline = load_json_file(TIMELINE_FOLDER + "/" + timeline_id + ".json")
        except Exception as problem:
            bad_timelines.add(timeline_id)
            log_rows.append((timeline_id, "error", "timeline file could not be parsed: " + str(problem)))
            continue

        add_to_schema(schema_timelines, timeline_entries(timeline))
        count_object_fields(field_counts, "timeline_metadata", timeline["metadata"], {})
        count_object_fields(field_counts, "timeline_info", timeline["info"], {})

        for frame in timeline["info"]["frames"]:
            participant_frames = frame.get("participantFrames", {})
            for frame_key in participant_frames:
                participant_frame = participant_frames[frame_key]
                add_to_schema(schema_frames, flatten_object(participant_frame, FRAME_EXPAND, {}, set(), ""))
                count_object_fields(field_counts, "frame", participant_frame, FRAME_EXPAND)
            for event in frame.get("events", []):
                add_to_schema(schema_events, flatten_object(event, EVENT_EXPAND, EVENT_OVERRIDES, set(), ""))
                count_object_fields(field_counts, "event:" + str(event.get("type")), event, EVENT_EXPAND)

        if number % 25 == 0:
            say("  scanned " + str(number) + " of " + str(len(timeline_ids)) + " timelines")

    say("  columns found: matches=" + str(len(schema_matches["order"]))
        + " participants=" + str(len(schema_participants["order"]))
        + " teams=" + str(len(schema_teams["order"]))
        + " frames=" + str(len(schema_frames["order"]))
        + " events=" + str(len(schema_events["order"])))

    # ---- Step 5: create the database
    say("Step 5: creating " + DB_PATH + " ...")
    for suffix in ("", "-journal", "-wal", "-shm"):
        if os.path.exists(DB_PATH + suffix):
            os.remove(DB_PATH + suffix)
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON")

    if "participant_id" not in schema_participants["paths"]:
        die("participants have no participantId field, cannot build keys")
    if "team_id" not in schema_teams["paths"]:
        die("teams have no teamId field, cannot build keys")

    # match_id comes from metadata.matchId as a normal column, so there is no lead column
    matches_lead = []
    create_table_from_schema(db, "matches", matches_lead, schema_matches,
                             ["patch TEXT", "game_date TEXT", "raw_json TEXT"],
                             ["PRIMARY KEY (match_id)"])

    participants_lead = ["match_id TEXT NOT NULL"]
    participants_tail = ["is_me INTEGER NOT NULL", "player_folder TEXT", "raw_json TEXT NOT NULL"]
    create_table_from_schema(db, "participants", participants_lead, schema_participants, participants_tail,
                             ["PRIMARY KEY (match_id, participant_id)",
                              "FOREIGN KEY (match_id) REFERENCES matches(match_id)"])

    teams_lead = ["match_id TEXT NOT NULL"]
    teams_tail = ["raw_json TEXT NOT NULL"]
    create_table_from_schema(db, "teams", teams_lead, schema_teams, teams_tail,
                             ["PRIMARY KEY (match_id, team_id)",
                              "FOREIGN KEY (match_id) REFERENCES matches(match_id)"])

    db.execute("""CREATE TABLE team_bans (
        match_id TEXT NOT NULL, team_id INTEGER NOT NULL, ban_index INTEGER NOT NULL,
        champion_id INTEGER, pick_turn INTEGER, ban_json TEXT NOT NULL,
        PRIMARY KEY (match_id, team_id, ban_index),
        FOREIGN KEY (match_id, team_id) REFERENCES teams(match_id, team_id))""")
    db.execute("""CREATE TABLE team_objectives (
        match_id TEXT NOT NULL, team_id INTEGER NOT NULL, objective TEXT NOT NULL,
        first INTEGER, kills INTEGER, objective_json TEXT NOT NULL,
        PRIMARY KEY (match_id, team_id, objective),
        FOREIGN KEY (match_id, team_id) REFERENCES teams(match_id, team_id))""")
    db.execute("""CREATE TABLE participant_challenges (
        match_id TEXT NOT NULL, participant_id INTEGER NOT NULL, challenge_name TEXT NOT NULL,
        value REAL, value_json TEXT NOT NULL,
        PRIMARY KEY (match_id, participant_id, challenge_name),
        FOREIGN KEY (match_id, participant_id) REFERENCES participants(match_id, participant_id))""")
    db.execute("""CREATE TABLE participant_perks (
        match_id TEXT NOT NULL, participant_id INTEGER NOT NULL,
        style_description TEXT, style_id INTEGER, slot INTEGER NOT NULL,
        perk_id INTEGER, var1 INTEGER, var2 INTEGER, var3 INTEGER, selection_json TEXT NOT NULL,
        PRIMARY KEY (match_id, participant_id, style_description, slot),
        FOREIGN KEY (match_id, participant_id) REFERENCES participants(match_id, participant_id))""")
    db.execute("""CREATE TABLE participant_stat_perks (
        match_id TEXT NOT NULL, participant_id INTEGER NOT NULL,
        offense INTEGER, flex INTEGER, defense INTEGER, stat_perks_json TEXT NOT NULL,
        PRIMARY KEY (match_id, participant_id),
        FOREIGN KEY (match_id, participant_id) REFERENCES participants(match_id, participant_id))""")

    timelines_lead = []
    create_table_from_schema(db, "timelines", timelines_lead, schema_timelines,
                             ["frame_count INTEGER", "event_count INTEGER"],
                             ["PRIMARY KEY (match_id)",
                              "FOREIGN KEY (match_id) REFERENCES matches(match_id)"])

    frames_lead = ["match_id TEXT NOT NULL", "frame_index INTEGER NOT NULL", "timestamp_ms INTEGER", "minute REAL"]
    create_table_from_schema(db, "timeline_frames", frames_lead, schema_frames, ["raw_json TEXT NOT NULL"],
                             ["PRIMARY KEY (match_id, frame_index, participant_id)",
                              "FOREIGN KEY (match_id) REFERENCES matches(match_id)"])

    events_lead = ["match_id TEXT NOT NULL", "event_index INTEGER NOT NULL", "frame_index INTEGER", "minute REAL"]
    create_table_from_schema(db, "timeline_events", events_lead, schema_events, ["raw_json TEXT NOT NULL"],
                             ["PRIMARY KEY (match_id, event_index)",
                              "FOREIGN KEY (match_id) REFERENCES matches(match_id)"])

    db.execute("""CREATE TABLE player_matches (
        player_folder TEXT NOT NULL, match_id TEXT NOT NULL, entry_json TEXT NOT NULL,
        PRIMARY KEY (player_folder, match_id))""")
    db.execute("""CREATE TABLE fields_seen (
        source TEXT NOT NULL, field_name TEXT NOT NULL, json_type TEXT NOT NULL, times_seen INTEGER NOT NULL,
        PRIMARY KEY (source, field_name, json_type))""")
    db.execute("""CREATE TABLE column_map (
        table_name TEXT NOT NULL, column_name TEXT NOT NULL, json_path TEXT NOT NULL, sql_type TEXT,
        PRIMARY KEY (table_name, column_name))""")
    db.execute("""CREATE TABLE build_log (
        log_id INTEGER PRIMARY KEY AUTOINCREMENT, match_id TEXT, severity TEXT NOT NULL, message TEXT NOT NULL)""")
    db.execute("""CREATE TABLE file_hashes (
        path TEXT PRIMARY KEY, sha256 TEXT NOT NULL)""")

    # ---- Step 6: pass 2, load every match and timeline
    say("Step 6: pass 2, loading data...")
    sql_matches = build_insert_sql("matches", [], schema_matches, ["patch", "game_date", "raw_json"])
    sql_participants = build_insert_sql("participants", ["match_id"], schema_participants,
                                        ["is_me", "player_folder", "raw_json"])
    sql_teams = build_insert_sql("teams", ["match_id"], schema_teams, ["raw_json"])
    sql_timelines = build_insert_sql("timelines", [], schema_timelines, ["frame_count", "event_count"])
    sql_frames = build_insert_sql("timeline_frames", ["match_id", "frame_index", "timestamp_ms", "minute"],
                                  schema_frames, ["raw_json"])
    sql_events = build_insert_sql("timeline_events", ["match_id", "event_index", "frame_index", "minute"],
                                  schema_events, ["raw_json"])

    loaded_matches = 0
    number = 0
    for match_id in match_ids:
        number = number + 1
        if match_id in bad_matches:
            continue
        match = load_json_file(MATCH_FOLDER + "/" + match_id + ".json")

        if match["metadata"]["matchId"] != match_id:
            log_rows.append((match_id, "warning", "file name does not match metadata.matchId"))

        entries = match_entries(match)
        start_ms = match["info"].get("gameStartTimestamp")
        db.execute(sql_matches, build_values(schema_matches, entries, [],
                                             [derive_patch(match["info"].get("gameVersion")),
                                              derive_game_date(start_ms),
                                              json.dumps(match)]))
        loaded_matches = loaded_matches + 1

        participant_count = len(match["info"]["participants"])
        expected_count = len(match["metadata"].get("participants", []))
        if participant_count != expected_count:
            log_rows.append((match_id, "warning", "info.participants has " + str(participant_count)
                             + " players but metadata.participants has " + str(expected_count)))
        if participant_count != 10:
            log_rows.append((match_id, "info", "match has " + str(participant_count) + " players (not 10)"))

        for participant in match["info"]["participants"]:
            participant_id = participant["participantId"]
            puuid = participant.get("puuid")
            is_me = 0
            player_folder = None
            if puuid in tracked:
                is_me = 1
                player_folder = tracked[puuid]
            db.execute(sql_participants, build_values(
                schema_participants, flatten_object(participant, {}, {}, set(), ""),
                [match_id], [is_me, player_folder, json.dumps(participant)]))

            challenges = participant.get("challenges")
            if isinstance(challenges, dict):
                for challenge_name in challenges:
                    value = challenges[challenge_name]
                    db.execute("INSERT INTO participant_challenges VALUES (?, ?, ?, ?, ?)",
                               (match_id, participant_id, challenge_name,
                                to_number_or_none(value), json.dumps(value)))

            perks = participant.get("perks")
            if isinstance(perks, dict):
                for style in perks.get("styles", []):
                    slot = 0
                    for selection in style.get("selections", []):
                        db.execute("INSERT INTO participant_perks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                   (match_id, participant_id, style.get("description"), style.get("style"),
                                    slot, selection.get("perk"), selection.get("var1"),
                                    selection.get("var2"), selection.get("var3"), json.dumps(selection)))
                        slot = slot + 1
                stat_perks = perks.get("statPerks")
                if isinstance(stat_perks, dict):
                    db.execute("INSERT INTO participant_stat_perks VALUES (?, ?, ?, ?, ?, ?)",
                               (match_id, participant_id, stat_perks.get("offense"), stat_perks.get("flex"),
                                stat_perks.get("defense"), json.dumps(stat_perks)))

        for team in match["info"]["teams"]:
            team_id = team["teamId"]
            db.execute(sql_teams, build_values(schema_teams, flatten_object(team, {}, {}, set(), ""),
                                               [match_id], [json.dumps(team)]))
            ban_index = 0
            for ban in team.get("bans", []):
                db.execute("INSERT INTO team_bans VALUES (?, ?, ?, ?, ?, ?)",
                           (match_id, team_id, ban_index, ban.get("championId"), ban.get("pickTurn"),
                            json.dumps(ban)))
                ban_index = ban_index + 1
            objectives = team.get("objectives")
            if isinstance(objectives, dict):
                for objective_name in objectives:
                    objective = objectives[objective_name]
                    first_value = None
                    kills_value = None
                    if isinstance(objective, dict):
                        first_value = objective.get("first")
                        if isinstance(first_value, bool):
                            if first_value:
                                first_value = 1
                            else:
                                first_value = 0
                        kills_value = objective.get("kills")
                    db.execute("INSERT INTO team_objectives VALUES (?, ?, ?, ?, ?, ?)",
                               (match_id, team_id, objective_name, first_value, kills_value,
                                json.dumps(objective)))

        # ---- the timeline for this match
        if match_id not in timeline_ids:
            log_rows.append((match_id, "warning", "no timeline file for this match"))
        elif match_id in bad_timelines:
            log_rows.append((match_id, "error", "timeline file was unreadable, skipped"))
        else:
            timeline = load_json_file(TIMELINE_FOLDER + "/" + match_id + ".json")
            frame_count = len(timeline["info"]["frames"])
            event_count = 0
            frame_index = 0
            event_index = 0
            for frame in timeline["info"]["frames"]:
                frame_ms = frame.get("timestamp")
                participant_frames = frame.get("participantFrames", {})
                for frame_key in participant_frames:
                    participant_frame = participant_frames[frame_key]
                    if str(participant_frame.get("participantId")) != str(frame_key):
                        log_rows.append((match_id, "warning", "frame " + str(frame_index)
                                         + " key " + str(frame_key) + " does not match its participantId"))
                    db.execute(sql_frames, build_values(
                        schema_frames, flatten_object(participant_frame, FRAME_EXPAND, {}, set(), ""),
                        [match_id, frame_index, frame_ms, derive_minute(frame_ms)],
                        [json.dumps(participant_frame)]))
                for event in frame.get("events", []):
                    event_ms = event.get("timestamp")
                    db.execute(sql_events, build_values(
                        schema_events, flatten_object(event, EVENT_EXPAND, EVENT_OVERRIDES, set(), ""),
                        [match_id, event_index, frame_index, derive_minute(event_ms)],
                        [json.dumps(event)]))
                    event_index = event_index + 1
                    event_count = event_count + 1
                frame_index = frame_index + 1
            db.execute(sql_timelines, build_values(schema_timelines, timeline_entries(timeline), [],
                                                   [frame_count, event_count]))

        if number % 25 == 0:
            say("  loaded " + str(number) + " of " + str(len(match_ids)) + " matches")

    for timeline_id in sorted(timeline_ids):
        if timeline_id not in match_ids:
            log_rows.append((timeline_id, "warning", "timeline file has no matching match file, not loaded"))

    # ---- Step 7: player index files, fields_seen, column_map, build_log
    say("Step 7: saving player indexes, fields_seen, column_map, build_log...")
    for item in player_index_files:
        folder_name = item[0]
        entries = load_json_file(item[1])
        for entry in entries:
            entry_match_id = entry.get("matchId")
            db.execute("INSERT OR REPLACE INTO player_matches VALUES (?, ?, ?)",
                       (folder_name, entry_match_id, json.dumps(entry)))
            if entry_match_id not in match_ids:
                log_rows.append((entry_match_id, "warning", "listed in " + folder_name + "/matches.json but no match file"))

    for key in sorted(field_counts):
        db.execute("INSERT INTO fields_seen VALUES (?, ?, ?, ?)", (key[0], key[1], key[2], field_counts[key]))

    all_schemas = [schema_matches, schema_participants, schema_teams, schema_timelines, schema_frames, schema_events]
    for schema in all_schemas:
        for column in schema["order"]:
            db.execute("INSERT INTO column_map VALUES (?, ?, ?, ?)",
                       (schema["table"], column, schema["paths"][column], sql_type_for(schema["types"][column])))

    for row in log_rows:
        db.execute("INSERT INTO build_log (match_id, severity, message) VALUES (?, ?, ?)", row)

    # ---- Step 8: indexes
    say("Step 8: creating indexes...")
    db.execute("CREATE INDEX idx_matches_queue ON matches(queue_id)")
    db.execute("CREATE INDEX idx_participants_match ON participants(match_id)")
    db.execute("CREATE INDEX idx_participants_puuid ON participants(puuid)")
    db.execute("CREATE INDEX idx_participants_champion ON participants(champion_name)")
    db.execute("CREATE INDEX idx_participants_position ON participants(team_position)")
    db.execute("CREATE INDEX idx_participants_me ON participants(is_me)")
    db.execute("CREATE INDEX idx_challenges_match ON participant_challenges(match_id)")
    db.execute("CREATE INDEX idx_challenges_name ON participant_challenges(challenge_name)")
    db.execute("CREATE INDEX idx_perks_match ON participant_perks(match_id)")
    db.execute("CREATE INDEX idx_frames_match ON timeline_frames(match_id)")
    db.execute("CREATE INDEX idx_events_match ON timeline_events(match_id)")
    db.execute("CREATE INDEX idx_events_type ON timeline_events(match_id, type)")
    db.execute("CREATE INDEX idx_player_matches_match ON player_matches(match_id)")

    # ---- Step 9: views (optional, plain joins only)
    if os.path.exists(VIEWS_FILE):
        say("Step 9: creating views from " + VIEWS_FILE + " ...")
        views_file = open(VIEWS_FILE, "r", encoding="utf-8")
        db.executescript(views_file.read())
        views_file.close()
    else:
        say("Step 9: no views.sql found, skipping views")

    # ---- Step 10: hash raw files again and compare
    say("Step 10: hashing raw files (after) and comparing...")
    hashes_after = hash_all(raw_paths)
    changed = 0
    for path in raw_paths:
        if hashes_before[path] != hashes_after[path]:
            print("  CHANGED: " + path)
            changed = changed + 1
        db.execute("INSERT INTO file_hashes VALUES (?, ?)", (path, hashes_before[path]))
    db.commit()
    db.close()
    if changed > 0:
        die(str(changed) + " raw file(s) changed during the build. This must never happen.")
    say("  all " + str(len(raw_paths)) + " raw files unchanged")

    # ---- Summary
    say("")
    say("=== Summary ===")
    db = sqlite3.connect(DB_PATH)
    table_names = ["matches", "participants", "participant_challenges", "participant_perks",
                   "participant_stat_perks", "teams", "team_bans", "team_objectives", "timelines",
                   "timeline_frames", "timeline_events", "player_matches", "fields_seen",
                   "column_map", "build_log", "file_hashes"]
    for table_name in table_names:
        count = db.execute("SELECT COUNT(*) FROM " + table_name).fetchone()[0]
        say("  " + table_name + ": " + str(count) + " rows")
    missing = db.execute("SELECT COUNT(*) FROM matches WHERE match_id NOT IN (SELECT match_id FROM timelines)").fetchone()[0]
    say("  matches with no timeline: " + str(missing))
    say("  database size: " + str(round(os.path.getsize(DB_PATH) / 1000000.0, 1)) + " MB")
    db.close()
    say("Done. Next: python verify_db.py")


main()
