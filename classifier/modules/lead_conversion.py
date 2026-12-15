"""
classifier/modules/lead_conversion.py

Module 3: When you are ahead at 14 do you close games out?  When you are behind, do you come back?

  p_g = sigmoid(b0 + b1 * golddiff_14 / 1000)         fitted per role on other players, 5-fold by match
  Conversion = sum(win - p) / n_ahead      Comeback = sum(win - p) / n_behind
  Ahead: gold diff >= +500.  Behind: <= -500.  Even games are left out.
"""

import math

import numpy as np

from classifier import cards as C
from classifier import data as data_loader
from classifier import definitions as D
from classifier import stats_toolkit as T

VERBOSE = False
MODULE = "lead_conversion"
LEAD_CUT = 500.0


def say(text):
    if VERBOSE:
        print("[lead_conversion] " + text)


def lead_label(conv_z, comeback_z, ahead_share, pooled_share, ahead_share_z, n_ahead, n_behind):
    """
    Pure rule (unit tested).  Returns (label, which_z) where which_z names the statistic the label rests on.
    Checked in this order: Gives leads away, Comeback player, Lane is the bottleneck, Closer, Converts as expected.
    """
    if n_ahead >= D.MIN_EVENTS and conv_z <= -D.Z_SINGLE:
        return "Gives leads away", "conv"
    if n_behind >= D.MIN_EVENTS and comeback_z >= D.Z_SINGLE:
        return "Comeback player", "comeback"
    if ahead_share_z <= -D.Z_SINGLE and ahead_share < pooled_share:
        return "Lane is the bottleneck", "share"
    if n_ahead >= D.MIN_EVENTS and ahead_share >= pooled_share and conv_z >= -1.0:
        return "Closer", "none"
    return "Converts as expected", "none"


def gold_lead(row, role):
    """Gold lead at 14:00: own lane gold diff (bot lane gold diff for ADC / Support)."""
    if role in ("BOTTOM", "UTILITY"):
        return row.get("bot_lead_14")
    return row.get("gold_diff_14")


def residuals_for_role(rows, role):
    """Cross-fitted p for every row of a role. Returns list of (row, p)."""
    role_rows = [r for r in rows if r["team_position"] == role and gold_lead(r, role) is not None]
    X = [[gold_lead(r, role) / 1000.0] for r in role_rows]
    y = [r["win"] for r in role_rows]
    groups = [r["match_id"] for r in role_rows]
    is_me = [r["is_me"] for r in role_rows]
    p = T.cross_fit_expected(X, y, groups, is_me, fit_intercept=True)
    return role_rows, p


def per_game_metrics(game_rows, db=None, **kwargs):
    """
    Per-game metrics of this module: {metric: {(match_id, pid): value}}.
      lead_conversion  win - p_g in games where |gold diff at 14| >= 500 (p_g from the lead alone); other games absent.
    NOTE: the value contains the win label itself, so its effect size is mechanical (contains_outcome in definitions).
    """
    out = {}
    for role in D.ROLES:
        role_rows, p = residuals_for_role(game_rows, role)
        for i in range(len(role_rows)):
            r = role_rows[i]
            lead = gold_lead(r, role)
            if lead is None or abs(lead) < LEAD_CUT:
                continue
            out[(r["match_id"], r["participant_id"])] = r["win"] - p[i]
    say("per-game lead_conversion for %d player-games" % len(out))
    return {"lead_conversion": out}


def boot_mean_resid(values, n_boot=None):
    """Share of bootstrap draws with mean residual < 0 (p_bad when positive is good)."""
    if n_boot is None:
        n_boot = D.N_BOOTSTRAP
    arr = np.asarray(values, dtype=float)
    rng = np.random.default_rng(D.RANDOM_SEED)
    below = 0
    for b in range(n_boot):
        pick = rng.integers(0, len(arr), size=len(arr))
        if arr[pick].mean() < 0:
            below += 1
    return below / float(n_boot)


