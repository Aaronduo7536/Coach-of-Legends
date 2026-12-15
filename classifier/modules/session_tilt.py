"""
classifier/modules/session_tilt.py

Module 5: Does your win rate drop after losses or late in a session?  Your own games only.

  logit(p_g) = b0 + b1 * game#_g + b2 * lostLast_g + b3 * lossStreak_g
Null distribution: shuffle the result order inside each session 1,000 times and refit.
A coefficient counts when it is beyond the 2.5th / 97.5th percentile of its shuffled values.
"""

import random

import numpy as np

from classifier import cards as C
from classifier import data as data_loader
from classifier import definitions as D
from classifier import stats_toolkit as T

VERBOSE = False
MODULE = "session_tilt"
N_SHUFFLES = 1000


def say(text):
    if VERBOSE:
        print("[session_tilt] " + text)


def split_sessions(games):
    """
    games: list of dicts with start_ms, end_ms, win, sorted by start.
    A new session starts when the gap between one game's end and the next game's start is >= 60 min.
    """
    sessions = []
    current = []
    gap_ms = D.SESSION_GAP_MIN * 60 * 1000
    for g in games:
        if len(current) == 0:
            current.append(g)
            continue
        gap = g["start_ms"] - current[-1]["end_ms"]
        if gap < gap_ms:
            current.append(g)
        else:
            sessions.append(current)
            current = [g]
    if len(current) > 0:
        sessions.append(current)
    return sessions


def features_for_session(wins):
    """Rows of [game#, lostLast, lossStreak] for a list of results in order."""
    rows = []
    streak = 0
    for i in range(len(wins)):
        lost_last = 0
        if i > 0 and wins[i - 1] == 0:
            lost_last = 1
        rows.append([i + 1, lost_last, streak])
        if wins[i] == 0:
            streak += 1
        else:
            streak = 0
    return rows


def build_matrix(sessions, shuffle_rng=None):
    X = []
    y = []
    for s in sessions:
        wins = [g["win"] for g in s]
        if shuffle_rng is not None:
            shuffle_rng.shuffle(wins)
        X = X + features_for_session(wins)
        y = y + wins
    return X, y


def fit_coefs(X, y):
    if len(set(y)) < 2:
        return None
    intercept, coefs = T.fit_logistic(X, y, True)
    return coefs


def session_label(b, null_lo, null_hi, n_sessions):
    """Pure rule (unit tested). b/null_lo/null_hi are length-3 lists for game#, lostLast, lossStreak."""
    if n_sessions < D.MIN_SESSIONS:
        return "Not enough sessions"
    if b[1] < null_lo[1] or b[2] < null_lo[2]:
        return "Wins less after a loss"
    if b[0] < null_lo[0]:
        return "Late-session fade"
    return "Steady"


def win_rate_row(name, wins, n):
    lo, hi = T.wilson(wins, n)
    if n == 0:
        return [name, 0, None, None, None]
    return [name, n, C.r(wins / n * 100), C.r(lo * 100), C.r(hi * 100)]


def load_sessions(db):
    """My sessions (lists of game dicts in play order); every game I played, excluding any left out of this run."""
    all_mine = []
    for r in db.execute("SELECT match_id, is_me, win, game_start, game_duration FROM player_game_features WHERE is_me = 1"):
        if r["match_id"] in D.EXCLUDED_MATCHES:
            continue
        all_mine.append(dict(r))
    games = []
    for g in all_mine:
        if g["game_start"] is None or g["game_duration"] is None:
            continue
        games.append({"match_id": g["match_id"], "start_ms": g["game_start"],
                      "end_ms": g["game_start"] + g["game_duration"] * 1000, "win": g["win"]})
    games.sort(key=lambda x: x["start_ms"])
    return split_sessions(games)


def per_game_metrics(game_rows, db, **kwargs):
    """
    Per-game metrics of this module: {metric: {(match_id, pid): value}}.  Only MY games exist (no pooled rows).
      session_after_loss  win - my overall win rate, for games played right after a loss in the same session
                          (good direction +1); every other game is absent.
    """
    sessions = load_sessions(db)
    games = []
    for s in sessions:
        games = games + s
    if len(games) == 0:
        return {"session_after_loss": {}}
    overall = sum(g["win"] for g in games) / float(len(games))
    pid_of = {}
    for g in game_rows:
        if g["is_me"] == 1:
            pid_of[g["match_id"]] = g["participant_id"]
    out = {}
    for session in sessions:
        for i in range(1, len(session)):
            if session[i - 1]["win"] != 0:
                continue
            match_id = session[i]["match_id"]
            if match_id in pid_of:
                out[(match_id, pid_of[match_id])] = session[i]["win"] - overall
    say("per-game session metric for %d games after a loss (overall win rate %.3f)" % (len(out), overall))
    return {"session_after_loss": out}


