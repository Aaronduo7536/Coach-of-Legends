"""
classifier/stats_toolkit.py

The five shared statistical tools plus label_gate().
Plain loops on purpose: every number can be checked by hand.

  1. cross_fit_expected     pooled logistic model, 5-fold grouped by match
  2. above_expected         score and z-test
  3. decompose              selection + execution
  4. shrink / wilson        small-sample shrinkage and intervals
  5. bootstrap_position     "where you sit" interval
"""

import math
import random
import warnings

import numpy as np
from sklearn.linear_model import LogisticRegression

from classifier import definitions as D

warnings.filterwarnings("ignore", category=FutureWarning)

VERBOSE = False


def say(text):
    if VERBOSE:
        print("[toolkit] " + text)


def sigmoid(t):
    if t >= 0:
        return 1.0 / (1.0 + math.exp(-t))
    e = math.exp(t)
    return e / (1.0 + e)


# ---------------------------------------------------------------------------
# 1. expected-outcome model
# ---------------------------------------------------------------------------
def fit_logistic(X, y, fit_intercept=True):
    """Unpenalised-ish logistic fit (C large). Returns (intercept, [coefs])."""
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=int)
    model = LogisticRegression(C=1e6, fit_intercept=fit_intercept, max_iter=1000)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.fit(X, y)
    intercept = float(model.intercept_[0]) if fit_intercept else 0.0
    coefs = [float(c) for c in model.coef_[0]]
    return intercept, coefs


def predict_logistic(intercept, coefs, X):
    out = []
    for row in X:
        t = intercept
        for j in range(len(coefs)):
            t += coefs[j] * row[j]
        out.append(sigmoid(t))
    return out


def cross_fit_expected(X, y, groups, is_me, n_folds=None, seed=None, fit_intercept=True):
    """
    Expected probability for every row.
      - models are fitted on pooled rows only (is_me == 0)
      - rows are split into folds by group (match), so a row's p comes from a model
        that never saw that match
    Returns a list of p, one per input row.
    """
    if n_folds is None:
        n_folds = D.N_FOLDS
    if seed is None:
        seed = D.RANDOM_SEED
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=int)
    unique_groups = sorted(set(groups))
    rng = random.Random(seed)
    rng.shuffle(unique_groups)
    fold_of_group = {}
    for i, g in enumerate(unique_groups):
        fold_of_group[g] = i % n_folds
    folds = np.array([fold_of_group[g] for g in groups])
    is_me = np.asarray(is_me, dtype=int)

    p = np.zeros(len(y))
    for k in range(n_folds):
        train_mask = (folds != k) & (is_me == 0)
        test_mask = folds == k
        say("fold %d: train %d pooled rows, score %d rows" % (k, train_mask.sum(), test_mask.sum()))
        intercept, coefs = fit_logistic(X[train_mask], y[train_mask], fit_intercept)
        scored = predict_logistic(intercept, coefs, X[test_mask])
        idx = np.where(test_mask)[0]
        for j in range(len(idx)):
            p[idx[j]] = scored[j]
    return [float(v) for v in p]


# ---------------------------------------------------------------------------
# 2. above-expected score and z-test
# ---------------------------------------------------------------------------
def above_expected(y, p):
    """Returns dict: n, wins, raw, expected, score, z. z uses per-event p(1-p)."""
    n = len(y)
    if n == 0:
        return {"n": 0, "wins": 0, "raw": None, "expected": None, "score": None, "z": None}
    wins = 0.0
    sum_p = 0.0
    var = 0.0
    for i in range(n):
        wins += y[i]
        sum_p += p[i]
        var += p[i] * (1.0 - p[i])
    z = 0.0
    if var > 0:
        z = (wins - sum_p) / math.sqrt(var)
    return {"n": n, "wins": wins, "raw": wins / n, "expected": sum_p / n,
            "score": (wins - sum_p) / n, "z": z}