def build_cards(game_rows):
    cards = []
    role_games = {}
    for g in game_rows:
        if g["is_me"] == 1:
            role_games[g["team_position"]] = role_games.get(g["team_position"], 0) + 1
    all_rows = []
    for role in D.ROLES:
        role_rows, p = residuals_for_role(game_rows, role)
        for i in range(len(role_rows)):
            all_rows.append((role, role_rows[i], p[i]))

    cards = cards + all_roles_card(all_rows, role_games)
    for role in D.ROLES:
        n_games = role_games.get(role, 0)
        if n_games == 0:
            continue
        if n_games < D.MIN_GAMES:
            cards.append(C.not_enough_card(MODULE, role, "You have %d %s games; %d are needed."
                                           % (n_games, D.ROLE_LABEL[role], D.MIN_GAMES)))
            continue
        mine = [(r, p) for (ro, r, p) in all_rows if ro == role and r["is_me"] == 1]
        pooled = [(r, p) for (ro, r, p) in all_rows if ro == role and r["is_me"] == 0]
        groups = {"Ahead": [], "Behind": []}
        pooled_ahead = 0
        pooled_total = 0
        for r, p in pooled:
            pooled_total += 1
            if gold_lead(r, role) >= LEAD_CUT:
                pooled_ahead += 1
        for r, p in mine:
            if gold_lead(r, role) >= LEAD_CUT:
                groups["Ahead"].append((r["win"], p))
            elif gold_lead(r, role) <= -LEAD_CUT:
                groups["Behind"].append((r["win"], p))
        pooled_share = pooled_ahead / float(pooled_total)
        my_ahead_share = len(groups["Ahead"]) / float(len(mine))
        share_se = math.sqrt(pooled_share * (1 - pooled_share) / len(mine))
        share_z = (my_ahead_share - pooled_share) / share_se if share_se > 0 else 0.0

        results = {}
        for name in ["Ahead", "Behind"]:
            ys = [w for (w, p) in groups[name]]
            ps = [p for (w, p) in groups[name]]
            results[name] = T.above_expected(ys, ps)
        conv = results["Ahead"]
        back = results["Behind"]
        conv_z = conv["z"] if conv["n"] > 0 else 0.0
        back_z = back["z"] if back["n"] > 0 else 0.0
        label, which = lead_label(conv_z, back_z, my_ahead_share, pooled_share, share_z, conv["n"], back["n"])
        z_used = {"conv": conv_z, "comeback": back_z, "share": share_z}.get(which)
        confidence = "confirmed"
        if z_used is not None and abs(z_used) < D.Z_BONFERRONI_5:
            confidence = "leaning"          # five roles tested together
        if conv["n"] < D.MIN_EVENTS and back["n"] < D.MIN_EVENTS:
            confidence = "not_enough"
        say("%s: ahead n=%d conv %+.3f z %.2f | behind n=%d z %.2f | ahead share %.2f vs %.2f -> %s"
            % (role, conv["n"], conv["score"] or 0, conv_z, back["n"], back_z, my_ahead_share, pooled_share, label))

        rows = []
        for name in ["Ahead", "Behind"]:
            res = results[name]
            if res["n"] == 0:
                rows.append([name + " at 14", 0, None, None, None, None])
                continue
            rows.append([name + " at 14", res["n"], C.r(res["raw"] * 100), C.r(res["expected"] * 100),
                         C.r(res["score"] * 100), C.r(res["z"], 2)])
        rows.append(["Lead creation (share ahead)", len(mine), C.r(my_ahead_share * 100), C.r(pooled_share * 100),
                     C.r((my_ahead_share - pooled_share) * 100), C.r(share_z, 2)])
        columns = ["Group", "Games", "Win % (or share %)", "Expected / pooled %", "Above expected (pp)", "z"]

        why = []
        if conv["n"] > 0:
            why.append("When ahead by 500+ gold at 14 you won %.0f%% of %d games; the model expected %.0f%%."
                       % (conv["raw"] * 100, conv["n"], conv["expected"] * 100))
        if back["n"] > 0:
            why.append("When behind by 500+ you won %.0f%% of %d games; expected %.0f%%."
                       % (back["raw"] * 100, back["n"], back["expected"] * 100))
        why.append("You are ahead at 14 in %.0f%% of games; other %s players %.0f%%."
                   % (my_ahead_share * 100, D.ROLE_LABEL[role], pooled_share * 100))

        inputs = []
        if conv["n"] >= D.MIN_EVENTS:
            p_bad = boot_mean_resid([w - p for (w, p) in groups["Ahead"]])
            inputs.append(C.direct_inputs("lead_conversion", role, conv["score"] * 100, p_bad, role_games[role], conv["n"],
                                          confidence, conv["raw"] * 100, conv["expected"] * 100))
        cards.append(C.make_card(
            MODULE, role, label, confidence, headline_for(label),
            "Conversion", C.r(conv["score"] * 100 if conv["n"] > 0 else 0.0), "pp",
            columns, rows, why,
            ["p_g = \\sigma(b_0 + b_1 \\cdot \\text{golddiff}_{14,g} / 1000)",
             "\\text{Conversion} = \\frac{\\sum_{g \\in ahead}(\\text{win}_g - p_g)}{n_{ahead}}, \\quad \\text{Comeback} = \\frac{\\sum_{g \\in behind}(\\text{win}_g - p_g)}{n_{behind}}"],
            ["Solo queue leads depend on four teammates, so this is not purely your doing.",
             "Even games (within 500 gold) are left out.",
             "Five roles are tested together, so a full label needs |z| >= %.2f." % D.Z_BONFERRONI_5,
             "Lead = your lane gold difference at 14:00 (bot lane gold difference for ADC and Support)."],
            takeaway_inputs=None))          # takeaways use the per-game metric lead_conversion
    return cards


