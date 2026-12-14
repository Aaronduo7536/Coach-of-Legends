"""
analyze_features.py

Runs the validation plan from docs/new_variables_ideas on data/features.db
(built by build_features.py) and writes the results back into features.db
as result tables that the dashboard reads (/features page).

Per role, on the pooled table of all 10 players (rows are split by matchId, never by row):
  1 baseline (lead only + side + queue)      6 permutation null (match-level label flips)
  2 effect sizes with match-bootstrap CIs    7 calibration (5 bins)
  3 Spearman matrix + VIF                    8 time check (oldest 70% -> newest 30%)
  4 L1 logistic, nested grouped CV x10       9 your layer (percentiles, coaching priority)
  5 bootstrap stability (500 fits)
Plus: a second model (lead_primary ~ early habits), a throws table, the duel profile and archetypes.

Run:  python analyze_features.py
"""

import json
import math
import os
import sqlite3
import sys
import warnings

import numpy as np
from scipy.stats import rankdata, spearmanr
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score

warnings.filterwarnings("ignore")
os.chdir(os.path.dirname(os.path.abspath(__file__)))
DB = os.environ.get("FEATURES_DB", "data/features.db")

ROLES = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]
ROLE_LABEL = {"TOP": "Top", "JUNGLE": "Jungle", "MIDDLE": "Mid", "BOTTOM": "ADC", "UTILITY": "Support"}

# model features per role (tiers A and B only). lead_primary = lane_lead_14 / gold_diff_14 / bot_lead_14.
ROLE_FEATURES = {
    "TOP": ["lead_primary", "early_deaths_14", "cs_10", "gank_deaths_14", "duel_score_shrunk", "plates_14",
            "tp_impact_14", "objective_costing_deaths"],
    "JUNGLE": ["lead_primary", "jg_cs_10", "early_takedowns_14", "counter_jungle", "obj_share",
               "early_deaths_14", "vision_per_min"],
    "MIDDLE": ["lead_primary", "cs_10", "early_deaths_14", "roam_takedowns_14", "plates_14", "obj_presence",
               "control_wards"],
    "BOTTOM": ["lead_primary", "cs_10", "early_deaths_14", "late_deaths", "deaths_enemy_side", "obj_presence"],
    "UTILITY": ["lead_primary", "vision_per_min", "control_wards", "ward_takedowns", "early_takedowns_14",
                "obj_presence", "objective_costing_deaths"],
}
# Leak-safe set: every feature measured by minute 14 (the doc's "time-window beats end-of-game" rule).
# The first run of the doc's list showed AUC ~0.83 for Top/Support: whole-game features such as
# objective_costing_deaths, obj_presence and late_deaths are results of winning, not causes.
WINDOW_FEATURES = {
    "TOP": ["lead_primary", "early_deaths_14", "cs_10", "gank_deaths_14", "duel_score_shrunk_14", "plates_14",
            "tp_impact_14", "objective_costing_deaths_14"],
    "JUNGLE": ["lead_primary", "jg_cs_10", "early_takedowns_14", "early_deaths_14", "wards_placed_14"],
    "MIDDLE": ["lead_primary", "cs_10", "early_deaths_14", "roam_takedowns_14", "plates_14", "wards_placed_14"],
    "BOTTOM": ["lead_primary", "cs_10", "early_deaths_14", "deaths_enemy_side_14", "wards_placed_14"],
    "UTILITY": ["lead_primary", "wards_placed_14", "ward_kills_14", "early_takedowns_14",
                "objective_costing_deaths_14", "early_deaths_14"],
}
WHOLE_GAME = set(["objective_costing_deaths", "late_deaths", "deaths_enemy_side", "obj_presence", "obj_share",
                  "control_wards", "vision_per_min", "ward_takedowns", "counter_jungle", "duel_score_shrunk",
                  "duels_per_game", "deaths_while_ahead", "plates_game"])
ZERO_FILL_EXTRA = ["deaths_enemy_side_14", "objective_costing_deaths_14"]
# extra A/B candidates looked at in the effect-size and correlation steps only
EXTRA_CANDIDATES = ["duel_score_shrunk_14", "cs_diff_10", "deaths_while_ahead", "duels_per_game", "duels_14", "champ_comfort",
                    "first_back_time", "offlane_takedowns_14", "xp_diff_14", "gold_diff_14"]
