"""
classifier/modules/duels.py

Module 1: Do you win duels by picking good moments (selection) or by outplaying people (execution)?

  p_i = sigmoid(b1 * level_diff_i + b2 * gold_diff_i / 1000)       (no intercept: duels are symmetric)
  Selection = p_bar - 0.5          Execution = WR_raw - p_bar
  z = (W - sum p_i) / sqrt(sum p_i (1 - p_i))
"""

import math

from classifier import cards as C
from classifier import data as data_loader
from classifier import definitions as D
from classifier import stats_toolkit as T
from classifier import validation as V

VERBOSE = False
MODULE = "duels"
SCOPES = ["All"] + D.ROLES


def say(text):
    if VERBOSE:
        print("[duels] " + text)


# ---------------------------------------------------------------------------
# label rules (pure function, unit tested against the worked example)
# ---------------------------------------------------------------------------
def duel_label(n, selection_pp, execution_z, gate=None):
    """
    First match wins.  Returns (label, depends_on_execution_z).
    The gate for the label itself is 1.96; confidence is downgraded to 'leaning'
    elsewhere when |z| is below the stricter 5-role gate (2.58).
    """
    if gate is None:
        gate = D.Z_SINGLE
    cut = D.SELECTION_PP_CUTOFF
    if n < D.MIN_EVENTS:
        return "Not enough duels", False
    if execution_z >= gate and selection_pp >= cut:
        return "Complete duelist", True
    if execution_z >= gate:
        return "Mechanical edge", True
    if selection_pp >= cut and abs(execution_z) < gate:
        return "Selective duelist", False
    if selection_pp <= -cut and execution_z <= -gate:
        return "Forces bad duels", True
    if selection_pp <= -cut:
        return "Fights from behind", False
    return "Even duelist", False


def mean_p_z(n, raw, expected):
    """z when only the mean p is known (used for the worked-example fixture)."""
    var = n * expected * (1.0 - expected)
    if var <= 0:
        return 0.0
    return (n * raw - n * expected) / math.sqrt(var)


def summarize_scope(scope, ys, ps):
    """Numbers for one table row. Returns dict."""
    result = T.above_expected(ys, ps)
    n = result["n"]
    if n == 0:
        return {"scope": scope, "n": 0}
    parts = T.decompose(result["raw"], result["expected"], 0.5)
    selection_pp = parts["selection"] * 100.0
    execution_pp = parts["execution"] * 100.0
    label, uses_z = duel_label(n, selection_pp, result["z"])
    return {"scope": scope, "n": n, "wins": result["wins"], "raw": result["raw"],
            "expected": result["expected"], "selection_pp": selection_pp,
            "execution_pp": execution_pp, "z": result["z"], "label": label, "uses_z": uses_z}


def confidence_for(row, gate_all_roles=None):
    """confirmed / leaning / not_enough for a summarized scope."""
    if gate_all_roles is None:
        gate_all_roles = D.Z_BONFERRONI_5
    if row["n"] < D.MIN_EVENTS:
        return "not_enough"
    if row["uses_z"] and abs(row["z"]) < gate_all_roles:
        return "leaning"
    return "confirmed"


# ---------------------------------------------------------------------------
# build
# ---------------------------------------------------------------------------
def expected_for_all_duels(duel_rows):
    X = []
    y = []
    groups = []
    is_me = []
    for r in duel_rows:
        X.append([r["level_diff"], r["gold_per_1000"]])
        y.append(r["y"])
        groups.append(r["match_id"])
        is_me.append(r["is_me"])
    p = T.cross_fit_expected(X, y, groups, is_me, fit_intercept=False)
    return p


def pooled_p_sd(duel_rows, p, role):
    values = []
    for i in range(len(duel_rows)):
        if duel_rows[i]["is_me"] == 0 and (role == "All" or duel_rows[i]["role"] == role):
            values.append(p[i])
    if len(values) < 2:
        return 0.2, 0.5
    mean = sum(values) / len(values)
    var = 0.0
    for v in values:
        var += (v - mean) ** 2
    return math.sqrt(var / len(values)), mean


