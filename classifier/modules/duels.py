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


def general_duel_inputs(duel_rows, p, all_row, all_data, scope_rows, status, role_games):
    """
    Takeaway inputs for the scope = "All" duel card (general duel selection and execution).
    Same z as the role cards, but over every role's duels.  |d| is the duel-count-weighted mean of the roles' d.
    """
    sd_p, pool_mean_p = pooled_p_sd(duel_rows, p, "All")
    ys, ps = all_data
    sel_draws, exe_draws = bootstrap_parts(ys, ps)
    bad_sel = sum(1 for v in sel_draws if v <= pool_mean_p) / float(len(sel_draws))
    bad_exe = sum(1 for v in exe_draws if v <= 0.0) / float(len(exe_draws))
    sel_z = 0.0
    if sd_p > 0:
        sel_z = (all_row["expected"] - pool_mean_p) / sd_p
    mean_var = sum(q * (1.0 - q) for q in ps) / len(ps)
    exe_z = 0.0
    if mean_var > 0:
        exe_z = (all_row["raw"] - all_row["expected"]) / math.sqrt(mean_var)
    d_num = 0.0
    d_den = 0.0
    valid_n = 0
    for role in D.ROLES:
        row = scope_rows.get(role)
        st = status.get((role, "duel_score_shrunk_14"))
        if row is None or row["n"] == 0 or st is None or st["d"] is None:
            continue
        d_num += row["n"] * abs(st["d"])
        d_den += row["n"]
        if st["validated"]:
            valid_n += row["n"]
    d_all = 0.0
    if d_den > 0:
        d_all = d_num / d_den
    validated = d_den > 0 and valid_n * 2 >= d_den
    games = sum(role_games.values())
    confidence = confidence_for(all_row, D.Z_SINGLE)
    say("All: sel z %.2f exec z %.2f p_bad %.2f/%.2f d=%.2f validated=%s" % (sel_z, exe_z, bad_sel, bad_exe, d_all, validated))
    base = {"role": "ALL", "importance_d": d_all, "validated": bool(validated), "controllable": True,
            "role_games": games, "kappa": D.KAPPA_HABIT, "is_style_trait": False, "pool_value": 0.0,
            "percentile": None, "n": all_row["n"], "confidence": confidence, "raw_wr": all_row["raw"]}
    selection = dict(base)
    selection.update({"feature": "duel_selection", "z_oriented": sel_z, "p_bad": bad_sel, "my_value": all_row["selection_pp"]})
    execution = dict(base)
    execution.update({"feature": "duel_execution", "z_oriented": exe_z, "p_bad": bad_exe, "my_value": all_row["execution_pp"]})
    return selection, [execution]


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
    all_inputs = None
    all_extra = None
    if all_row["n"] > 0:
        all_inputs, all_extra = general_duel_inputs(duel_rows, p, all_row, scope_data["All"], scope_rows, status,
                                                    role_games)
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
            takeaway_inputs=all_inputs, extra_inputs=all_extra))
    for role in D.ROLES:
        row = scope_rows[role]
        if row["n"] == 0:
            continue
        confidence = confidence_for(row)
        label = row["label"]
        if confidence == "not_enough":
            label = "Not enough duels"
        sd_p, pool_mean_p = pooled_p_sd(duel_rows, p, role)
        ys, ps = scope_data[role]
        sel_draws, exe_draws = bootstrap_parts(ys, ps)
        # p_bad: share of draws on the bad side
        pool_mean = pool_mean_p
        bad_sel = sum(1 for v in sel_draws if v <= pool_mean) / float(len(sel_draws))
        bad_exe = sum(1 for v in exe_draws if v <= 0.0) / float(len(exe_draws))
        sel_z = 0.0
        if sd_p > 0:
            sel_z = (row["expected"] - pool_mean_p) / sd_p
        mean_var = sum(q * (1.0 - q) for q in ps) / len(ps)
        exe_z = 0.0
        if mean_var > 0:
            exe_z = (row["raw"] - row["expected"]) / math.sqrt(mean_var)
        stat_key = (role, "duel_score_shrunk_14")
        st = status.get(stat_key, {"d": 0.0, "validated": False})
        say("%s: sel z (per duel) %.2f exec z (per duel) %.2f p_bad %.2f/%.2f d=%.2f validated=%s"
            % (role, sel_z, exe_z, bad_sel, bad_exe, st["d"], st["validated"]))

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
        controllable = True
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
            "takeaway_inputs": {
                "feature": "duel_selection", "role": role, "z_oriented": sel_z,
                "importance_d": abs(st["d"]), "p_bad": bad_sel, "validated": bool(st["validated"]),
                "controllable": controllable, "role_games": role_games.get(role, 0),
                "kappa": D.KAPPA_HABIT, "is_style_trait": False,
                "my_value": row["selection_pp"], "pool_value": 0.0, "percentile": None,
                "n": row["n"], "confidence": confidence, "raw_wr": row["raw"],
            },
            "takeaway_inputs_extra": [{
                "feature": "duel_execution", "role": role, "z_oriented": exe_z,
                "importance_d": abs(st["d"]), "p_bad": bad_exe, "validated": bool(st["validated"]),
                "controllable": controllable, "role_games": role_games.get(role, 0),
                "kappa": D.KAPPA_HABIT, "is_style_trait": False,
                "my_value": row["execution_pp"], "pool_value": 0.0, "percentile": None,
                "n": row["n"], "confidence": confidence, "raw_wr": row["raw"],
            }],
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
