"""
verify_db.py

Checks data/league.db against the raw JSON files. Reads the raw files itself
(it does not reuse build_db.py code) so it is an independent check.

Prints PASS or FAIL for each check. Exit code is non-zero if anything fails.
Never prints PUUIDs or other players' names.

Run:  python verify_db.py
"""

import hashlib
import json
import os
import random
import sqlite3
import sys

os.chdir(os.path.dirname(os.path.abspath(__file__)))

DATA_FOLDER = "data"
MATCH_FOLDER = os.path.join(DATA_FOLDER, "matches")
TIMELINE_FOLDER = os.path.join(DATA_FOLDER, "timelines")
DB_PATH = os.path.join(DATA_FOLDER, "league.db")

FRAME_EXPAND_KEYS = ["championStats", "damageStats", "position"]
EVENT_EXPAND_KEYS = ["position"]

failures = []


def report(name, ok, detail):
    if ok:
        print("PASS  " + name + "  " + detail)
    else:
        print("FAIL  " + name + "  " + detail)
        failures.append(name)
    sys.stdout.flush()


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


def list_ids(folder):
    ids = []
    for name in os.listdir(folder):
        if name.endswith(".json"):
            ids.append(name[:-5])
    ids.sort()
    return ids


def as_stored(value):
    """How build_db stores a scalar: booleans become 0/1."""
    if isinstance(value, bool):
        if value:
            return 1
        return 0
    return value


def paths_of(obj, expand_keys, prefix):
    """Every JSON key path in an object, expanding the same dicts build_db expands."""
    paths = []
    for key in obj:
        value = obj[key]
        if key in expand_keys and isinstance(value, dict):
            for sub_key in value:
                paths.append(prefix + key + "." + sub_key)
        else:
            paths.append(prefix + key)
    return paths


def short_list(items, limit):
    text = ", ".join(items[:limit])
    if len(items) > limit:
        text = text + ", ... (" + str(len(items)) + " total)"
    return text


