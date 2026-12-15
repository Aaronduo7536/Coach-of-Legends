"""
classifier/cards.py   One place that builds the card JSON, so every module returns the same shape.
"""


def make_card(module, role, label, confidence, headline, key_name, key_value, key_unit,
              columns, rows, why, math, caveats, takeaway_inputs=None, extra_inputs=None, bars=None):
    card = {
        "module": module, "role": role, "label": label, "confidence": confidence,
        "headline": headline,
        "key_stat": {"name": key_name, "value": key_value, "unit": key_unit},
        "table": {"columns": columns, "rows": rows},
        "why": why, "math": math, "caveats": caveats,
        "takeaway_inputs": takeaway_inputs,
    }
    if extra_inputs:
        card["takeaway_inputs_extra"] = extra_inputs
    if bars:
        card["bars"] = bars        # [{"title": str, "segments": [{"name": str, "value": number}]}]
    return card


def r(value, digits=1):
    """Round for tables; None stays None."""
    if value is None:
        return None
    return round(value, digits)


def not_enough_card(module, role, message, columns=None):
    return make_card(module, role, "Not enough games", "not_enough", message, "Games", 0, "",
                     columns or ["Note"], [], [message], [], ["Counts only until the sample grows."])


def direct_inputs(feature, role, delta_wr_pp, p_bad, role_games, n, confidence, my_value=None, pool_value=None, kappa=0.6, validated=True):
    """Takeaway inputs for module stats that are already in win-rate points."""
    return {
        "feature": feature, "role": role, "delta_wr_direct": delta_wr_pp, "z_oriented": 1.0,
        "importance_d": 0.0, "p_bad": p_bad, "validated": validated, "controllable": True,
        "role_games": role_games, "kappa": kappa, "is_style_trait": False,
        "my_value": my_value, "pool_value": pool_value, "percentile": None, "n": n, "confidence": confidence,
        "conf_method": "placeholder", "d_source": "direct_pp: win-rate points measured directly (z hard-coded to 1.0)",
    }