def bootstrap_parts(my_y, my_p, n_boot=None):
    """
    Bootstrap my duels: returns share of draws with selection <= pooled mean (p_bad_sel)
    and share with execution <= 0 (p_bad_exec).
    """
    import numpy as np
    if n_boot is None:
        n_boot = D.N_BOOTSTRAP
    y = np.asarray(my_y, dtype=float)
    p = np.asarray(my_p, dtype=float)
    rng = np.random.default_rng(D.RANDOM_SEED)
    sel_draws = []
    exe_draws = []
    for b in range(n_boot):
        pick = rng.integers(0, len(y), size=len(y))
        sel_draws.append(float(p[pick].mean()))
        exe_draws.append(float(y[pick].mean() - p[pick].mean()))
    return sel_draws, exe_draws


def per_game_from_rows(duel_rows, p, window_min=None):
    """
    One value per player-game, rolled up from that game's strict duels (mine and the pool's), only duels that happen
    before `window_min` minutes (14 for Takeaways):
      duel_selection_14 = mean(p_i) - 0.5          (positive = picks duels when ahead in level and gold)
      duel_execution_14 = (wins - sum p_i) / n     (positive = wins more than level and gold predict)
    Support columns (not candidates): duel_n_14 (count), duel_p_14 (sum p_i), duel_resid_14 (sum of y_i - p_i).  The
    text shows the pooled numbers built from them; the per-game values only feed z, d and the bootstrap.
    Games with no duel in the window are absent.  Keys are (match_id, pid).
    """
    by_game = {}
    for i in range(len(duel_rows)):
        r = duel_rows[i]
        if window_min is not None and (r.get("ts") is None or r["ts"] >= window_min * 60000):
            continue
        key = (r["match_id"], r["pid"])
        if key not in by_game:
            by_game[key] = {"n": 0, "wins": 0.0, "sum_p": 0.0}
        rec = by_game[key]
        rec["n"] += 1
        rec["wins"] += r["y"]
        rec["sum_p"] += p[i]
    selection = {}
    execution = {}
    count = {}
    sum_p = {}
    resid = {}
    for key in by_game:
        rec = by_game[key]
        selection[key] = rec["sum_p"] / rec["n"] - 0.5
        execution[key] = (rec["wins"] - rec["sum_p"]) / rec["n"]
        count[key] = rec["n"]
        sum_p[key] = rec["sum_p"]
        resid[key] = rec["wins"] - rec["sum_p"]
    return {"duel_selection_14": selection, "duel_execution_14": execution, "duel_n_14": count,
            "duel_p_14": sum_p, "duel_resid_14": resid}


def per_game_metrics(game_rows, db, **kwargs):
    """Per-game metrics of this module: {metric: {(match_id, pid): value}}."""
    duel_rows = data_loader.load_duel_rows(db, game_rows)
    p = expected_for_all_duels(duel_rows)
    say("per-game duel metrics (duels before 14:00) from %d duel perspective rows" % len(duel_rows))
    return per_game_from_rows(duel_rows, p, 14)