def all_roles_card(all_rows, role_games):
    """General card: every role's games, each judged by its own role's model and pooled lead share."""
    pooled_share = {}
    for role in D.ROLES:
        pool = [r for (ro, r, p) in all_rows if ro == role and r["is_me"] == 0]
        ahead = [r for r in pool if gold_lead(r, role) >= LEAD_CUT]
        pooled_share[role] = len(ahead) / float(len(pool)) if pool else 0.0
    ahead_g = []
    behind_g = []
    n_games = 0
    exp_ahead = 0.0
    var_ahead = 0.0
    n_ahead_actual = 0
    for (role, r, p) in all_rows:
        if r["is_me"] != 1:
            continue
        n_games += 1
        s = pooled_share[role]
        exp_ahead += s
        var_ahead += s * (1 - s)
        lead = gold_lead(r, role)
        if lead >= LEAD_CUT:
            ahead_g.append((r["win"], p))
            n_ahead_actual += 1
        elif lead <= -LEAD_CUT:
            behind_g.append((r["win"], p))
    if n_games < D.MIN_GAMES:
        return [C.not_enough_card(MODULE, "ALL", "Only %d games; %d are needed." % (n_games, D.MIN_GAMES))]
    conv = T.above_expected([w for w, p in ahead_g], [p for w, p in ahead_g])
    back = T.above_expected([w for w, p in behind_g], [p for w, p in behind_g])
    my_share = n_ahead_actual / float(n_games)
    exp_share = exp_ahead / n_games
    share_z = (n_ahead_actual - exp_ahead) / math.sqrt(var_ahead) if var_ahead > 0 else 0.0
    conv_z = conv["z"] if conv["n"] else 0.0
    back_z = back["z"] if back["n"] else 0.0
    label, which = lead_label(conv_z, back_z, my_share, exp_share, share_z, conv["n"], back["n"])
    z_used = {"conv": conv_z, "comeback": back_z, "share": share_z}.get(which)
    confidence = "confirmed"
    if z_used is not None and abs(z_used) < D.Z_SINGLE:
        confidence = "leaning"
    rows = []
    for name, res in [("Ahead at 14", conv), ("Behind at 14", back)]:
        if res["n"] == 0:
            rows.append([name, 0, None, None, None, None])
        else:
            rows.append([name, res["n"], C.r(res["raw"] * 100), C.r(res["expected"] * 100), C.r(res["score"] * 100), C.r(res["z"], 2)])
    rows.append(["Lead creation (share ahead)", n_games, C.r(my_share * 100), C.r(exp_share * 100),
                 C.r((my_share - exp_share) * 100), C.r(share_z, 2)])
    why = ["Across all roles you were ahead by 500+ gold at 14 in %.0f%% of games (role-adjusted expectation %.0f%%)."
           % (my_share * 100, exp_share * 100)]
    if conv["n"]:
        why.append("When ahead you won %.0f%% of %d games; the model expected %.0f%%." % (conv["raw"] * 100, conv["n"], conv["expected"] * 100))
    if back["n"]:
        why.append("When behind you won %.0f%% of %d games; expected %.0f%%." % (back["raw"] * 100, back["n"], back["expected"] * 100))
    return [C.make_card(
        MODULE, "ALL", label, confidence, headline_for(label), "Conversion",
        C.r(conv["score"] * 100 if conv["n"] else 0.0), "pp",
        ["Group", "Games", "Win % (or share %)", "Expected / pooled %", "Above expected (pp)", "z"], rows, why,
        ["\\text{Conversion} = \\frac{\\sum_{g \\in ahead}(\\text{win}_g - p_g)}{n_{ahead}}"],
        ["Each game is judged by its own role's model, then all roles are added up.",
         "Solo queue leads depend on four teammates."])]


def headline_for(label):
    return {
        "Closer": "When you get ahead early, you finish the game as often as expected or better.",
        "Gives leads away": "Games where you are ahead at 14 are won less often than the lead predicts.",
        "Comeback player": "You win games from behind more often than the gold gap predicts.",
        "Lane is the bottleneck": "You get ahead at 14 less often than other players in your role.",
        "Converts as expected": "Your wins match what your 14-minute lead predicts.",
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