LEAD_NAME = {"TOP": "lane_lead_14", "MIDDLE": "lane_lead_14", "JUNGLE": "jg_gold_diff_14",
             "BOTTOM": "bot_lead_14", "UTILITY": "bot_lead_14"}
# NULL means "nothing happened" for these, so the model uses 0 instead of a median
ZERO_FILL = set(["deaths_enemy_side", "late_deaths", "deaths_enemy_side_14", "objective_costing_deaths_14"])
C_GRID = [0.03, 0.1, 0.3, 1.0, 3.0]
MIN_MY_GAMES = 20   # below this a role gets counts only


def say(text):
    print(text)
    sys.stdout.flush()


def shown(role, feature):
    if feature == "lead_primary":
        return LEAD_NAME[role]
    return feature


# ---------------------------------------------------------------
# data
# ---------------------------------------------------------------
def load_rows(db):
    cur = db.execute("SELECT * FROM player_game_features WHERE eligible = 1")
    names = [d[0] for d in cur.description]
    rows = []
    for r in cur.fetchall():
        rows.append(dict(zip(names, r)))
    return rows


def role_matrix(rows, role, features):
    """Rows for one role that have a 14-minute lead. Returns dict with X (features+controls), y, groups."""
    sel = [r for r in rows if r["team_position"] == role and r["lead_primary"] is not None]
    cols = []
    for f in features:
        vals = [r[f] for r in sel]
        if all(v is None for v in vals):
            continue
        cols.append(f)
    X = np.full((len(sel), len(cols)), np.nan)
    for j, f in enumerate(cols):
        for i, r in enumerate(sel):
            if r[f] is not None:
                X[i, j] = r[f]
    for j, f in enumerate(cols):
        col = X[:, j]
        bad = np.isnan(col)
        if bad.any():
            if f in ZERO_FILL:
                col[bad] = 0.0
            else:
                col[bad] = np.nanmedian(col)
        X[:, j] = col
    ctrl = np.array([[r["side"], 1.0 if r["queue_id"] == 420 else 0.0] for r in sel], dtype=float)
    y = np.array([r["win"] for r in sel], dtype=int)
    mids = [r["match_id"] for r in sel]
    uniq = sorted(set(mids))
    gidx = np.array([uniq.index(m) for m in mids])
    return {"rows": sel, "cols": cols, "X": X, "ctrl": ctrl, "y": y, "g": gidx, "n_match": len(uniq),
            "start": np.array([r["game_start"] for r in sel], dtype=float)}


def make_folds(g, n_match, seed, k):
    rng = np.random.RandomState(seed)
    order = rng.permutation(n_match)
    fold_of_match = np.zeros(n_match, dtype=int)
    for pos, m in enumerate(order):
        fold_of_match[m] = pos % k
    return fold_of_match[g]


def make_l1(C):
    """L1 logistic regression; works with both the old (penalty, C) and new (alpha, l1_ratio) sklearn API."""
    try:
        return LogisticRegression(penalty="l1", solver="liblinear", C=C, max_iter=500)
    except TypeError:
        return LogisticRegression(alpha=1.0 / C, l1_ratio=1.0, solver="liblinear", max_iter=500)


def fit_l1(Xtr, ytr, C):
    mu = Xtr.mean(axis=0)
    sd = Xtr.std(axis=0)
    sd[sd == 0] = 1.0
    model = make_l1(C)
    model.fit((Xtr - mu) / sd, ytr)
    return model, mu, sd


def predict(model, mu, sd, X):
    return model.predict_proba((X - mu) / sd)[:, 1]


def safe_auc(y, p):
    if len(set(y.tolist())) < 2:
        return float("nan")
    return roc_auc_score(y, p)


def tune_c(X, y, g, n_match, seed=123):
    best, best_loss = C_GRID[0], 1e9
    fold = make_folds(g, n_match, seed, 3)
    for C in C_GRID:
        losses = []
        for k in range(3):
            tr, te = fold != k, fold == k
            model, mu, sd = fit_l1(X[tr], y[tr], C)
            p = np.clip(predict(model, mu, sd, X[te]), 1e-6, 1 - 1e-6)
            losses.append(log_loss(y[te], p, labels=[0, 1]))
        if np.mean(losses) < best_loss:
            best, best_loss = C, float(np.mean(losses))
    return best