def build_cards(game_rows):
    mine = [g for g in game_rows if g["is_me"] == 1]
    games = []
    for g in mine:
        if g["game_start"] is None or g["game_duration"] is None:
            continue
        games.append({"start_ms": g["game_start"], "end_ms": g["game_start"] + g["game_duration"] * 1000, "win": g["win"]})
    games.sort(key=lambda x: x["start_ms"])
    sessions = split_sessions(games)
    long_sessions = [s for s in sessions if len(s) >= 3]
    say("%d games, %d sessions, %d with 3+ games" % (len(games), len(sessions), len(long_sessions)))
    if len(long_sessions) < D.MIN_SESSIONS:
        return [C.not_enough_card(MODULE, "ALL", "Only %d sessions with 3+ games; %d are needed."
                                  % (len(long_sessions), D.MIN_SESSIONS))]

    X, y = build_matrix(sessions)
    b = fit_coefs(X, y)
    rng = random.Random(D.RANDOM_SEED)
    shuffled = []
    for i in range(N_SHUFFLES):
        Xs, ys = build_matrix(sessions, rng)
        coefs = fit_coefs(Xs, ys)
        if coefs is not None:
            shuffled.append(coefs)
    arr = np.array(shuffled)
    null_lo = [float(np.percentile(arr[:, j], 2.5)) for j in range(3)]
    null_hi = [float(np.percentile(arr[:, j], 97.5)) for j in range(3)]
    label = session_label(b, null_lo, null_hi, len(long_sessions))
    say("coefs %s null_lo %s null_hi %s -> %s" % ([round(v, 3) for v in b], [round(v, 3) for v in null_lo],
                                                  [round(v, 3) for v in null_hi], label))

    # tables
    by_number = {1: [0, 0], 2: [0, 0], 3: [0, 0], 4: [0, 0], 5: [0, 0]}
    after = {"after a win": [0, 0], "after a loss": [0, 0]}
    total_wins = 0
    for s in sessions:
        for i in range(len(s)):
            k = min(i + 1, 5)
            by_number[k][0] += s[i]["win"]
            by_number[k][1] += 1
            total_wins += s[i]["win"]
            if i > 0:
                name = "after a win" if s[i - 1]["win"] == 1 else "after a loss"
                after[name][0] += s[i]["win"]
                after[name][1] += 1
    overall = total_wins / float(len(games))
    rows = []
    for k in [1, 2, 3, 4, 5]:
        rows.append(win_rate_row("Game %s" % (str(k) if k < 5 else "5+"), by_number[k][0], by_number[k][1]))
    for name in ["after a win", "after a loss"]:
        rows.append(win_rate_row("Game " + name, after[name][0], after[name][1]))

    # cap rule: last game number whose interval still overlaps the overall win rate
    cap = 5
    for k in [1, 2, 3, 4, 5]:
        n = by_number[k][1]
        if n == 0:
            continue
        lo, hi = T.wilson(by_number[k][0], n)
        if not (lo <= overall <= hi):
            cap = k - 1 if k > 1 else 1
            break
    rule = "No session rule needed."
    if label == "Wins less after a loss":
        rule = "Consider stopping after 2 losses in a row."
    elif label == "Late-session fade":
        rule = "Cap sessions at %d games." % cap

    why = [
        "%d games in %d sessions (%d with 3+ games); overall win rate %.0f%%." % (
            len(games), len(sessions), len(long_sessions), overall * 100),
        "Coefficients (game number, lost last, loss streak): %s." % ", ".join("%+.2f" % v for v in b),
        "Shuffled-order 2.5th percentiles: %s." % ", ".join("%+.2f" % v for v in null_lo),
        rule,
    ]
    confidence = "confirmed" if label in ("Wins less after a loss", "Late-session fade") else "confirmed"
    key_value = C.r(after["after a loss"][0] / float(after["after a loss"][1]) * 100 if after["after a loss"][1] else 0.0)
    card = C.make_card(
        MODULE, "ALL", label, confidence, headline_for(label), "Win % after a loss", key_value, "%",
        ["Group", "Games", "Win %", "Wilson low", "Wilson high"], rows, why,
        ["\\text{logit}(p_g) = b_0 + b_1 \\cdot \\text{game\\#}_g + b_2 \\cdot \\text{lostLast}_g + b_3 \\cdot \\text{lossStreak}_g"],
        ["Uses only your games, all roles together. Sessions are runs of games with under 60 minutes between games.",
         "Significance comes from shuffling the order of results inside each session 1,000 times, not from a formula.",
         "Win rates by game number have wide intervals; treat small gaps as noise."])
    card["session_rule"] = rule if label in ("Wins less after a loss", "Late-session fade") else None
    return [card]


def headline_for(label):
    return {
        "Wins less after a loss": "You tend to win less in the game right after a loss (more than shuffled results would explain).",
        "Late-session fade": "Your win rate drops the longer a session runs.",
        "Steady": "Your results do not change with losses or session length beyond chance.",
        "Not enough sessions": "Not enough long sessions yet.",
    }.get(label, "")


def run(role=None, db=None, game_rows=None, status=None, **kwargs):
    own = db is None
    if own:
        db = data_loader.open_db()
    if game_rows is None:
        game_rows = data_loader.load_game_rows(db)
    # sessions need every game you played, including ones without a usable lane opponent
    all_mine = []
    for r in db.execute("SELECT match_id, is_me, win, game_start, game_duration FROM player_game_features WHERE is_me = 1"):
        if r["match_id"] in D.EXCLUDED_MATCHES:
            continue
        all_mine.append(dict(r))
    cards = build_cards(all_mine)
    if own:
        db.close()
    return cards
