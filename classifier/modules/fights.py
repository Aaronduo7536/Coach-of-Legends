"""
classifier/modules/fights.py

Module 9: Do your team's fights go better when you are in them?

A fight is a cluster of 3+ kills (already built).  A team wins a fight when it got more kills in it.
Pooled model:  p_f = sigmoid(b * team_gold_diff_at_start / 1000)  (no intercept: fights are symmetric)
  Impact = mean(y - p | you present) - mean(y - p | your team fought without you)
z comes from a bootstrap over matches: SE = standard deviation of Impact over resamples.

The cards above are descriptive (whole game).  What feeds Takeaways is the leak-safe per-game metric
`fight_impact_20`: for each player-game, the sum of (won - p_f) over the team fights that START before 20:00 and that
the player was in, divided by (n_fights + 3).  per_game_metrics() returns it for every player (mine and the pool), so
the ordinary z / d / validation / cross-role math treats it like any other feature.  Fights are approximate: a fight is
a cluster of 3+ kills.
"""

import numpy as np

from classifier import cards as C
from classifier import data as data_loader
from classifier import definitions as D
from classifier import events as E
from classifier import stats_toolkit as T

VERBOSE = False
MODULE = "fights"


def say(text):
    if VERBOSE:
        print("[fights] " + text)


def fight_label(n_present, z):
    """Pure rule (unit tested)."""
    if n_present < D.MIN_FIGHTS_PRESENT:
        return "Not enough fights"
    if z >= D.Z_SINGLE:
        return "Fight swinger"
    if z <= -D.Z_SINGLE:
        return "Struggles in fights"
    return "Neutral in fights"


def team_of(pid):
    return 100 if pid <= 5 else 200