def cv_scores(X, y, g, n_match, repeats, tuned=True, fixed_C=0.3):
    """Outer 5-fold grouped CV, repeated. Returns auc list, logloss, brier, mean oof probabilities."""
    aucs, lls, brs = [], [], []
    oof = np.zeros(len(y))
    for seed in range(repeats):
        fold = make_folds(g, n_match, seed + 1, 5)
        pred = np.zeros(len(y))
        for k in range(5):
            tr, te = fold != k, fold == k
            C = tune_c(X[tr], y[tr], g[tr], n_match, seed=seed + 50) if tuned else fixed_C
            model, mu, sd = fit_l1(X[tr], y[tr], C)
            pred[te] = predict(model, mu, sd, X[te])
        p = np.clip(pred, 1e-6, 1 - 1e-6)
        aucs.append(safe_auc(y, p))
        lls.append(log_loss(y, p, labels=[0, 1]))
        brs.append(brier_score_loss(y, p))
        oof += p / repeats
    return aucs, lls, brs, oof


def wilson(wins, n, z=1.96):
    if n == 0:
        return None, None
    p = wins / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def cohens_d(x, y):
    a, b = x[y == 1], x[y == 0]
    if len(a) < 2 or len(b) < 2:
        return float("nan")
    sp = math.sqrt(((len(a) - 1) * a.var(ddof=1) + (len(b) - 1) * b.var(ddof=1)) / (len(a) + len(b) - 2))
    if sp == 0:
        return float("nan")
    return float((a.mean() - b.mean()) / sp)


def vif_values(Z):
    out = []
    for j in range(Z.shape[1]):
        others = np.delete(Z, j, axis=1)
        A = np.hstack([others, np.ones((len(Z), 1))])
        coef, _, _, _ = np.linalg.lstsq(A, Z[:, j], rcond=None)
        resid = Z[:, j] - A @ coef
        ss_tot = ((Z[:, j] - Z[:, j].mean()) ** 2).sum()
        r2 = 1 - (resid ** 2).sum() / ss_tot if ss_tot > 0 else 0
        out.append(1.0 / max(1e-9, 1 - r2))
    return out


def percentile_of(value, pool):
    pool = np.asarray(pool, dtype=float)
    pool = pool[~np.isnan(pool)]
    if len(pool) == 0 or value is None or np.isnan(value):
        return None
    return float(100.0 * ((pool < value).sum() + 0.5 * (pool == value).sum()) / len(pool))