# ---------------------------------------------------------------------------
# 3. selection / execution
# ---------------------------------------------------------------------------
def decompose(raw, expected, baseline=0.5):
    """WR_raw - base = (p_bar - base) + (WR_raw - p_bar)."""
    selection = expected - baseline
    execution = raw - expected
    return {"selection": selection, "execution": execution}


# ---------------------------------------------------------------------------
# 4. shrinkage and Wilson
# ---------------------------------------------------------------------------
def shrink(wins, n, prior, k=None):
    if k is None:
        k = D.SHRINK_K
    return (wins + k * prior) / (n + k)


def wilson(wins, n, z=1.96):
    if n == 0:
        return (None, None)
    phat = wins / n
    denom = 1.0 + z * z / n
    centre = (phat + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(phat * (1.0 - phat) / n + z * z / (4.0 * n * n)) / denom
    return (centre - half, centre + half)


def rate_visible(n):
    """Hide any rate with n < 15."""
    return n >= D.MIN_EVENTS


# ---------------------------------------------------------------------------
# 5. bootstrap "where you sit"
# ---------------------------------------------------------------------------
def oriented_z(mean_you, mean_pool, sd_pool, direction):
    if sd_pool == 0:
        return 0.0
    return direction * (mean_you - mean_pool) / sd_pool


def bootstrap_position(my_values, pool_values, direction, n_boot=None, seed=None):
    """
    Resample your games with replacement. For each draw compute oriented z vs the pool.
    Returns dict: z, lo, hi (10th/90th percentile of z), p_bad (share of draws with z < 0).
    """
    if n_boot is None:
        n_boot = D.N_BOOTSTRAP
    if seed is None:
        seed = D.RANDOM_SEED
    mine = np.asarray(my_values, dtype=float)
    pool = np.asarray(pool_values, dtype=float)
    pool_mean = float(pool.mean())
    pool_sd = float(pool.std())
    z_point = oriented_z(float(mine.mean()), pool_mean, pool_sd, direction)
    rng = np.random.default_rng(seed)
    draws = []
    bad = 0
    for b in range(n_boot):
        pick = rng.integers(0, len(mine), size=len(mine))
        z_b = oriented_z(float(mine[pick].mean()), pool_mean, pool_sd, direction)
        draws.append(z_b)
        if z_b < 0:
            bad += 1
    lo = float(np.percentile(draws, D.BOOT_LO))
    hi = float(np.percentile(draws, D.BOOT_HI))
    return {"z": z_point, "lo": lo, "hi": hi, "p_bad": bad / float(n_boot),
            "pool_mean": pool_mean, "pool_sd": pool_sd, "my_mean": float(mine.mean()),
            "n": len(mine)}


# ---------------------------------------------------------------------------
# shared confidence: match-level bootstrap
# ---------------------------------------------------------------------------
RESAMPLE_UNIT = "match_id"


def bootstrap_conf(per_game_values, n_draws=1000, seed=None):
    """
    The one confidence function for every module.
      per_game_values = {match_id: z of my game in that match}   (ONE value per match)
    Resamples MATCHES with replacement (never individual events).
    conf = share of draws where sign(mean z) == sign(original mean z).  0.0 when the original mean is exactly 0.
    """
    if not isinstance(per_game_values, dict):
        raise TypeError("bootstrap_conf needs {match_id: value}: the resampled unit must be the match")
    if seed is None:
        seed = D.RANDOM_SEED
    match_ids = sorted(per_game_values)
    if len(match_ids) == 0:
        return 0.0
    values = np.asarray([per_game_values[m] for m in match_ids], dtype=float)
    original = float(values.mean())
    if original > 0:
        target = 1
    elif original < 0:
        target = -1
    else:
        return 0.0
    rng = np.random.default_rng(seed)
    same = 0
    for b in range(n_draws):
        pick = rng.integers(0, len(values), size=len(values))
        mean = float(values[pick].mean())
        if mean > 0:
            sign = 1
        elif mean < 0:
            sign = -1
        else:
            sign = 0
        if sign == target:
            same += 1
    return same / float(n_draws)


# ---------------------------------------------------------------------------
# validation of a per-game metric: effect size d, incremental d, permutation null, time check
# (everything resamples MATCHES; a match is summarised once, so a draw is a sum of per-match rows)
# ---------------------------------------------------------------------------
# per-match summary, one row per match, one block per outcome (0 = loss, 1 = win):
#   [n, sum gold, sum metric, sum gold^2, sum gold*metric, sum metric^2]
N_STATS = 6
D_MIN = 0.2              # smallest |d| that counts as an effect
D_TIME_MIN = 0.1         # newest 30% of matches must still show at least this
INC_CHUNK = 200          # bootstrap draws handled at once (memory)


def build_match_stats(records):
    """
    records = list of dict(match_id, value, win, gold) for the POOLED rows of one role (gold may be None).
    Returns (match_ids, array of shape (matches, 2, N_STATS)).
    """
    by_match = {}
    for r in records:
        if r["match_id"] not in by_match:
            by_match[r["match_id"]] = np.zeros((2, N_STATS))
        block = by_match[r["match_id"]][1 if r["win"] == 1 else 0]
        gold = r["gold"] if r["gold"] is not None else 0.0
        block[0] += 1
        block[1] += gold
        block[2] += r["value"]
        block[3] += gold * gold
        block[4] += gold * r["value"]
        block[5] += r["value"] * r["value"]
    match_ids = sorted(by_match)
    arr = np.zeros((len(match_ids), 2, N_STATS))
    for i in range(len(match_ids)):
        arr[i] = by_match[match_ids[i]]
    return match_ids, arr


def d_from_totals(totals):
    """Cohen's d (wins vs losses) of the metric from summed stats of shape (..., 2, N_STATS)."""
    n = totals[..., :, 0]
    s = totals[..., :, 2]
    ss = totals[..., :, 5]
    with np.errstate(divide="ignore", invalid="ignore"):
        mean = s / n
        sq = ss - s * s / n
        pooled = (sq[..., 0] + sq[..., 1]) / (n[..., 0] + n[..., 1] - 2)
        return (mean[..., 1] - mean[..., 0]) / np.sqrt(pooled)


def residual_d_from_totals(totals):
    """Cohen's d of the residual of metric ~ a + b * gold (fitted on all rows in the totals), wins vs losses."""
    n = totals[..., :, 0]
    sx = totals[..., :, 1]
    sy = totals[..., :, 2]
    sxx = totals[..., :, 3]
    sxy = totals[..., :, 4]
    syy = totals[..., :, 5]
    N = n.sum(axis=-1)
    Sx = sx.sum(axis=-1)
    Sy = sy.sum(axis=-1)
    Sxx = sxx.sum(axis=-1)
    Sxy = sxy.sum(axis=-1)
    with np.errstate(divide="ignore", invalid="ignore"):
        b = (N * Sxy - Sx * Sy) / (N * Sxx - Sx * Sx)
        a = (Sy - b * Sx) / N
        a2 = a[..., None]
        b2 = b[..., None]
        sr = sy - a2 * n - b2 * sx
        srr = syy + a2 * a2 * n + b2 * b2 * sxx - 2 * a2 * sy - 2 * b2 * sxy + 2 * a2 * b2 * sx
        mean = sr / n
        sq = srr - n * mean * mean
        pooled = (sq[..., 0] + sq[..., 1]) / (n[..., 0] + n[..., 1] - 2)
        return (mean[..., 1] - mean[..., 0]) / np.sqrt(pooled)


def bootstrap_totals(arr, n_draws, rng, chunk=None):
    """Yield summed stats for resampled MATCHES, in chunks: shape (chunk, 2, N_STATS)."""
    if chunk is None:
        chunk = INC_CHUNK
    m = arr.shape[0]
    done = 0
    while done < n_draws:
        size = min(chunk, n_draws - done)
        idx = rng.integers(0, m, size=(size, m))
        yield arr[idx].sum(axis=1)
        done += size


def ci_from_draws(draws):
    values = np.asarray(draws, dtype=float)
    values = values[~np.isnan(values)]
    if len(values) == 0:
        return None, None
    return float(np.percentile(values, 2.5)), float(np.percentile(values, 97.5))


def records_from_dicts(per_game_metric, per_game_win, per_game_gold=None):
    """{(match_id, pid): value} dicts -> list of record dicts (keys must be (match_id, pid))."""
    records = []
    for key in per_game_metric:
        if per_game_metric[key] is None or key not in per_game_win:
            continue
        gold = None
        if per_game_gold is not None:
            gold = per_game_gold.get(key)
        records.append({"match_id": key[0], "value": float(per_game_metric[key]), "win": per_game_win[key], "gold": gold})
    return records


def incremental_d(per_game_metric, per_game_golddiff14, per_game_win, n_draws=1000, seed=None):
    """
    Does the metric tell us anything beyond the 14-minute gold lead?
      fit  metric = a + b * golddiff14  on the pooled rows (is_me = 0) of one role,
      residual = metric - (a + b * golddiff14),
      return Cohen's d of the residual (wins vs losses) with a 95% match-level bootstrap CI (the line is refitted in
      every draw).  Inputs are {(match_id, pid): value} dicts for the pooled rows of one role.
    Returns dict(d_inc, lo, hi, n) or None when there are too few rows.
    """
    if seed is None:
        seed = D.RANDOM_SEED
    records = []
    for r in records_from_dicts(per_game_metric, per_game_win, per_game_golddiff14):
        if r["gold"] is not None:
            records.append(r)
    if len(records) < 30:
        return None
    match_ids, arr = build_match_stats(records)
    point = float(residual_d_from_totals(arr.sum(axis=0)))
    rng = np.random.default_rng(seed)
    draws = []
    for totals in bootstrap_totals(arr, n_draws, rng):
        draws = draws + list(residual_d_from_totals(totals))
    lo, hi = ci_from_draws(draws)
    return {"d_inc": point, "lo": lo, "hi": hi, "n": len(records)}


def validate_metric(per_game_metric, per_game_golddiff14, per_game_win, per_game_start, direction, outcome_like,
                    n_draws=1000, n_perm=200, seed=None):
    """
    A new metric is validated only when ALL of these pass (match-level resampling everywhere; pooled rows of one role):
      a) 95% bootstrap CI of d excludes 0 and |d| >= 0.2 (and the sign of d matches the good direction)
      b) permutation null: the win labels are flipped per match (a match has a winning and a losing side) 200 times;
         the real |d| beats the 95th percentile of the shuffled |d|
      c) time check: on the newest 30% of matches d has the same sign and |d| >= 0.1
      d) outcome_like metrics only: not redundant.  redundant = |d_inc| < 0.15 or the d_inc CI contains 0
         (d_inc = d of the residual after removing the 14-minute gold lead).  The incremental test and the
         redundant flag are computed for EVERY metric; a redundant metric that is not outcome_like is still
         validated but Takeaways cap it at the "likely" tier ("explained by lead").
    Inputs are {(match_id, pid): value} dicts for the pooled rows of one role; per_game_start is {match_id: ms}.
    Returns a dict with d, d_lo, d_hi, d_inc, d_inc_lo, d_inc_hi, ci, null, time, inc (True/False, inc None when not
    required), validated, notes.
    """
    if seed is None:
        seed = D.RANDOM_SEED
    out = {"d": None, "d_lo": None, "d_hi": None, "d_inc": None, "d_inc_lo": None, "d_inc_hi": None,
           "ci": False, "null": False, "time": False, "inc": None, "redundant": False, "validated": False,
           "notes": [], "n": 0}
    records = records_from_dicts(per_game_metric, per_game_win, per_game_golddiff14)
    out["n"] = len(records)
    if len(records) < 30:
        out["notes"].append("fewer than 30 pooled games")
        return out
    match_ids, arr = build_match_stats(records)
    point = float(d_from_totals(arr.sum(axis=0)))
    if np.isnan(point):
        out["notes"].append("d is undefined (no spread or one outcome missing)")
        return out
    out["d"] = point
    rng = np.random.default_rng(seed)
    draws = []
    for totals in bootstrap_totals(arr, n_draws, rng):
        draws = draws + list(d_from_totals(totals))
    lo, hi = ci_from_draws(draws)
    out["d_lo"] = lo
    out["d_hi"] = hi
    sign_ok = (direction > 0 and point > 0) or (direction < 0 and point < 0)
    out["ci"] = bool(lo is not None and (lo > 0 or hi < 0) and abs(point) >= D_MIN and sign_ok)
    if not sign_ok:
        out["notes"].append("sign of d does not match the good direction")

    # b) permutation null: flip the outcome of every match with probability 1/2
    m = arr.shape[0]
    swapped = arr[:, ::-1, :]
    null = []
    done = 0
    while done < n_perm:
        size = min(INC_CHUNK, n_perm - done)
        flip = rng.integers(0, 2, size=(size, m)).astype(bool)
        pick = np.where(flip[:, :, None, None], swapped[None, :, :, :], arr[None, :, :, :])
        null = null + list(np.abs(d_from_totals(pick.sum(axis=1))))
        done += size
    null = np.asarray(null, dtype=float)
    null = null[~np.isnan(null)]
    if len(null) > 0:
        out["null"] = bool(abs(point) > float(np.percentile(null, 95)))

    # c) time check: newest 30% of matches
    ordered = sorted(match_ids, key=lambda mid: (per_game_start.get(mid) or 0))
    newest = set(ordered[int(len(ordered) * 0.7):])
    late = []
    for r in records:
        if r["match_id"] in newest:
            late.append(r)
    if len(late) >= 10:
        late_ids, late_arr = build_match_stats(late)
        d_late = float(d_from_totals(late_arr.sum(axis=0)))
        if not np.isnan(d_late):
            same_sign = (d_late > 0) == (point > 0)
            out["time"] = bool(same_sign and abs(d_late) >= D_TIME_MIN)
            out["d_late"] = d_late

    # incremental test (always computed for the audit; required only for outcome_like metrics)
    inc = incremental_d(per_game_metric, per_game_golddiff14, per_game_win, n_draws, seed)
    if inc is not None:
        out["d_inc"] = inc["d_inc"]
        out["d_inc_lo"] = inc["lo"]
        out["d_inc_hi"] = inc["hi"]
    redundant = True
    if inc is not None and inc["lo"] is not None:
        crosses_zero = inc["lo"] <= 0 <= inc["hi"]
        redundant = bool(crosses_zero or abs(inc["d_inc"]) < D.REDUNDANT_D)
    out["redundant"] = redundant
    if redundant:
        out["notes"].append("explained by lead")
    if outcome_like:
        out["inc"] = not redundant
    out["validated"] = bool(out["ci"] and out["null"] and out["time"] and (out["inc"] is not False))
    return out


# ---------------------------------------------------------------------------
# metrics that exist only for my own games (no pooled rows): shuffle test
# ---------------------------------------------------------------------------
OWN_SHUFFLES = 1000
OWN_MIN_N = 30


def own_tier(p, n, same_sign_in_newest):
    """confirmed: p < .05, n >= 30 and the newest 30% agree in sign; likely: p < .10 and n >= 30; else relative."""
    if p is not None and n >= OWN_MIN_N:
        if p < 0.05 and same_sign_in_newest:
            return "confirmed"
        if p < 0.10:
            return "likely"
    return "relative"


def session_delta(sessions):
    """
    sessions = list of lists of wins (0/1) in play order.
    Returns (delta in pp, n games right after a loss): win rate after a loss minus my overall win rate; None if no game
    follows a loss.
    """
    games = 0
    wins = 0
    after_n = 0
    after_w = 0
    for s in sessions:
        for i in range(len(s)):
            games += 1
            wins += s[i]
            if i > 0 and s[i - 1] == 0:
                after_n += 1
                after_w += s[i]
    if after_n == 0 or games == 0:
        return None, 0
    return 100.0 * (after_w / float(after_n) - wins / float(games)), after_n


def champ_delta(roles):
    """roles = {role: [(on_top3 0/1, win)]}.  Win-rate difference in pp (top-3 games minus the others), n per side."""
    on_w = 0
    on_n = 0
    off_w = 0
    off_n = 0
    for role in roles:
        for x, win in roles[role]:
            if x == 1:
                on_n += 1
                on_w += win
            else:
                off_n += 1
                off_w += win
    if on_n == 0 or off_n == 0:
        return None, 0
    return 100.0 * (on_w / float(on_n) - off_w / float(off_n)), min(on_n, off_n)


def validate_own_metric(kind, data, n_shuffles=None, seed=None):
    """
    Validation for metrics that only exist in my own games.
      kind "session": data = list of sessions, each a list of (win, start_ms) in play order.
          delta = win rate after a loss - my overall win rate (pp).  Null: shuffle the game order inside every session
          n_shuffles times (fixed seed); p = share of shuffles with |delta_shuffled| >= |delta|.
      kind "champ": data = {role: [(on_top3, win, start_ms)]}.
          delta = win rate on my top-3 champions - win rate on the others (pp).  Null: shuffle the champion labels
          across my games inside each role.
    Tier: confirmed (p < .05, n >= 30, newest 30% same sign), likely (p < .10, n >= 30), else relative.
    Returns dict(delta, p, n, time, tier).
    """
    if n_shuffles is None:
        n_shuffles = OWN_SHUFFLES
    if seed is None:
        seed = D.RANDOM_SEED
    rng = random.Random(seed)
    out = {"delta": None, "p": None, "n": 0, "time": False, "tier": "relative", "kind": kind}
    if kind == "session":
        sessions = []
        for s in data:
            sessions.append([g[0] for g in s])
        delta, n = session_delta(sessions)
        if delta is None:
            return out
        extreme = 0
        for b in range(n_shuffles):
            shuffled = []
            for s in sessions:
                copy = list(s)
                rng.shuffle(copy)
                shuffled.append(copy)
            d_b, n_b = session_delta(shuffled)
            if d_b is not None and abs(d_b) >= abs(delta) - 1e-12:
                extreme += 1
        ordered = sorted(data, key=lambda s: s[0][1])
        newest = ordered[int(len(ordered) * 0.7):]
        late_delta, late_n = session_delta([[g[0] for g in s] for s in newest])
        same = late_delta is not None and (late_delta > 0) == (delta > 0) and late_delta != 0
    elif kind == "champ":
        roles = {}
        for role in data:
            roles[role] = [(x, win) for (x, win, start) in data[role]]
        delta, n = champ_delta(roles)
        if delta is None:
            return out
        extreme = 0
        for b in range(n_shuffles):
            shuffled = {}
            for role in roles:
                labels = [x for (x, win) in roles[role]]
                rng.shuffle(labels)
                shuffled[role] = [(labels[i], roles[role][i][1]) for i in range(len(labels))]
            d_b, n_b = champ_delta(shuffled)
            if d_b is not None and abs(d_b) >= abs(delta) - 1e-12:
                extreme += 1
        everything = []
        for role in data:
            for x, win, start in data[role]:
                everything.append((start, role, x, win))
        everything.sort()
        newest = everything[int(len(everything) * 0.7):]
        late_roles = {}
        for start, role, x, win in newest:
            late_roles.setdefault(role, []).append((x, win))
        late_delta, late_n = champ_delta(late_roles)
        same = late_delta is not None and (late_delta > 0) == (delta > 0) and late_delta != 0
    else:
        raise ValueError("unknown kind " + kind)
    p = extreme / float(n_shuffles)
    out.update({"delta": delta, "p": p, "n": n, "time": bool(same), "tier": own_tier(p, n, same)})
    return out


# ---------------------------------------------------------------------------
# label gate
# ---------------------------------------------------------------------------
def label_gate(n, z=None, n_min=None, z_gate=None, interval=None, validated=True):
    """
    Returns a confidence string:
      "not_enough"   sample too small
      "leaning"      |z| below the significance gate
      "typical"      interval crosses the pooled mean (only when interval is given)
      "confirmed"    everything passes
    Also returns notes (list of strings) saying which gate failed.
    A failed 'validated' gate does not change confidence; it is reported in notes and
    in the "can_feed_takeaways" flag by the caller.
    """
    if n_min is None:
        n_min = D.MIN_EVENTS
    if z_gate is None:
        z_gate = D.Z_SINGLE
    notes = []
    if n < n_min:
        notes.append("needs at least %d, has %d" % (n_min, n))
        return "not_enough", notes
    if interval is not None:
        lo = interval[0]
        hi = interval[1]
        if lo <= 0 <= hi:
            notes.append("80% interval crosses the pooled mean")
            return "typical", notes
    if z is not None and abs(z) < z_gate:
        notes.append("|z| %.2f is below the gate %.2f" % (abs(z), z_gate))
        return "leaning", notes
    if not validated:
        notes.append("feature is not validated: label is a style label only")
    return "confirmed", notes


# ---------------------------------------------------------------------------
# ratio of sums with a game-level bootstrap (used for shares per death / per objective)
# ---------------------------------------------------------------------------
def ratio_vs_pool(my_pairs, pooled_ratio, n_boot=None, seed=None):
    """
    my_pairs = [(numerator, denominator)] one per game.  ratio = sum(num) / sum(den).
    Resample games with replacement; SE = sd of the resampled ratios; z = (ratio - pooled) / SE.
    Returns dict: ratio, se, z, lo, hi (80% interval), n_games, den_total.
    """
    if n_boot is None:
        n_boot = D.N_BOOTSTRAP
    if seed is None:
        seed = D.RANDOM_SEED
    nums = np.array([p[0] for p in my_pairs], dtype=float)
    dens = np.array([p[1] for p in my_pairs], dtype=float)
    den_total = float(dens.sum())
    if den_total == 0 or len(nums) == 0:
        return {"ratio": None, "se": None, "z": 0.0, "lo": None, "hi": None, "n_games": len(nums), "den_total": den_total}
    ratio = float(nums.sum() / den_total)
    rng = np.random.default_rng(seed)
    draws = []
    for b in range(n_boot):
        pick = rng.integers(0, len(nums), size=len(nums))
        d_sum = dens[pick].sum()
        if d_sum > 0:
            draws.append(float(nums[pick].sum() / d_sum))
    se = float(np.std(draws)) if len(draws) > 1 else 0.0
    z = 0.0
    if se > 0:
        z = (ratio - pooled_ratio) / se
    return {"ratio": ratio, "se": se, "z": z, "lo": float(np.percentile(draws, D.BOOT_LO)),
            "hi": float(np.percentile(draws, D.BOOT_HI)), "n_games": len(nums), "den_total": den_total}


def ratio_vs_expected(triples, n_boot=None, seed=None):
    """
    Role-adjusted version of ratio_vs_pool, for the "All roles" cards.
    triples = [(numerator, denominator, pooled_ratio_for_that_game's_role)], one per game.
    Each game is compared with its own role's pooled ratio:  residual = num - pooled * den.
    Returns dict: ratio (yours), expected (role-weighted pooled), z, lo, hi (80% interval of ratio - expected).
    """
    pairs = []
    num_total = 0.0
    den_total = 0.0
    exp_total = 0.0
    for num, den, pooled in triples:
        pairs.append((num - pooled * den, den))
        num_total += num
        den_total += den
        exp_total += pooled * den
    if den_total == 0:
        return {"ratio": None, "expected": None, "z": 0.0, "lo": None, "hi": None}
    test = ratio_vs_pool(pairs, 0.0, n_boot, seed)
    return {"ratio": num_total / den_total, "expected": exp_total / den_total, "z": test["z"],
            "lo": test["lo"], "hi": test["hi"], "se": test["se"]}
