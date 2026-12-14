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
