"""
classifier/modules/champ_pool.py

Module 6: Which champions actually win for you, and is your pool too wide?

  WR_c (shrunk) = (w_c + k * WR_you_role) / (n_c + k),  k = 10      (prior = your win rate in the role)
  top-3 share   = games on your 3 most-played champs / all games in the role
  bench flag    = a champ with n >= 8 whose Wilson 95% upper bound is below your role win rate
"""

import sqlite3

from classifier import cards as C
from classifier import data as data_loader
from classifier import definitions as D
from classifier import stats_toolkit as T

VERBOSE = False
MODULE = "champ_pool"


def say(text):
    if VERBOSE:
        print("[champ_pool] " + text)


def pool_label(top3_share, top3_shrunk_wr, role_wr, many_small, bench_names):
    """Pure rule (unit tested). many_small = True when 5+ champs have 3 or fewer games."""
    if top3_share >= 0.60 and top3_shrunk_wr >= role_wr:
        return "Specialist"
    if top3_share < 0.40 and many_small:
        return "Spread thin"
    if len(bench_names) > 0:
        return "Has a champ to bench"
    return "Balanced pool"


def comfort_caveat(db):
    row = db.execute("SELECT d, d_lo, d_hi FROM effect_sizes WHERE feature = 'champ_comfort' AND window = '14' "
                     "AND role = 'TOP'").fetchone()
    if row is None:
        return None
    return ("The existing champ_comfort feature has d = %.2f with a CI of %.2f to %.2f%s, so comfort alone is not a proven driver "
            "at this sample size." % (row[0], row[1], row[2], " crossing 0" if row[1] <= 0 <= row[2] else ""))


def per_game_metrics(game_rows, db=None, **kwargs):
    """
    Per-game metrics of this module: {metric: {(match_id, pid): value}}.  Only MY games exist (no pooled rows).
      champ_top3  1 if the game was on one of my 3 most-played champions in that role, else 0   (direction +1)
    """
    out = {}
    for role in D.ROLES:
        mine = [g for g in game_rows if g["is_me"] == 1 and g["team_position"] == role]
        counts = {}
        for g in mine:
            counts[g["champion_name"]] = counts.get(g["champion_name"], 0) + 1
        ordered = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
        top = set()
        for name, n in ordered[:3]:
            top.add(name)
        for g in mine:
            if g["champion_name"] in top:
                out[(g["match_id"], g["participant_id"])] = 1.0
            else:
                out[(g["match_id"], g["participant_id"])] = 0.0
    say("per-game champ_top3 for %d games" % len(out))
    return {"champ_top3": out}


def build_cards(game_rows, comfort_note):
    cards = []
    for role in ["ALL"] + D.ROLES:
        if role == "ALL":
            mine = [g for g in game_rows if g["is_me"] == 1]
        else:
            mine = [g for g in game_rows if g["is_me"] == 1 and g["team_position"] == role]
        if len(mine) == 0:
            continue
        if len(mine) < D.MIN_GAMES:
            cards.append(C.not_enough_card(MODULE, role, "You have %d %s games; %d are needed."
                                           % (len(mine), D.ROLE_LABEL.get(role, "All-role"), D.MIN_GAMES)))
            continue
        total_wins = sum(g["win"] for g in mine)
        role_wr = total_wins / float(len(mine))
        champs = {}
        for g in mine:
            rec = champs.setdefault(g["champion_name"], [0, 0])
            rec[0] += g["win"]
            rec[1] += 1
        ordered = sorted(champs.items(), key=lambda kv: kv[1][1], reverse=True)
        top3 = ordered[:3]
        top3_games = sum(rec[1] for name, rec in top3)
        top3_wins = sum(rec[0] for name, rec in top3)
        top3_share = top3_games / float(len(mine))
        top3_shrunk = T.shrink(top3_wins, top3_games, role_wr)
        small = [name for name, rec in ordered if rec[1] <= 3]
        bench = []
        rows = []
        for name, rec in ordered:
            wins, n = rec
            lo, hi = T.wilson(wins, n)
            shrunk = T.shrink(wins, n, role_wr)
            flag = ""
            if n >= D.BENCH_MIN_GAMES and hi < role_wr:
                bench.append(name)
                flag = "Bench"
            visible = T.rate_visible(n)
            rows.append([name, n, wins, C.r(wins / n * 100) if visible else None, C.r(shrunk * 100),
                         C.r(lo * 100) if visible else None, C.r(hi * 100) if visible else None, flag])
        label = pool_label(top3_share, top3_shrunk, role_wr, len(small) >= 5, bench)
        say("%s: %d champs, top-3 share %.2f, top-3 shrunk %.2f vs role %.2f, bench %s -> %s"
            % (role, len(ordered), top3_share, top3_shrunk, role_wr, bench, label))
        if label == "Has a champ to bench":
            card_label = "Bench " + ", ".join(bench)
        else:
            card_label = label
        why = [
            "Your %s win rate is %.0f%% over %d games." % (D.ROLE_LABEL.get(role, "overall"), role_wr * 100, len(mine)),
            "Your 3 most-played champions are %.0f%% of your games there (shrunk win rate %.0f%%)."
            % (top3_share * 100, top3_shrunk * 100),
        ]
        if len(bench) > 0:
            why.append("%s: at least %d games and even the best-case win rate is below your role average." % (
                ", ".join(bench), D.BENCH_MIN_GAMES))
        if len(small) >= 5:
            why.append("%d champions have 3 games or fewer." % len(small))
        caveats = ["Rates under %d games are hidden; the shrunk column pulls small samples toward your role win rate."
                   % D.MIN_EVENTS]
        if comfort_note:
            caveats.append(comfort_note)
        cards.append(C.make_card(
            MODULE, role, card_label, "confirmed", headline_for(label), "Top-3 share", C.r(top3_share * 100), "%",
            ["Champion", "Games", "Wins", "Win %", "Shrunk win %", "Wilson low", "Wilson high", "Flag"], rows, why,
            ["WR_c = \\frac{w_c + k \\cdot WR_{you,role}}{n_c + k}, \\quad k = 10"], caveats))
    return cards


def headline_for(label):
    return {
        "Specialist": "A few champions make up most of your games and they win at or above your average.",
        "Spread thin": "You play many champions a few times each.",
        "Has a champ to bench": "One of your champions is winning clearly less than your role average.",
        "Balanced pool": "Your champion pool is balanced; nothing stands out.",
    }.get(label, "")


def run(role=None, db=None, game_rows=None, status=None, **kwargs):
    own = db is None
    if own:
        db = data_loader.open_db()
    if game_rows is None:
        game_rows = data_loader.load_game_rows(db)
    cards = build_cards(game_rows, comfort_caveat(db))
    if own:
        db.close()
    if role is not None:
        cards = [c for c in cards if c["role"] == role]
    return cards