def build_team_fight_rows(wanted_matches, max_start_ms=None):
    """
    One row per (fight, team) with a clear winner and at least one player of that team involved.
    max_start_ms: when given, only fights that start before this time (the takeaway metric uses 20:00).
    """
    fights = E.load_fights()
    kills = E.load_kills()
    gold = E.load_team_gold()
    rows = []
    for match_id in wanted_matches:
        match_kills = kills.get(match_id, [])
        for f in fights.get(match_id, []):
            if max_start_ms is not None and f["start"] >= max_start_ms:
                continue
            tally = {100: 0, 200: 0}
            for k in match_kills:
                if k["ts"] < f["start"]:
                    continue
                if k["ts"] > f["end"]:
                    break
                if k["killer"] is not None and k["killer"] > 0:
                    tally[team_of(k["killer"])] += 1
            if tally[100] == tally[200]:
                continue
            frame_index = int(f["start"] // 60000)
            for team in (100, 200):
                members = [p for p in f["participants"] if team_of(p) == team]
                if len(members) == 0:
                    continue
                diff = gold.get((match_id, team, frame_index))
                if diff is None:
                    continue
                rows.append({"match_id": match_id, "fight_id": f["id"], "team": team, "members": members,
                             "y": 1 if tally[team] > tally[100 if team == 200 else 200] else 0,
                             "x": diff / 1000.0})
    return rows


SHRINK_FIGHTS = 3          # fight_impact_20 = sum(y - p) / (n_fights + 3): few fights pull the value toward 0


def per_game_metrics(game_rows, db=None, **kwargs):
    """
    Per-game metrics of this module: {metric: {(match_id, pid): value}}.
      fight_impact_20      = sum over the player's team fights that START before 20:00 of (won - p), divided by
                             (n_fights + 3).  Games with no such fight are absent.
      fight_impact_20_sum  = the plain sum (audit comparison only, never a candidate)
    """
    limit_ms = D.FIGHT_WINDOW_MIN * 60 * 1000
    wanted = sorted(set(g["match_id"] for g in game_rows))
    rows = build_team_fight_rows(wanted, limit_ms)
    say("fight_impact_20: %d team-fight rows before %d:00" % (len(rows), D.FIGHT_WINDOW_MIN))
    my_team = {}
    for g in game_rows:
        if g["is_me"] == 1:
            my_team[g["match_id"]] = g["team_id"]
    X = []
    y = []
    groups = []
    is_me = []
    for r in rows:
        X.append([r["x"]])
        y.append(r["y"])
        groups.append(r["match_id"])
        if my_team.get(r["match_id"]) == r["team"]:
            is_me.append(1)
        else:
            is_me.append(0)
    p = T.cross_fit_expected(X, y, groups, is_me, fit_intercept=False)
    sums = {}
    counts = {}
    for i in range(len(rows)):
        resid = rows[i]["y"] - p[i]
        for pid in rows[i]["members"]:
            key = (rows[i]["match_id"], pid)
            sums[key] = sums.get(key, 0.0) + resid
            counts[key] = counts.get(key, 0) + 1
    shrunk = {}
    for key in sums:
        shrunk[key] = sums[key] / (counts[key] + SHRINK_FIGHTS)
    say("fight_impact_20: %d player-games have a value" % len(shrunk))
    return {"fight_impact_20": shrunk, "fight_impact_20_sum": sums}


def impact_from(recs):
    """recs = list of dict(present_n, present_sum, absent_n, absent_sum)."""
    pn = sum(r["present_n"] for r in recs)
    an = sum(r["absent_n"] for r in recs)
    if pn == 0 or an == 0:
        return None
    ps = sum(r["present_sum"] for r in recs)
    a_s = sum(r["absent_sum"] for r in recs)
    return ps / float(pn) - a_s / float(an)


def bootstrap_impact(recs, n_boot=None):
    if n_boot is None:
        n_boot = D.N_BOOTSTRAP
    rng = np.random.default_rng(D.RANDOM_SEED)
    draws = []
    for b in range(n_boot):
        pick = rng.integers(0, len(recs), size=len(recs))
        value = impact_from([recs[i] for i in pick])
        if value is not None:
            draws.append(value)
    return draws


def build_cards(game_rows):
    mine_all = [g for g in game_rows if g["is_me"] == 1]
    wanted = sorted(set(g["match_id"] for g in game_rows))
    rows = build_team_fight_rows(wanted)
    my_team = {}
    for g in mine_all:
        my_team[g["match_id"]] = g["team_id"]
    X = [[r["x"]] for r in rows]
    y = [r["y"] for r in rows]
    groups = [r["match_id"] for r in rows]
    is_me = [1 if my_team.get(r["match_id"]) == r["team"] else 0 for r in rows]
    p = T.cross_fit_expected(X, y, groups, is_me, fit_intercept=False)
    say("%d team-fight rows" % len(rows))
    resid = {}
    for i in range(len(rows)):
        resid[(rows[i]["match_id"], rows[i]["team"], rows[i]["fight_id"])] = (rows[i]["y"] - p[i], rows[i])

    cards = []
    role_games = {}
    for g in mine_all:
        role_games[g["team_position"]] = role_games.get(g["team_position"], 0) + 1
    by_match_all = {}
    for (match_id, team, fight_id), value in resid.items():
        by_match_all.setdefault(match_id, []).append(value)
    for role in ["ALL"] + D.ROLES:
        if role == "ALL":
            mine = mine_all
        else:
            mine = [g for g in mine_all if g["team_position"] == role]
        if len(mine) == 0:
            continue
        if len(mine) < D.MIN_GAMES:
            cards.append(C.not_enough_card(MODULE, role, "You have %d %s games; %d are needed."
                                           % (len(mine), D.ROLE_LABEL[role], D.MIN_GAMES)))
            continue
        by_match = by_match_all
        recs = []
        for g in mine:
            rec = {"present_n": 0, "present_sum": 0.0, "absent_n": 0, "absent_sum": 0.0}
            for res, row in by_match.get(g["match_id"], []):
                if row["team"] != g["team_id"]:
                    continue
                if g["participant_id"] in row["members"]:
                    rec["present_n"] += 1
                    rec["present_sum"] += res
                else:
                    rec["absent_n"] += 1
                    rec["absent_sum"] += res
            recs.append(rec)
        n_present = sum(r["present_n"] for r in recs)
        n_absent = sum(r["absent_n"] for r in recs)
        impact = impact_from(recs)
        if impact is None or n_present < D.MIN_FIGHTS_PRESENT or n_absent < 10:
            cards.append(C.make_card(
                MODULE, role, "Not enough fights", "not_enough",
                "Needs at least %d fights with you in them and 10 without (you have %d and %d)." % (
                    D.MIN_FIGHTS_PRESENT, n_present, n_absent),
                "Fights", n_present, "", ["Group", "Fights"], [["With you", n_present], ["Without you", n_absent]],
                ["Too few fights to compare."], [], ["Counts only until the sample grows."]))
            continue
        draws = bootstrap_impact(recs)
        se = float(np.std(draws))
        z = impact / se if se > 0 else 0.0
        p_bad = sum(1 for d in draws if d < 0) / float(len(draws))
        label = fight_label(n_present, z)
        confidence = "confirmed"
        if label in ("Fight swinger", "Struggles in fights") and abs(z) < D.Z_BONFERRONI_5:
            confidence = "leaning"
        present_resid = sum(r["present_sum"] for r in recs) / float(n_present)
        absent_resid = sum(r["absent_sum"] for r in recs) / float(n_absent)
        say("%s: present %d absent %d impact %+.3f se %.3f z %.2f -> %s" % (role, n_present, n_absent, impact, se, z, label))
        rows = [["With you", n_present, C.r(present_resid * 100, 1)],
                ["Without you", n_absent, C.r(absent_resid * 100, 1)],
                ["Impact (pp, descriptive, whole game)", n_present + n_absent, C.r(impact * 100, 1)],
                ["z (bootstrap over matches)", None, C.r(z, 2)]]
        why = [
            "Your team won %+.1f points more than expected in fights you were in, and %+.1f in fights without you." % (
                present_resid * 100, absent_resid * 100),
            "That is an impact of %+.1f points (z = %.2f) over %d fights with you and %d without." % (
                impact * 100, z, n_present, n_absent),
        ]
        # whole-game impact is descriptive only: being in a fight late is partly a result of winning, so it never
        # goes into takeaway_inputs.  The takeaway metric is fight_impact_20 (see attach_metric).
        cards.append(C.make_card(
            MODULE, role, label, confidence, headline_for(label), "Impact (descriptive, whole game)", C.r(impact * 100), "pp",
            ["Group", "Fights", "Won above expected (pp)"], rows, why,
            ["\\text{Impact} = \\frac{\\sum_{present}(y_f - p_f)}{n_{present}} - \\frac{\\sum_{absent}(y_f - p_f)}{n_{absent}}"],
            ["Fights are clusters of 3+ kills within 15 s and 2,500 units; 'in the fight' means a kill, death or assist.",
             "Being in more winning fights can also mean you were there because the fight was already going well.",
             "Five roles are tested together, so a full label needs |z| >= %.2f." % D.Z_BONFERRONI_5,
             "Descriptive (whole game): it is not used for Takeaways. Takeaways use fights that start before %d:00."
             % D.FIGHT_WINDOW_MIN],
            takeaway_inputs=None))
    return cards


def headline_for(label):
    return {
        "Fight swinger": "Your team's fights go better when you are in them.",
        "Struggles in fights": "Your team's fights go worse when you are in them.",
        "Neutral in fights": "Your team's fights go about the same with or without you.",
    }.get(label, "")


def run(role=None, db=None, game_rows=None, status=None, **kwargs):
    own = db is None
    if own:
        db = data_loader.open_db()
    if game_rows is None:
        game_rows = data_loader.load_game_rows(db)
    cards = build_cards(game_rows)
    if own:
        db.close()
    if role is not None:
        cards = [c for c in cards if c["role"] == role]
    return cards
