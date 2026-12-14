"""
classifier/validation.py

Pipeline fixes 1-5 and 7 from the spec, applied on top of the tables analyze_features.py already wrote.
(analyze_features.py itself is not changed, so data/features.db never needs a rebuild for these.)

A (role, feature) is "validated" only when ALL of these hold:
  - it is a minute-14 window feature (fix 5: whole-game features never feed Takeaways)
  - the original report claim is 1 (stable, d flagged, permutation test passed)       [steps 2, 5, 6]
  - time check passes: time model AUC >= time baseline AUC                              [fix 3]
  - model AUC > baseline AUC                                                            [fix 4]
  - sign of univariate d matches the hand-written good direction                        [fix 1]
"""

import sqlite3

from classifier import definitions as D

VERBOSE = False


def say(text):
    if VERBOSE:
        print("[validation] " + text)


def open_features_db():
    return sqlite3.connect(D.FEATURES_DB)


def evaluate_model_checks(summary_row):
    """summary_row = dict with base_auc, model_auc, time_base_auc, time_model_auc, perm_pass."""
    checks = {}
    time_base = summary_row.get("time_base_auc")
    time_model = summary_row.get("time_model_auc")
    if time_base is None or time_model is None:
        checks["time_check_pass"] = False
    else:
        checks["time_check_pass"] = time_model >= time_base
    checks["beats_baseline"] = summary_row["model_auc"] > summary_row["base_auc"]
    checks["perm_pass"] = bool(summary_row.get("perm_pass"))
    return checks


def direction_ok(feature, d):
    """Fix 1: only score features where the good direction matches the sign of univariate d."""
    if feature not in D.GOOD_DIRECTION:
        return False
    if d is None:
        return False
    direction = D.GOOD_DIRECTION[feature]
    if direction > 0 and d > 0:
        return True
    if direction < 0 and d < 0:
        return True
    return False


def decide_validated(claim, model_checks, d, feature):
    """Pure function (unit tested). Returns (validated, list_of_reasons_it_failed)."""
    reasons = []
    if not claim:
        reasons.append("failed the original stability / effect-size / permutation steps")
    if not model_checks["time_check_pass"]:
        reasons.append("model does not beat the time baseline")
    if not model_checks["beats_baseline"]:
        reasons.append("model AUC is not above baseline AUC")
    if not model_checks["perm_pass"]:
        reasons.append("model does not beat the permutation null")
    if not direction_ok(feature, d):
        reasons.append("univariate effect does not match the good direction")
    return (len(reasons) == 0, reasons)


def load_feature_status(db=None):
    """
    Returns dict {(role, feature): {d, d_lo, d_hi, validated, reasons, style}}
    Only minute-14 window features appear here (fix 5).
    """
    own = False
    if db is None:
        db = open_features_db()
        own = True
    db.row_factory = sqlite3.Row

    summaries = {}
    for r in db.execute("SELECT * FROM model_summary WHERE variant = 'window14'"):
        summaries[r["role"]] = dict(r)

    claims = {}
    for r in db.execute("SELECT role, feature, claim FROM model_coefs WHERE variant = 'window14'"):
        claims[(r["role"], r["feature"])] = r["claim"]

    status = {}
    for r in db.execute("SELECT role, feature, d, d_lo, d_hi FROM effect_sizes WHERE window = '14'"):
        role = r["role"]
        feature = r["feature"]
        if role not in summaries:
            continue
        checks = evaluate_model_checks(summaries[role])
        claim = claims.get((role, feature), 0)
        validated, reasons = decide_validated(claim, checks, r["d"], feature)
        if feature in D.STYLE_FEATURES:
            validated = False
            reasons.append("style trait")
        status[(role, feature)] = {
            "d": r["d"], "d_lo": r["d_lo"], "d_hi": r["d_hi"],
            "validated": validated, "reasons": reasons, "checks": checks,
            "style": feature in D.STYLE_FEATURES,
        }
        say("%s %s validated=%s %s" % (role, feature, validated, "; ".join(reasons)))
    if own:
        db.close()
    return status


def load_lead_model(db=None):
    """
    {(role, habit): coef_std} of habit -> 14-minute lead (standardised).
    Fix 7: gank_deaths_14 is positive here only because the model also holds total deaths
    fixed, so a gank death costs less lead than a solo death. GANK_NOTE carries that text.
    """
    own = False
    if db is None:
        db = open_features_db()
        own = True
    out = {}
    for role, feature, coef in db.execute("SELECT role, feature, coef_std FROM lead_model"):
        out[(role, feature)] = coef
    if own:
        db.close()
    return out


GANK_NOTE = ("Compared with a solo death, a gank death costs less lead once total deaths are held fixed. "
             "A positive coefficient here does not mean gank deaths help you.")