def main():
    if not os.path.exists(DB_PATH):
        print("FAIL: " + DB_PATH + " does not exist. Run build_db.py first.")
        sys.exit(1)

    db = sqlite3.connect(DB_PATH)
    match_ids = list_ids(MATCH_FOLDER)
    timeline_id_list = list_ids(TIMELINE_FOLDER)
    timeline_ids = set(timeline_id_list)
    print("=== verify_db.py ===")
    print("raw files: " + str(len(match_ids)) + " matches, " + str(len(timeline_id_list)) + " timelines")

    # column_map: (table, json_path) -> column
    column_for_path = {}
    for row in db.execute("SELECT table_name, column_name, json_path FROM column_map"):
        column_for_path[(row[0], row[2])] = row[1]

    # ------------------------------------------------------------
    # Check 1: raw file hashes match what build_db recorded
    # ------------------------------------------------------------
    recorded = {}
    for row in db.execute("SELECT path, sha256 FROM file_hashes"):
        recorded[row[0]] = row[1]
    bad_hashes = []
    for path in sorted(recorded):
        if not os.path.exists(path):
            bad_hashes.append(path + " (missing)")
        elif sha256_of_file(path) != recorded[path]:
            bad_hashes.append(path + " (changed)")
    report("raw file hashes unchanged", len(bad_hashes) == 0 and len(recorded) > 0,
           str(len(recorded)) + " files checked" + ("; " + short_list(bad_hashes, 5) if bad_hashes else ""))

    # ------------------------------------------------------------
    # Load the raw files once, check counts and round trips as we go
    # ------------------------------------------------------------
    expected_matches = 0
    expected_participants = 0
    expected_teams = 0
    expected_frames = 0
    expected_events = 0
    expected_event_types = {}
    expected_challenge_rows = 0
    expected_perk_rows = 0
    expected_bans = 0
    expected_objectives = 0

    participant_count_problems = []
    not_ten_notes = []
    match_round_trip_bad = []
    participant_round_trip_bad = []
    team_round_trip_bad = []
    frame_round_trip_bad = []
    event_round_trip_bad = []
    challenge_set_bad = []
    perk_count_bad = []
    missing_paths = {}   # table -> set of json paths that have no column (stored in raw_json only)

    db_participant_counts = {}
    for row in db.execute("SELECT match_id, COUNT(*) FROM participants GROUP BY match_id"):
        db_participant_counts[row[0]] = row[1]

    db_challenge_sets = {}
    for row in db.execute("SELECT match_id, participant_id, challenge_name FROM participant_challenges"):
        key = (row[0], row[1])
        if key not in db_challenge_sets:
            db_challenge_sets[key] = set()
        db_challenge_sets[key].add(row[2])

    db_perk_counts = {}
    for row in db.execute("SELECT match_id, participant_id, COUNT(*) FROM participant_perks GROUP BY match_id, participant_id"):
        db_perk_counts[(row[0], row[1])] = row[2]

    def note_missing(table, path):
        if (table, path) not in column_for_path:
            if table not in missing_paths:
                missing_paths[table] = set()
            missing_paths[table].add(path)

    number = 0
    for match_id in match_ids:
        number = number + 1
        match = load_json_file(MATCH_FOLDER + "/" + match_id + ".json")
        expected_matches = expected_matches + 1

        # ---- matches round trip and key coverage
        row = db.execute("SELECT raw_json FROM matches WHERE match_id = ?", (match_id,)).fetchone()
        if row is None or json.loads(row[0]) != match:
            match_round_trip_bad.append(match_id)
        for key in match["metadata"]:
            note_missing("matches", "metadata." + key)
        for key in match["info"]:
            if key != "participants" and key != "teams":
                note_missing("matches", "info." + key)

        # ---- participants
        participants = match["info"]["participants"]
        expected_participants = expected_participants + len(participants)
        want = len(match["metadata"]["participants"])
        if db_participant_counts.get(match_id, 0) != want or len(participants) != want:
            participant_count_problems.append(match_id)
        if len(participants) != 10:
            not_ten_notes.append(match_id)

        db_raw = {}
        for prow in db.execute("SELECT participant_id, raw_json FROM participants WHERE match_id = ?", (match_id,)):
            db_raw[prow[0]] = prow[1]
        for participant in participants:
            participant_id = participant["participantId"]
            if participant_id not in db_raw or json.loads(db_raw[participant_id]) != participant:
                participant_round_trip_bad.append(match_id + "#" + str(participant_id))
            for key in participant:
                note_missing("participants", key)

            challenges = participant.get("challenges")
            wanted_names = set()
            if isinstance(challenges, dict):
                for name in challenges:
                    wanted_names.add(name)
            expected_challenge_rows = expected_challenge_rows + len(wanted_names)
            got_names = db_challenge_sets.get((match_id, participant_id), set())
            if got_names != wanted_names:
                challenge_set_bad.append(match_id + "#" + str(participant_id))

            perk_total = 0
            perks = participant.get("perks")
            if isinstance(perks, dict):
                for style in perks.get("styles", []):
                    perk_total = perk_total + len(style.get("selections", []))
            expected_perk_rows = expected_perk_rows + perk_total
            if db_perk_counts.get((match_id, participant_id), 0) != perk_total:
                perk_count_bad.append(match_id + "#" + str(participant_id))

        # ---- teams
        teams = match["info"]["teams"]
        expected_teams = expected_teams + len(teams)
        team_raw = {}
        for trow in db.execute("SELECT team_id, raw_json FROM teams WHERE match_id = ?", (match_id,)):
            team_raw[trow[0]] = trow[1]
        for team in teams:
            if team["teamId"] not in team_raw or json.loads(team_raw[team["teamId"]]) != team:
                team_round_trip_bad.append(match_id + "#" + str(team["teamId"]))
            for key in team:
                note_missing("teams", key)
            expected_bans = expected_bans + len(team.get("bans", []))
            expected_objectives = expected_objectives + len(team.get("objectives", {}))

        # ---- timeline
        if match_id in timeline_ids:
            timeline = load_json_file(TIMELINE_FOLDER + "/" + match_id + ".json")
            for key in timeline["metadata"]:
                note_missing("timelines", "metadata." + key)
            for key in timeline["info"]:
                if key != "frames":
                    note_missing("timelines", "info." + key)

            db_frame_raw = {}
            for frow in db.execute("SELECT frame_index, participant_id, raw_json FROM timeline_frames WHERE match_id = ?", (match_id,)):
                db_frame_raw[(frow[0], frow[1])] = frow[2]
            db_event_raw = {}
            for erow in db.execute("SELECT event_index, raw_json FROM timeline_events WHERE match_id = ?", (match_id,)):
                db_event_raw[erow[0]] = erow[1]

            frame_index = 0
            event_index = 0
            for frame in timeline["info"]["frames"]:
                participant_frames = frame.get("participantFrames", {})
                for frame_key in participant_frames:
                    participant_frame = participant_frames[frame_key]
                    expected_frames = expected_frames + 1
                    lookup = (frame_index, participant_frame["participantId"])
                    if lookup not in db_frame_raw or json.loads(db_frame_raw[lookup]) != participant_frame:
                        frame_round_trip_bad.append(match_id + "@" + str(frame_index))
                    for path in paths_of(participant_frame, FRAME_EXPAND_KEYS, ""):
                        note_missing("timeline_frames", path)
                for event in frame.get("events", []):
                    expected_events = expected_events + 1
                    event_type = str(event.get("type"))
                    if event_type in expected_event_types:
                        expected_event_types[event_type] = expected_event_types[event_type] + 1
                    else:
                        expected_event_types[event_type] = 1
                    if event_index not in db_event_raw or json.loads(db_event_raw[event_index]) != event:
                        event_round_trip_bad.append(match_id + "@" + str(event_index))
                    for path in paths_of(event, EVENT_EXPAND_KEYS, ""):
                        note_missing("timeline_events", path)
                    event_index = event_index + 1
                frame_index = frame_index + 1

        if number % 25 == 0:
            print("  ...checked " + str(number) + " of " + str(len(match_ids)) + " matches")

    # ------------------------------------------------------------
    # Check 2: counts
    # ------------------------------------------------------------
    def count_of(sql):
        return db.execute(sql).fetchone()[0]

    got = count_of("SELECT COUNT(*) FROM matches")
    report("matches count", got == expected_matches, "db " + str(got) + " / files " + str(expected_matches))

    got = count_of("SELECT COUNT(*) FROM participants")
    report("participants count", got == expected_participants, "db " + str(got) + " / files " + str(expected_participants))

    report("participants per match equals metadata.participants (10 for Rift)",
           len(participant_count_problems) == 0,
           "bad matches: " + str(len(participant_count_problems)) + "; matches with a count other than 10: " + str(len(not_ten_notes)))

    got = count_of("SELECT COUNT(*) FROM teams")
    report("teams count (2 per match)", got == expected_teams, "db " + str(got) + " / files " + str(expected_teams))

    got = count_of("SELECT COUNT(*) FROM timeline_frames")
    report("timeline frame rows (frames x players)", got == expected_frames, "db " + str(got) + " / files " + str(expected_frames))

    got = count_of("SELECT COUNT(*) FROM timeline_events")
    report("timeline events total", got == expected_events, "db " + str(got) + " / files " + str(expected_events))

    db_event_types = {}
    for row in db.execute("SELECT type, COUNT(*) FROM timeline_events GROUP BY type"):
        db_event_types[str(row[0])] = row[1]
    type_problems = []
    for event_type in sorted(expected_event_types):
        if db_event_types.get(event_type, 0) != expected_event_types[event_type]:
            type_problems.append(event_type)
    for event_type in sorted(db_event_types):
        if event_type not in expected_event_types:
            type_problems.append(event_type)
    report("timeline events per type", len(type_problems) == 0,
           str(len(expected_event_types)) + " event types" + ("; bad: " + short_list(type_problems, 10) if type_problems else ""))

    got = count_of("SELECT COUNT(*) FROM participant_challenges")
    report("challenge rows (absent challenge = no row)", got == expected_challenge_rows,
           "db " + str(got) + " / files " + str(expected_challenge_rows))
    report("challenge names match for every player", len(challenge_set_bad) == 0,
           "mismatches: " + str(len(challenge_set_bad)) + (" e.g. " + short_list(challenge_set_bad, 3) if challenge_set_bad else ""))

    got = count_of("SELECT COUNT(*) FROM participant_perks")
    report("rune selection rows", got == expected_perk_rows and len(perk_count_bad) == 0,
           "db " + str(got) + " / files " + str(expected_perk_rows))
    got = count_of("SELECT COUNT(*) FROM team_bans")
    report("team_bans rows", got == expected_bans, "db " + str(got) + " / files " + str(expected_bans))
    got = count_of("SELECT COUNT(*) FROM team_objectives")
    report("team_objectives rows", got == expected_objectives, "db " + str(got) + " / files " + str(expected_objectives))

    missing_timeline_ids = []
    for match_id in match_ids:
        if match_id not in timeline_ids:
            missing_timeline_ids.append(match_id)
    got = count_of("SELECT COUNT(*) FROM timelines")
    report("timelines rows", got == len(match_ids) - len(missing_timeline_ids),
           "db " + str(got) + "; matches with no timeline: " + str(len(missing_timeline_ids)))

    # ------------------------------------------------------------
    # Check 3: round trips (raw_json decodes to exactly the original)
    # ------------------------------------------------------------
    report("round trip: matches", len(match_round_trip_bad) == 0, "bad: " + str(len(match_round_trip_bad)))
    report("round trip: participants", len(participant_round_trip_bad) == 0,
           "bad: " + str(len(participant_round_trip_bad)) + " of " + str(expected_participants))
    report("round trip: teams", len(team_round_trip_bad) == 0, "bad: " + str(len(team_round_trip_bad)))
    report("round trip: timeline frames", len(frame_round_trip_bad) == 0,
           "bad: " + str(len(frame_round_trip_bad)) + " of " + str(expected_frames))
    report("round trip: timeline events", len(event_round_trip_bad) == 0,
           "bad: " + str(len(event_round_trip_bad)) + " of " + str(expected_events))

    # ------------------------------------------------------------
    # Check 4: key coverage. Every key is inside raw_json (proved by the round
    # trips above). Keys listed here have no column of their own.
    # ------------------------------------------------------------
    total_missing = 0
    for table in sorted(missing_paths):
        total_missing = total_missing + len(missing_paths[table])
    report("key coverage (every key has a column or is inside raw_json)",
           len(match_round_trip_bad) + len(participant_round_trip_bad) + len(team_round_trip_bad)
           + len(frame_round_trip_bad) + len(event_round_trip_bad) == 0,
           "keys with no column of their own: " + str(total_missing))
    for table in sorted(missing_paths):
        print("      " + table + ": " + short_list(sorted(missing_paths[table]), 20))

    # ------------------------------------------------------------
    # Check 5: spot check 25 random values against the raw files
    # ------------------------------------------------------------
    rng = random.Random()
    spot_bad = []
    spot_good = 0
    simple_fields = ["kills", "deaths", "assists", "goldEarned", "totalMinionsKilled", "visionScore"]
    for n in range(25):
        match_id = rng.choice(match_ids)
        match = load_json_file(MATCH_FOLDER + "/" + match_id + ".json")
        participant = rng.choice(match["info"]["participants"])
        participant_id = participant["participantId"]
        kind = n % 4
        label = ""
        expected_value = None
        got_value = None

        if kind == 0:
            field = rng.choice(simple_fields)
            column = column_for_path[("participants", field)]
            expected_value = participant[field]
            row = db.execute('SELECT "' + column + '" FROM participants WHERE match_id = ? AND participant_id = ?',
                             (match_id, participant_id)).fetchone()
            got_value = row[0]
            label = match_id + " player " + str(participant_id) + " " + field

        elif kind == 1:
            challenges = participant.get("challenges", {})
            names = sorted(challenges.keys())
            name = rng.choice(names)
            expected_value = challenges[name]
            row = db.execute("SELECT value_json FROM participant_challenges WHERE match_id = ? AND participant_id = ? AND challenge_name = ?",
                             (match_id, participant_id, name)).fetchone()
            if row is None:
                got_value = "NO ROW"
            else:
                got_value = json.loads(row[0])
            label = match_id + " player " + str(participant_id) + " challenge " + name

        elif kind == 2:
            if match_id in timeline_ids:
                timeline = load_json_file(TIMELINE_FOLDER + "/" + match_id + ".json")
                frames = timeline["info"]["frames"]
                frame_index = min(10, len(frames) - 1)
                participant_frame = frames[frame_index]["participantFrames"][str(participant_id)]
                field = rng.choice(["minionsKilled", "totalGold", "xp", "level"])
                column = column_for_path[("timeline_frames", field)]
                expected_value = participant_frame[field]
                row = db.execute('SELECT "' + column + '" FROM timeline_frames WHERE match_id = ? AND frame_index = ? AND participant_id = ?',
                                 (match_id, frame_index, participant_id)).fetchone()
                got_value = row[0]
                label = match_id + " player " + str(participant_id) + " frame " + str(frame_index) + " " + field
            else:
                continue

        else:
            if match_id in timeline_ids:
                timeline = load_json_file(TIMELINE_FOLDER + "/" + match_id + ".json")
                all_events = []
                for frame in timeline["info"]["frames"]:
                    for event in frame.get("events", []):
                        all_events.append(event)
                position = rng.randrange(len(all_events))
                event = all_events[position]
                type_column = column_for_path[("timeline_events", "type")]
                time_column = column_for_path[("timeline_events", "timestamp")]
                expected_value = [event["type"], event["timestamp"]]
                row = db.execute('SELECT "' + type_column + '", "' + time_column + '" FROM timeline_events WHERE match_id = ? AND event_index = ?',
                                 (match_id, position)).fetchone()
                got_value = [row[0], row[1]]
                label = match_id + " event " + str(position) + " type+timestamp"
            else:
                continue

        if as_stored(expected_value) == got_value:
            spot_good = spot_good + 1
        else:
            spot_bad.append(label + " (file " + str(expected_value) + ", db " + str(got_value) + ")")
    report("spot check of 25 random values", len(spot_bad) == 0,
           str(spot_good) + " matched" + ("; bad: " + short_list(spot_bad, 3) if spot_bad else ""))

    # ------------------------------------------------------------
    # Check 6: raw hashes once more, at the end
    # ------------------------------------------------------------
    bad_hashes = []
    for path in sorted(recorded):
        if not os.path.exists(path) or sha256_of_file(path) != recorded[path]:
            bad_hashes.append(path)
    report("raw file hashes unchanged (end of verify)", len(bad_hashes) == 0, str(len(recorded)) + " files checked")

    log_errors = count_of("SELECT COUNT(*) FROM build_log WHERE severity = 'error'")
    log_all = count_of("SELECT COUNT(*) FROM build_log")
    report("build_log has no errors", log_errors == 0, str(log_all) + " log rows, " + str(log_errors) + " errors")

    db.close()
    print("")
    if len(failures) > 0:
        print("RESULT: FAIL (" + str(len(failures)) + " check(s) failed)")
        sys.exit(1)
    print("RESULT: PASS (all checks)")


main()
