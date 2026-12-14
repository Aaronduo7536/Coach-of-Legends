"""
riot_ingest.py

Step 1 of the League project: download your Summoner's Rift matches and timelines
from the Riot API and cache every one as a JSON file on disk.

Setup:
  1. pip install requests
  2. Make a file named .env next to this script with one line:
         RIOT_API_KEY=RGAPI-your-key-here
     and add .env to .gitignore so the key never gets committed.
  3. Run:  python riot_ingest.py "Name" TAG          one player
           python riot_ingest.py --roster             everyone in data/players/roster.json
           add --new to only fetch games newer than the newest one already saved for that player
           add --since 2026-12-13 to only fetch games on or after that date (combine with --new: the later wins)
     (or set GAME_NAME and TAG_LINE below and run with no arguments)

Folder layout:
  data/matches/               shared, one file per match (all 10 players inside)
  data/timelines/             shared, one file per match
  data/players/<Name_TAG>/    account.json and matches.json (that player's games)
  data/players/roster.json    the accounts to track (name, tag, note)
  data/missing.json           matches/timelines Riot said 404 for, so they are never asked for again

Re-running is safe. Anything already saved in the data folder is skipped.
Not tested against the live API yet, so read the first run's prints closely.
"""

import json
import os
import sys
import time
from urllib.parse import quote

import requests

# ---------------------------------------------------------------
# Settings you edit
# ---------------------------------------------------------------
GAME_NAME = "Elder Andre"        # the part before the #
TAG_LINE = "Jesus"              # the part after the #
REGIONAL_HOST = "americas.api.riotgames.com"

# Rift queues: 420 = ranked solo/duo, 440 = ranked flex, 400 = normal draft, 430 = normal blind
RIFT_QUEUES = [420, 440, 400, 430]

MAX_GAMES_PER_QUEUE = 100     # raise this once the first run works
SECONDS_BETWEEN_CALLS = 1.3   # 100 calls per 2 minutes = at most 1 call every 1.2 seconds

DATA_FOLDER = "data"
MATCH_FOLDER = os.path.join(DATA_FOLDER, "matches")
TIMELINE_FOLDER = os.path.join(DATA_FOLDER, "timelines")
PLAYERS_FOLDER = os.path.join(DATA_FOLDER, "players")
PLAYER_FOLDER = ""   # set in main() once we know who we are downloading for


# ---------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------
def load_api_key():
    """Read RIOT_API_KEY from the .env file in the same folder as this script."""
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(env_path):
        print("ERROR: no .env file found at " + env_path)
        sys.exit(1)

    env_file = open(env_path, "r")
    for line in env_file:
        line = line.strip()
        name, equals, value = line.partition("=")
        if equals and name.strip() in ("RIOT_API_KEY", "LOL_API"):
            env_file.close()
            return value.strip().strip('"').strip("'")
    env_file.close()

    print("ERROR: .env exists but has no RIOT_API_KEY= or LOL_API= line")
    sys.exit(1)


def make_folders():
    os.makedirs(MATCH_FOLDER, exist_ok=True)
    os.makedirs(TIMELINE_FOLDER, exist_ok=True)
    os.makedirs(PLAYER_FOLDER, exist_ok=True)


def player_folder_name():
    """Folder name like Elder-Andre_jesus (spaces become dashes)."""
    return (GAME_NAME + "_" + TAG_LINE.lower()).replace(" ", "-")


def save_json(path, data):
    out_file = open(path, "w")
    json.dump(data, out_file)
    out_file.close()


def load_json(path):
    in_file = open(path, "r")
    data = json.load(in_file)
    in_file.close()
    return data


def riot_get(url, params, headers):
    """
    One API call with pacing.
      200 -> return the parsed JSON
      404 -> return None (match or timeline not available)
      429 -> wait the Retry-After time, then try again
      401/403 -> key is expired or wrong, stop the whole script
    """
    while True:
        time.sleep(SECONDS_BETWEEN_CALLS)
        response = requests.get(url, params=params, headers=headers, timeout=30)
        status = response.status_code

        if status == 200:
            return response.json()

        if status == 404:
            print("  404 not found: " + url)
            return None

        if status == 429:
            wait_seconds = int(response.headers.get("Retry-After", "10"))
            print("  429 rate limited. Waiting " + str(wait_seconds) + " seconds...")
            time.sleep(wait_seconds + 1)
            continue

        if status == 401 or status == 403:
            print("ERROR " + str(status) + ": your key is missing, wrong, or expired.")
            print("Check the key in .env against the developer portal.")
            sys.exit(1)

        print("ERROR: unexpected status " + str(status) + " for " + url)
        print(response.text[:300])
        sys.exit(1)