def build_cards(duel_rows, status, game_rows):
    p = expected_for_all_duels(duel_rows)
    # table rows for every scope (all roles shown on every card: 5 tests, so Bonferroni gate)
    scope_rows = {}
    scope_data = {}
    for scope in SCOPES:
        ys = []
        ps = []
        for i in range(len(duel_rows)):
            r = duel_rows[i]
            if r["is_me"] != 1:
                continue
            if scope != "All" and r["role"] != scope:
                continue
            ys.append(r["y"])
            ps.append(p[i])
        scope_data[scope] = (ys, ps)
        scope_rows[scope] = summarize_scope(scope, ys, ps)
        say("%s: n=%d" % (scope, scope_rows[scope]["n"]))

    # role games for role weight
    role_games = {}
    for g in game_rows:
        if g["is_me"] == 1:
            role_games[g["team_position"]] = role_games.get(g["team_position"], 0) + 1

    table_rows = []
    for scope in SCOPES:
        row = scope_rows[scope]
        name = "All" if scope == "All" else D.ROLE_LABEL[scope]
        if row["n"] == 0:
            table_rows.append([name, 0, None, None, None, None, None, "No duels"])
            continue
        label = row["label"]
        if confidence_for(row) == "leaning":
            label = label + " (Leaning)"
        table_rows.append([name, row["n"], round(row["raw"], 3), round(row["expected"], 3),
                           round(row["selection_pp"], 1), round(row["execution_pp"], 1),
                           round(row["z"], 2), label])
    columns = ["Scope", "Duels", "Raw WR", "Expected", "Selection (pp)", "Execution (pp)", "z", "Label"]

    cards = []
    all_row = scope_rows["All"]
    if all_row["n"] > 0:
        # general card: one test, so the single-test gate applies
        conf_all = confidence_for(all_row, D.Z_SINGLE)
        label_all = all_row["label"] if conf_all != "not_enough" else "Not enough duels"
        cards.append(C.make_card(
            MODULE, "ALL", label_all, conf_all, headline_for(label_all),
            "Selection", round(all_row["selection_pp"], 1), "pp", columns, table_rows,
            ["You won %.1f%% of %d duels across all roles." % (all_row["raw"] * 100, all_row["n"]),
             "Based on level and gold, the model expected %.1f%%." % (all_row["expected"] * 100),
             "%.1f points come from picking duels when ahead; %.1f come from outplaying."
             % (all_row["selection_pp"], all_row["execution_pp"])],
            ["\\text{Selection} = \\bar{p} - 0.5, \\quad \\text{Execution} = WR_{raw} - \\bar{p}"],
            ["All roles together; pick a role to see its own duel profile.",
             "A duel is a strict 1v1 kill: no assists on either side and no tower damage."],
            takeaway_inputs=None))
    for role in D.ROLES:
        row = scope_rows[role]
        if row["n"] == 0:
            continue
        confidence = confidence_for(row)
        label = row["label"]
        if confidence == "not_enough":
            label = "Not enough duels"
        headline = headline_for(label)
        why = [
            "You won %.1f%% of %d duels." % (row["raw"] * 100, row["n"]),
            "Based on level and gold, the model expected %.1f%%." % (row["expected"] * 100),
            "%.1f points come from picking duels when ahead; %.1f come from outplaying."
            % (row["selection_pp"], row["execution_pp"]),
        ]
        caveats = [
            "A duel is a strict 1v1 kill: no assists on either side and no tower damage.",
            "5 roles are shown together, so a full label on execution needs |z| >= %.2f." % D.Z_BONFERRONI_5,
            "The expected model uses level difference and gold difference only; champion matchups are not included.",
            "Selection z is per duel (how far your average expected win chance is above other %s players), "
            "so it does not grow just because you have more duels." % D.ROLE_LABEL[role],
        ]
        if row["n"] < D.MIN_EVENTS:
            caveats.insert(0, "Only %d duels: at least %d are needed for a label." % (row["n"], D.MIN_EVENTS))
        card = {
            "module": MODULE, "role": role, "label": label, "confidence": confidence,
            "headline": headline,
            "key_stat": {"name": "Selection", "value": round(row["selection_pp"], 1), "unit": "pp"},
            "table": {"columns": columns, "rows": table_rows},
            "why": why,
            "math": [
                "p_i = \\sigma(b_1 \\cdot \\Delta level_i + b_2 \\cdot \\Delta gold_i / 1000) \\quad (b_1, b_2 \\text{ fitted on other players' duels, 5-fold by match})",
                "\\text{Selection} = \\bar{p} - 0.5, \\quad \\text{Execution} = WR_{raw} - \\bar{p}",
                "z = \\frac{W - \\sum p_i}{\\sqrt{\\sum p_i (1 - p_i)}}",
            ],
            "caveats": caveats,
            "takeaway_inputs": None,      # takeaways use the per-game metrics (duel_selection, duel_execution)
        }
        cards.append(card)
    return cards


def headline_for(label):
    if label == "Selective duelist":
        return "Most of your duel wins come from fighting when you're ahead."
    if label == "Complete duelist":
        return "You pick good moments and you also win more than the numbers predict."
    if label == "Mechanical edge":
        return "You win more duels than your level and gold predict."
    if label == "Forces bad duels":
        return "You take duels from behind and still lose more than expected."
    if label == "Fights from behind":
        return "You often start duels when you are behind in level or gold."
    if label == "Even duelist":
        return "Your duel results match what level and gold predict."
    return "Too few duels to say anything yet."


def run(role=None, db=None, game_rows=None, status=None, **kwargs):
    own = db is None
    if own:
        db = data_loader.open_db()
    if game_rows is None:
        game_rows = data_loader.load_game_rows(db)
    if status is None:
        status = V.load_feature_status()
    duel_rows = data_loader.load_duel_rows(db, game_rows)
    say("%d duel perspective rows" % len(duel_rows))
    cards = build_cards(duel_rows, status, game_rows)
    if own:
        db.close()
    if role is not None:
        cards = [c for c in cards if c["role"] == role]
    return cards