SCHEMA = """
DROP TABLE IF EXISTS effect_sizes; DROP TABLE IF EXISTS correlations; DROP TABLE IF EXISTS vif;
DROP TABLE IF EXISTS model_summary; DROP TABLE IF EXISTS model_coefs; DROP TABLE IF EXISTS calibration;
DROP TABLE IF EXISTS my_layer; DROP TABLE IF EXISTS lead_model; DROP TABLE IF EXISTS throws;
DROP TABLE IF EXISTS duel_profile; DROP TABLE IF EXISTS archetypes; DROP TABLE IF EXISTS profile_stats;
CREATE TABLE effect_sizes (window TEXT, role TEXT, feature TEXT, tier TEXT, n_rows INTEGER, n_matches INTEGER,
    d REAL, d_lo REAL, d_hi REAL, r REAL, auc REAL, auc_lo REAL, auc_hi REAL, flag_d INTEGER, in_model INTEGER);
CREATE TABLE correlations (role TEXT, a TEXT, b TEXT, rho REAL);
CREATE TABLE vif (role TEXT, feature TEXT, vif REAL);
CREATE TABLE model_summary (variant TEXT, role TEXT, n_rows INTEGER, n_matches INTEGER, chosen_c REAL,
    base_auc REAL, base_logloss REAL, base_brier REAL, model_auc REAL, model_auc_sd REAL,
    model_logloss REAL, model_brier REAL, null_mean REAL, null_p95 REAL, perm_pass INTEGER,
    time_train_n INTEGER, time_test_n INTEGER, time_base_auc REAL, time_model_auc REAL, beats_baseline INTEGER);
CREATE TABLE model_coefs (variant TEXT, role TEXT, feature TEXT, coef_std REAL, selected_pct REAL, sign_agree_pct REAL,
    stable INTEGER, d_flag INTEGER, claim INTEGER);
CREATE TABLE calibration (variant TEXT, role TEXT, bin_no INTEGER, n INTEGER, mean_pred REAL, obs_rate REAL);
CREATE TABLE my_layer (role TEXT, feature TEXT, my_n INTEGER, my_mean REAL, my_lo REAL, my_hi REAL,
    pooled_mean REAL, pooled_sd REAL, percentile REAL, gap_sd REAL, coef_std REAL, priority REAL,
    validated INTEGER, too_few INTEGER);
CREATE TABLE lead_model (role TEXT, feature TEXT, coef_std REAL, lo REAL, hi REAL, r2_cv REAL, n_rows INTEGER);
CREATE TABLE throws (grp TEXT, n INTEGER, wins INTEGER, win_rate REAL, lo REAL, hi REAL, too_few INTEGER);
CREATE TABLE duel_profile (scope TEXT, n_duels INTEGER, wins INTEGER, expected_wins REAL, score REAL,
    rate_shrunk REAL, wilson_lo REAL, wilson_hi REAL, printable INTEGER, p0 REAL);
CREATE TABLE archetypes (archetype TEXT, score REAL, lo REAL, hi REAL, label TEXT, n INTEGER,
    features TEXT, caveat TEXT, rolling_json TEXT);
CREATE TABLE profile_stats (stat TEXT PRIMARY KEY, value REAL, note TEXT);
"""