# ---------------------------------------------------------------
# Steps
# ---------------------------------------------------------------
def get_puuid(headers):
    account_file = os.path.join(PLAYER_FOLDER, "account.json")
    if os.path.exists(account_file):
        account = load_json(account_file)
        print("Using saved account: " + account["gameName"] + "#" + account["tagLine"])
        return account["puuid"]

    print("Step 1: looking up your Riot ID...")
    url = (
        "https://" + REGIONAL_HOST
        + "/riot/account/v1/accounts/by-riot-id/"
        + quote(GAME_NAME, safe="") + "/" + quote(TAG_LINE, safe="")
    )
    account = riot_get(url, None, headers)
    if account is None:
        print("ERROR: Riot ID not found. Check GAME_NAME and TAG_LINE.")
        sys.exit(1)

    save_json(account_file, account)
    print("  Found PUUID starting with " + account["puuid"][:8])
    return account["puuid"]


def get_match_ids(puuid, queue_id, headers, start_time=None):
    """Page through match ID lists, 100 at a time, up to MAX_GAMES_PER_QUEUE."""
    print("Step 2: listing match IDs for queue " + str(queue_id) + "...")
    url = "https://" + REGIONAL_HOST + "/lol/match/v5/matches/by-puuid/" + puuid + "/ids"

    all_ids = []
    start = 0
    while len(all_ids) < MAX_GAMES_PER_QUEUE:
        count = MAX_GAMES_PER_QUEUE - len(all_ids)
        if count > 100:
            count = 100
        params = {"queue": queue_id, "start": start, "count": count}
        if start_time is not None:
            params["startTime"] = start_time     # epoch seconds: Riot only lists games after this
        page = riot_get(url, params, headers)

        if page is None or len(page) == 0:
            break

        for match_id in page:
            all_ids.append(match_id)
        start = start + len(page)

        if len(page) < count:
            break

    print("  Found " + str(len(all_ids)) + " matches")
    return all_ids


MISSING_FILE = os.path.join(DATA_FOLDER, "missing.json")
MISSING = set()      # "match:<id>" / "timeline:<id>" that Riot answered 404 for


def load_missing():
    if os.path.exists(MISSING_FILE):
        for item in load_json(MISSING_FILE):
            MISSING.add(item)


def save_missing():
    save_json(MISSING_FILE, sorted(MISSING))


def download_match_and_timeline(match_id, headers):
    """Returns the number of API calls it had to make (0 when everything was already on disk)."""
    match_path = os.path.join(MATCH_FOLDER, match_id + ".json")
    timeline_path = os.path.join(TIMELINE_FOLDER, match_id + ".json")
    calls = 0

    if not os.path.exists(match_path) and "match:" + match_id not in MISSING:
        url = "https://" + REGIONAL_HOST + "/lol/match/v5/matches/" + match_id
        match_data = riot_get(url, None, headers)
        calls = calls + 1
        if match_data is not None:
            save_json(match_path, match_data)
            print("  " + match_id + ": saved match")
        else:
            MISSING.add("match:" + match_id)
            save_missing()

    if not os.path.exists(match_path):
        return calls     # no match file, a timeline alone is useless

    if not os.path.exists(timeline_path) and "timeline:" + match_id not in MISSING:
        url = "https://" + REGIONAL_HOST + "/lol/match/v5/matches/" + match_id + "/timeline"
        timeline_data = riot_get(url, None, headers)
        calls = calls + 1
        if timeline_data is not None:
            save_json(timeline_path, timeline_data)
            print("  " + match_id + ": saved timeline")
        else:
            MISSING.add("timeline:" + match_id)
            save_missing()
    return calls


def newest_saved_game(folder):
    """Start time (epoch seconds) of the newest game in a player's matches.json, or None."""
    index_path = os.path.join(folder, "matches.json")
    if not os.path.exists(index_path):
        return None
    games = load_json(index_path)
    if len(games) == 0:
        return None
    return int(max(g["gameStartTimestamp"] for g in games) / 1000)


def build_player_index(puuid):
    """List every saved match this player is in, newest first, into matches.json."""
    games = []
    for file_name in os.listdir(MATCH_FOLDER):
        match = load_json(os.path.join(MATCH_FOLDER, file_name))
        for p in match["info"]["participants"]:
            if p["puuid"] == puuid:
                games.append({
                    "matchId": match["metadata"]["matchId"],
                    "queueId": match["info"]["queueId"],
                    "gameMode": match["info"]["gameMode"],
                    "gameStartTimestamp": match["info"]["gameStartTimestamp"],
                    "championName": p["championName"],
                    "teamPosition": p["teamPosition"],
                    "win": p["win"],
                })
    games.sort(key=lambda g: g["gameStartTimestamp"], reverse=True)
    save_json(os.path.join(PLAYER_FOLDER, "matches.json"), games)
    print("Indexed " + str(len(games)) + " games for this player.")


def run_player(name, tag, new_only, headers, since=None):
    global GAME_NAME, TAG_LINE, PLAYER_FOLDER
    GAME_NAME = name
    TAG_LINE = tag
    PLAYER_FOLDER = os.path.join(PLAYERS_FOLDER, player_folder_name())
    make_folders()
    print("=" * 60)
    print("Player: " + name + "#" + tag + "  ->  " + PLAYER_FOLDER)

    puuid = get_puuid(headers)

    start_time = None
    if new_only:
        start_time = newest_saved_game(PLAYER_FOLDER)
        if start_time is not None:
            print("  --new: only games after " + time.strftime("%Y-%m-%d %H:%M", time.localtime(start_time)))

    if since is not None and (start_time is None or since > start_time):
        start_time = since
        print("  --since: only games on or after " + time.strftime("%Y-%m-%d", time.localtime(since)))

    # 1. list every ID first, so the plan is known before downloading anything
    all_ids = []
    for queue_id in RIFT_QUEUES:
        for match_id in get_match_ids(puuid, queue_id, headers, start_time):
            if match_id not in all_ids:
                all_ids.append(match_id)

    todo = []
    for match_id in all_ids:
        match_have = os.path.exists(os.path.join(MATCH_FOLDER, match_id + ".json")) or "match:" + match_id in MISSING
        line_have = os.path.exists(os.path.join(TIMELINE_FOLDER, match_id + ".json")) or "timeline:" + match_id in MISSING
        if not (match_have and line_have):
            todo.append(match_id)
    print("Step 3: " + str(len(all_ids)) + " games listed, " + str(len(all_ids) - len(todo))
          + " already saved, " + str(len(todo)) + " to download (about "
          + str(int(len(todo) * 2 * SECONDS_BETWEEN_CALLS / 60) + 1) + " min)")

    number = 0
    for match_id in todo:
        number = number + 1
        print("Game " + str(number) + " of " + str(len(todo)))
        download_match_and_timeline(match_id, headers)

    build_player_index(puuid)


def load_roster():
    path = os.path.join(PLAYERS_FOLDER, "roster.json")
    if not os.path.exists(path):
        print("ERROR: " + path + " not found")
        sys.exit(1)
    return load_json(path)


def main():
    argv = sys.argv[1:]
    since = None
    if "--since" in argv:
        at = argv.index("--since")
        since = int(time.mktime(time.strptime(argv[at + 1], "%Y-%m-%d")))
        del argv[at:at + 2]
    args = [a for a in argv if not a.startswith("--")]
    new_only = "--new" in sys.argv
    api_key = load_api_key()
    headers = {"X-Riot-Token": api_key}
    os.makedirs(PLAYERS_FOLDER, exist_ok=True)
    os.makedirs(MATCH_FOLDER, exist_ok=True)
    os.makedirs(TIMELINE_FOLDER, exist_ok=True)
    load_missing()

    if "--roster" in sys.argv:
        for entry in load_roster():
            run_player(entry["name"], entry["tag"], new_only, headers, since)
    elif len(args) >= 2:
        run_player(args[0], args[1], new_only, headers, since)
    else:
        run_player(GAME_NAME, TAG_LINE, new_only, headers, since)

    print("Done. Files are in the '" + DATA_FOLDER + "' folder. Next: python build_db.py")


main()