def main():
    say("=== analyze_features.py ===")
    if not os.path.exists(DB):
        print("FATAL: run build_features.py first")
        sys.exit(1)
    db = sqlite3.connect(DB)
    db.executescript(SCHEMA)
    meta = dict(db.execute("SELECT feature, tier FROM feature_meta").fetchall())
    rows = load_rows(db)
    rng = np.random.RandomState(7)

    coef_store = {}
    mats = {}

    for variant in ("window14", "as_specified"):
        for role in ROLES:
            feats = (WINDOW_FEATURES if variant == "window14" else ROLE_FEATURES)[role]
            M = role_matrix(rows, role, feats)
            if variant == "window14":
                mats[role] = M
            cols = M["cols"]
            X, ctrl, y, g, nm = M["X"], M["ctrl"], M["y"], M["g"], M["n_match"]
            say("--- [" + variant + "] " + ROLE_LABEL[role] + ": " + str(len(y)) + " rows, " + str(nm) + " matches, features " + str(len(cols)))
            full = np.hstack([X, ctrl])
            base = np.hstack([X[:, [cols.index("lead_primary")]], ctrl])

            # 1. baseline
            b_auc, b_ll, b_br, _ = cv_scores(base, y, g, nm, 10, tuned=False, fixed_C=1.0)
            # 4. regularised model
            m_auc, m_ll, m_br, oof = cv_scores(full, y, g, nm, 10, tuned=True)
            C = tune_c(full, y, g, nm)

            # 2. effect sizes (candidates = model features + extras)
            cand = list(cols)
            for f in ROLE_FEATURES[role] + EXTRA_CANDIDATES:
                if f not in cand and any(r[f] is not None for r in M["rows"]):
                    if f == "offlane_takedowns_14" and role == "JUNGLE":
                        continue
                    cand.append(f)
            CM = np.full((len(y), len(cand)), np.nan)
            for j, f in enumerate(cand):
                for i, r in enumerate(M["rows"]):
                    if r[f] is not None:
                        CM[i, j] = r[f]
                col = CM[:, j]
                if np.isnan(col).any():
                    col[np.isnan(col)] = 0.0 if f in ZERO_FILL else np.nanmedian(col)
            by_match = {}
            for i, m in enumerate(g):
                by_match.setdefault(int(m), []).append(i)
            match_ids = list(by_match.keys())
            boot_d = np.zeros((1000, len(cand)))
            boot_auc = np.zeros((1000, len(cand)))
            for b in range(1000):
                pick = rng.choice(match_ids, size=len(match_ids), replace=True)
                idx = np.concatenate([by_match[int(m)] for m in pick])
                yb = y[idx]
                for j in range(len(cand)):
                    xb = CM[idx, j]
                    boot_d[b, j] = cohens_d(xb, yb)
                    if yb.min() != yb.max():
                        ranks = rankdata(xb)
                        n1 = yb.sum()
                        n0 = len(yb) - n1
                        boot_auc[b, j] = (ranks[yb == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)
                    else:
                        boot_auc[b, j] = np.nan
            for j, f in enumerate(cand):
                d = cohens_d(CM[:, j], y)
                auc = safe_auc(y, CM[:, j])
                rr = float(np.corrcoef(CM[:, j], y)[0, 1]) if CM[:, j].std() > 0 else float("nan")
                d_lo, d_hi = np.nanpercentile(boot_d[:, j], [2.5, 97.5])
                a_lo, a_hi = np.nanpercentile(boot_auc[:, j], [2.5, 97.5])
                if variant == "window14":
                  db.execute("INSERT INTO effect_sizes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           ("game" if f in WHOLE_GAME else "14", role, shown(role, f), meta.get(f, "B" if f == "lead_primary" else "?"), len(y), nm, d,
                            float(d_lo), float(d_hi), rr, auc, float(a_lo), float(a_hi),
                            1 if abs(d) >= 0.3 else 0, 1 if f in cols else 0))
            d_flags = {f: abs(cohens_d(CM[:, cand.index(f)], y)) >= 0.3 for f in cols}

            # 3. Spearman matrix + VIF
            pairs = 0
            for a in range(len(cand)):
                for b in range(a + 1, len(cand)):
                    rho = spearmanr(CM[:, a], CM[:, b]).correlation
                    if rho is not None and not np.isnan(rho) and abs(rho) > 0.7:
                        if variant == "window14":
                          db.execute("INSERT INTO correlations VALUES (?,?,?,?)",
                                   (role, shown(role, cand[a]), shown(role, cand[b]), float(rho)))
                        pairs += 1
            Z = (X - X.mean(axis=0)) / np.where(X.std(axis=0) == 0, 1, X.std(axis=0))
            for f, v in zip(cols, vif_values(Z)):
                if variant == "window14":
                  db.execute("INSERT INTO vif VALUES (?,?,?)", (role, shown(role, f), float(v)))

            # 5. bootstrap stability
            full_model, mu, sd = fit_l1(full, y, C)
            full_coef = full_model.coef_[0]
            sel = np.zeros(len(cols))
            same = np.zeros(len(cols))
            for b in range(500):
                pick = rng.choice(match_ids, size=len(match_ids), replace=True)
                idx = np.concatenate([by_match[int(m)] for m in pick])
                if y[idx].min() == y[idx].max():
                    continue
                mdl, _, _ = fit_l1(full[idx], y[idx], C)
                cf = mdl.coef_[0][:len(cols)]
                on = cf != 0
                sel += on
                same += on & (np.sign(cf) == np.sign(full_coef[:len(cols)]))
            sel_pct = 100.0 * sel / 500
            sign_pct = np.where(sel > 0, 100.0 * same / np.maximum(sel, 1), 0.0)

            # 6. permutation null (match-level label flips)
            null = []
            for k in range(200):
                flip = rng.rand(nm) < 0.5
                yp = np.where(flip[g], 1 - y, y)
                a, _, _, _ = cv_scores(full, yp, g, nm, 1, tuned=False, fixed_C=C)
                null.append(a[0])
            null_p95 = float(np.nanpercentile(null, 95))
            perm_pass = 1 if float(np.mean(m_auc)) > null_p95 else 0

            # 7. calibration (5 quantile bins of out-of-fold probability)
            order = np.argsort(oof)
            for bin_no, chunk in enumerate(np.array_split(order, 5)):
                db.execute("INSERT INTO calibration VALUES (?,?,?,?,?,?)",
                           (variant, role, bin_no + 1, len(chunk), float(oof[chunk].mean()), float(y[chunk].mean())))

            # 8. time check
            by_time = sorted(range(len(match_ids)), key=lambda m: np.mean(M["start"][by_match[m]]))
            cut = int(0.7 * len(by_time))
            train_m = set(by_time[:cut])
            tr = np.array([int(m) in train_m for m in g])
            te = ~tr
            t_base = t_model = float("nan")
            if te.sum() > 10 and len(set(y[tr].tolist())) == 2 and len(set(y[te].tolist())) == 2:
                bm, bmu, bsd = fit_l1(base[tr], y[tr], 1.0)
                t_base = safe_auc(y[te], predict(bm, bmu, bsd, base[te]))
                mm, mmu, msd = fit_l1(full[tr], y[tr], C)
                t_model = safe_auc(y[te], predict(mm, mmu, msd, full[te]))

            beats = 1 if float(np.mean(m_auc)) > float(np.mean(b_auc)) else 0
            db.execute("INSERT INTO model_summary VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (variant, role, len(y), nm, C, float(np.mean(b_auc)), float(np.mean(b_ll)), float(np.mean(b_br)),
                        float(np.mean(m_auc)), float(np.std(m_auc)), float(np.mean(m_ll)), float(np.mean(m_br)),
                        float(np.mean(null)), null_p95, perm_pass, int(tr.sum()), int(te.sum()), t_base, t_model, beats))
            coefs = {}
            for j, f in enumerate(cols):
                stable = 1 if (sel_pct[j] >= 70 and sign_pct[j] >= 90) else 0
                claim = 1 if (stable and d_flags[f] and perm_pass) else 0
                coefs[f] = {"coef": float(full_coef[j]), "claim": claim}
                db.execute("INSERT INTO model_coefs VALUES (?,?,?,?,?,?,?,?,?)",
                           (variant, role, shown(role, f), float(full_coef[j]), float(sel_pct[j]), float(sign_pct[j]),
                            stable, 1 if d_flags[f] else 0, claim))
            if variant == "window14":
                coef_store[role] = coefs
            say("    baseline AUC %.3f | model AUC %.3f | null p95 %.3f | pass %d | %d strongly correlated pairs"
                % (np.mean(b_auc), np.mean(m_auc), null_p95, perm_pass, pairs))

            # second model: what creates a lead? early habits -> lead_primary (ridge, standardized)
            habit_names = ["cs_10", "early_deaths_14", "gank_deaths_14", "duels_14", "early_takedowns_14",
                           "champ_comfort", "first_back_time"]
            if role == "JUNGLE":
                habit_names[0] = "jg_cs_10"
            if role == "UTILITY":
                habit_names = habit_names[1:]
            H = []
            used = []
            for f in habit_names:
                vals = [r[f] for r in M["rows"]]
                if all(v is None for v in vals):
                    continue
                col = np.array([np.nan if v is None else v for v in vals], dtype=float)
                col[np.isnan(col)] = np.nanmedian(col)
                H.append(col)
                used.append(f)
            H = np.column_stack(H + [M["ctrl"][:, 0]])
            lead = np.array([r["lead_primary"] for r in M["rows"]], dtype=float)
            Hs = (H - H.mean(axis=0)) / np.where(H.std(axis=0) == 0, 1, H.std(axis=0))
            ls = (lead - lead.mean()) / (lead.std() or 1.0)
            fold = make_folds(g, nm, 3, 5)
            pred = np.zeros(len(ls))
            for k in range(5):
                mdl = Ridge(alpha=10.0).fit(Hs[fold != k], ls[fold != k])
                pred[fold == k] = mdl.predict(Hs[fold == k])
            r2 = 1 - ((ls - pred) ** 2).sum() / ((ls - ls.mean()) ** 2).sum()
            center = Ridge(alpha=10.0).fit(Hs, ls).coef_
            bs = np.zeros((300, len(center)))
            for b in range(300):
                pick = rng.choice(match_ids, size=len(match_ids), replace=True)
                idx = np.concatenate([by_match[int(m)] for m in pick])
                bs[b] = Ridge(alpha=10.0).fit(Hs[idx], ls[idx]).coef_
            for j, f in enumerate(used + ["side"]):
                lo, hi = np.percentile(bs[:, j], [2.5, 97.5])
                if variant == "window14":
                  db.execute("INSERT INTO lead_model VALUES (?,?,?,?,?,?,?)",
                           (role, f, float(center[j]), float(lo), float(hi), float(r2), len(ls)))

    # ---------------------------------------------------------------
    # 9. your layer
    # ---------------------------------------------------------------
    say("--- your layer")
    for role in ROLES:
        M = mats[role]
        sel_rows = M["rows"]
        mine = [r for r in sel_rows if r["is_me"] == 1]
        others = [r for r in sel_rows if r["is_me"] == 0]
        too_few = 1 if len(mine) < MIN_MY_GAMES else 0
        items = []
        for f in M["cols"]:
            ov = np.array([r[f] for r in others if r[f] is not None], dtype=float)
            mv = np.array([r[f] for r in mine if r[f] is not None], dtype=float)
            if f in ZERO_FILL:
                ov = np.array([0.0 if r[f] is None else r[f] for r in others])
                mv = np.array([0.0 if r[f] is None else r[f] for r in mine])
            if len(ov) < 5 or len(mv) == 0:
                continue
            my_mean = float(mv.mean())
            boots = [rng.choice(mv, size=len(mv), replace=True).mean() for _ in range(1000)]
            lo, hi = np.percentile(boots, [10, 90])    # 80% interval
            sd = float(ov.std()) or 1.0
            coef = coef_store[role][f]["coef"]
            gap = (float(ov.mean()) - my_mean) / sd * (1 if coef >= 0 else -1)   # positive = worse than pool
            priority = abs(coef) * max(0.0, gap)
            items.append((role, shown(role, f), len(mv), my_mean, float(lo), float(hi), float(ov.mean()), sd,
                          percentile_of(my_mean, ov), gap, coef, priority, coef_store[role][f]["claim"], too_few))
        for it in items:
            db.execute("INSERT INTO my_layer VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", it)

    # throws: lead conversion
    ahead = [r for r in rows if r["lead_primary"] is not None and r["lead_primary"] > 0]
    groups = [
        ("ahead at 14, no death while ahead", [r for r in ahead if (r["deaths_while_ahead"] or 0) == 0]),
        ("ahead at 14, died while ahead 1+", [r for r in ahead if (r["deaths_while_ahead"] or 0) >= 1]),
        ("ahead at 14, no objective-costing death", [r for r in ahead if (r["objective_costing_deaths"] or 0) == 0]),
        ("ahead at 14, objective-costing death 1+", [r for r in ahead if (r["objective_costing_deaths"] or 0) >= 1]),
    ]
    for name, grp in groups:
        n = len(grp)
        wins = sum(r["win"] for r in grp)
        lo, hi = wilson(wins, n)
        db.execute("INSERT INTO throws VALUES (?,?,?,?,?,?,?)",
                   (name, n, wins, wins / n if n else None, lo, hi, 1 if n < 20 else 0))

    # duel profile
    k, pooled_p0 = 10.0, {}
    for role in ROLES:
        rr = [r for r in rows if r["team_position"] == role and r["is_me"] == 0]
        n = sum(r["duels_per_game"] or 0 for r in rr)
        w = sum(r["duel_wins"] or 0 for r in rr)
        pooled_p0[role] = w / n if n else 0.5
    my_rows = [r for r in rows if r["is_me"] == 1]
    for scope, selr in [("all my games", my_rows)] + [(ROLE_LABEL[ro], [r for r in my_rows if r["team_position"] == ro]) for ro in ROLES]:
        n = int(sum(r["duels_per_game"] or 0 for r in selr))
        w = float(sum(r["duel_wins"] or 0 for r in selr))
        e = float(sum(r["duel_expected"] or 0 for r in selr))
        if scope == "all my games":
            p0 = float(np.mean([pooled_p0[r["team_position"]] for r in selr])) if selr else 0.5
        else:
            p0 = pooled_p0[[ro for ro in ROLES if ROLE_LABEL[ro] == scope][0]]
        lo, hi = wilson(w, n)
        db.execute("INSERT INTO duel_profile VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (scope, n, int(w), e, (w - e) / n if n else None, (w + k * p0) / (n + k), lo, hi,
                    1 if n >= 15 else 0, p0))

    # ---------------------------------------------------------------
    # archetypes (percentile bands with 80% intervals)
    # ---------------------------------------------------------------
    say("--- archetypes")
    pool = {}   # (role, feature) -> values of other players
    for r in rows:
        if r["is_me"] == 0 and r["team_position"] in ROLES:
            for f, v in r.items():
                if isinstance(v, (int, float)) and v is not None:
                    pool.setdefault((r["team_position"], f), []).append(float(v))

    ARCH = [
        ("Early-game bully", ["lead_primary", "cs_diff_10", "plates_14", "duels_14"], [], "", 0),
        ("Aggressive duelist", ["duels_per_game", "duel_score_shrunk", "solo_kills"], [], "", 15),
        ("High-risk, high-variance", ["deaths_enemy_side", "deaths_while_ahead"], [], "", 0),
        ("Vision and utility", ["vision_per_min", "control_wards", "ward_takedowns"], [], "", 0),
        ("Teamfight fighter", ["teamfight_participation", "damage_taken_share"], [], "", 0),
        ("Objective and macro", ["obj_presence", "plates_14", "offlane_takedowns_14", "objective_costing_deaths"],
         ["objective_costing_deaths"],
         "Partly derivable: wave management and rotations are not in the data.", 0),
        ("Scaling and farm-focused", ["cs_per_min_14_25", "early_takedowns_14"], ["early_takedowns_14"],
         "Partly a guess: mostly a function of champion picks (champion class tags are not in the data).", 0),
    ]
    ordered_mine = sorted(my_rows, key=lambda r: r["game_start"])
    arch_notes = {
        "Teamfight fighter": "Heuristic: teamfights are clusters of 3+ kills within 15 s and 2,500 units; damage taken share is the stand-in for damage taken in fights.",
        "High-risk, high-variance": "lane_lead_sd is shown separately under profile stats, since it needs a game history.",
    }
    duel_total = int(sum(r["duels_per_game"] or 0 for r in my_rows))
    for name, feats, reverse, caveat, min_duels in ARCH:
        game_scores = []
        for r in ordered_mine:
            pcts = []
            for f in feats:
                v = r.get(f)
                if v is None and f in ZERO_FILL:
                    v = 0.0
                if v is None:
                    continue
                p = percentile_of(float(v), pool.get((r["team_position"], f), []))
                if p is None:
                    continue
                pcts.append(100.0 - p if f in reverse else p)
            game_scores.append(float(np.mean(pcts)) if pcts else None)
        valid = np.array([s for s in game_scores if s is not None])
        if len(valid) == 0:
            continue
        score = float(valid.mean())
        boots = [rng.choice(valid, size=len(valid), replace=True).mean() for _ in range(1000)]
        lo, hi = [float(x) for x in np.percentile(boots, [10, 90])]
        label = "not distinguishable from typical"
        if lo > 60:
            label = "leans " + name.lower()
        elif hi < 40:
            label = "rarely " + name.lower()
        if min_duels and duel_total < min_duels:
            label = "needs at least " + str(min_duels) + " strict duels (have " + str(duel_total) + ")"
        rolling = []
        for i in range(29, len(game_scores)):
            window = [s for s in game_scores[i - 29:i + 1] if s is not None]
            if len(window) >= 10:
                rolling.append(round(float(np.mean(window)), 1))
        note = (caveat + " " + arch_notes.get(name, "")).strip()
        db.execute("INSERT INTO archetypes VALUES (?,?,?,?,?,?,?,?,?)",
                   (name, score, lo, hi, label, len(valid), ", ".join(feats), note, json.dumps(rolling)))
        say("    " + name + ": %.1f [%.1f, %.1f] n=%d -> %s" % (score, lo, hi, len(valid), label))

    # profile stats: lane_lead_sd over last 20 games with 14-minute data
    last = [r["gold_diff_14"] for r in ordered_mine if r["gold_diff_14"] is not None][-20:]
    if len(last) >= 5:
        db.execute("INSERT INTO profile_stats VALUES ('lane_lead_sd', ?, ?)",
                   (float(np.std(last, ddof=1)), "SD of gold_diff_14 over your last " + str(len(last)) + " games. A profile stat, not a model feature."))
    db.execute("INSERT INTO profile_stats VALUES ('my_games', ?, 'eligible games of yours (after hygiene)')", (len(my_rows),))

    db.commit()
    db.close()
    say("Done. Open the dashboard: python dashboard/app.py  ->  /features")


main()
