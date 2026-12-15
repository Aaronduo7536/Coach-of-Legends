"""
classifier/general.py

Cross-role ("general") z math for Takeaways, plus the full list of role-level candidates.

One general feature = the per-role columns it uses (GENERAL_FEATURES).  For every one of my games g in role r:

    z_g = s_f * (x_g - pooled_mean[r][f]) / pooled_sd[r][f]        (pooled = other players in the same role)

    z_bar    = mean of z_g over all my games (each game counts once)
    z_bar_r  = mean of z_g over my games in role r
    agree    = (# roles with n_r >= 10 where sign(z_bar_r) == sign(z_bar)) / (# roles with n_r >= 10)
    general  = agree >= 0.67
    d_gen    = sum_r n_r * |d_r| / sum_r n_r          (d_r = Cohen's d, wins vs losses, in role r)
    delta_wr = 25 * d_gen * z_bar                      (percentage points)
    conf     = stats_toolkit.bootstrap_conf: share of 1000 draws (MATCHES resampled, one z per match) with the same sign as z_bar

Plain loops on purpose, so every number can be checked by hand.
"""

import numpy as np

from classifier import definitions as D
from classifier import stats_toolkit as T
from classifier.modules import profile as P

VERBOSE = False
SKIPPED = []               # audit: role features dropped before they became candidates

MIN_ROLE_N = 10            # a role needs this many games to vote on agreement
AGREE_CUTOFF = 0.67
EXCEPTION_Z = 0.5          # opposite-sign role must be at least this far from zero to be called an exception
MIN_POOL = 30              # same pool minimum the profile module uses

# general feature -> {role: column}
GENERAL_FEATURES = {
    "early_farm": {"TOP": "cs_10", "MIDDLE": "cs_10", "BOTTOM": "cs_10", "JUNGLE": "jg_cs_10"},     # no Support
    "early_deaths": {"TOP": "early_deaths_14", "JUNGLE": "early_deaths_14", "MIDDLE": "early_deaths_14",
                     "BOTTOM": "early_deaths_14", "UTILITY": "early_deaths_14"},
    "lead_14": {"TOP": "lane_lead_14", "MIDDLE": "lane_lead_14", "BOTTOM": "bot_lead_14",
                "UTILITY": "bot_lead_14", "JUNGLE": "jg_gold_diff_14"},
    "early_takedowns": {"TOP": "early_takedowns_14", "JUNGLE": "early_takedowns_14", "MIDDLE": "early_takedowns_14",
                        "BOTTOM": "early_takedowns_14", "UTILITY": "early_takedowns_14"},
}
# one general feature per pooled per-game metric (same name as the metric unless listed above)
for _metric in D.METRIC_INFO:
    if D.METRIC_INFO[_metric]["pooled"]:
        GENERAL_FEATURES[D.METRIC_INFO[_metric]["general"]] = dict((_r, _metric) for _r in D.ROLES)

# Style trait: shown on cards, never a pro or con.
DISPLAY_ONLY = {"vision": {"TOP": "wards_placed_14", "JUNGLE": "wards_placed_14", "MIDDLE": "wards_placed_14",
                           "BOTTOM": "wards_placed_14", "UTILITY": "wards_placed_14"}}

# general feature name -> module it belongs to (default "general")
GENERAL_MODULE = {}
for _name in GENERAL_FEATURES:
    GENERAL_MODULE[_name] = D.module_of(GENERAL_FEATURES[_name]["TOP"], "general")


def say(text):
    if VERBOSE:
        print("[general] " + text)


def general_name_for_column(column):
    """Which general feature does a per-role column belong to?  None if it is role-only (plates, roams, ...)."""
    for name in GENERAL_FEATURES:
        for role in GENERAL_FEATURES[name]:
            if GENERAL_FEATURES[name][role] == column:
                return name
    return None


def sign_of(x):
    if x > 0:
        return 1
    if x < 0:
        return -1
    return 0


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def split_rows(game_rows):
    """{role: {"me": [rows], "pool": [rows]}}"""
    by_role = {}
    for r in game_rows:
        role = r["team_position"]
        if role not in D.ROLES:
            continue
        if role not in by_role:
            by_role[role] = {"me": [], "pool": []}
        if r["is_me"] == 1:
            by_role[role]["me"].append(r)
        else:
            by_role[role]["pool"].append(r)
    return by_role


def display_value(rows, info):
    """
    Number shown in text for metrics whose display is pooled over events instead of the mean of per-game values:
    sum(num) / sum(den) + offset over the rows that have the metric.  None when the metric has no 'display' rule.
    """
    rule = info.get("display")
    if rule is None:
        return None
    num = 0.0
    den = 0.0
    for r in rows:
        if r.get(rule["num"]) is None or r.get(rule["den"]) is None:
            continue
        num += r[rule["num"]]
        den += r[rule["den"]]
    if den == 0:
        return None
    return num / den + rule["offset"]


def column_games(rows, column, role):
    """[(match_id, value, win)] for every row that has the column."""
    out = []
    for r in rows:
        v = P.feature_value(r, column, role)
        if v is None:
            continue
        out.append((r["match_id"], float(v), r.get("win")))
    return out


def column_values(rows, column, role):
    """[(value, win)] for every row that has the column."""
    out = []
    for match_id, value, win in column_games(rows, column, role):
        out.append((value, win))
    return out


def mean_sd(values):
    n = len(values)
    if n == 0:
        return 0.0, 0.0
    total = 0.0
    for v in values:
        total += v
    mean = total / n
    var = 0.0
    for v in values:
        var += (v - mean) ** 2
    return mean, (var / n) ** 0.5


def cohens_d(pairs):
    """Wins vs losses, pooled sd.  pairs = [(value, win)].  None if either side has fewer than 2 games."""
    wins = []
    losses = []
    for value, win in pairs:
        if win == 1:
            wins.append(value)
        elif win == 0:
            losses.append(value)
    if len(wins) < 2 or len(losses) < 2:
        return None
    mw, _ = mean_sd(wins)
    ml, _ = mean_sd(losses)
    ssw = 0.0
    for v in wins:
        ssw += (v - mw) ** 2
    ssl = 0.0
    for v in losses:
        ssl += (v - ml) ** 2
    pooled_var = (ssw + ssl) / (len(wins) + len(losses) - 2)
    if pooled_var <= 0:
        return None
    return (mw - ml) / (pooled_var ** 0.5)


def role_d(status, role, column, my_pairs):
    """|d| for a role: the stored effect size, or computed from my games if missing."""
    st = status.get((role, column))
    if st is not None and st.get("d") is not None:
        return abs(st["d"])
    d = cohens_d(my_pairs)
    if d is None:
        return None
    return abs(d)


# ---------------------------------------------------------------------------
# Step 1: general feature across roles
# ---------------------------------------------------------------------------
def general_feature(name, role_columns, by_role, status):
    """Returns a dict for one general feature, or None when there is not enough data."""
    per_role = {}
    z_by_role = {}
    z_by_match = {}              # one z per match (my game): the unit the confidence bootstrap resamples
    for role in D.ROLES:
        column = role_columns.get(role)
        if column is None or role not in by_role:
            continue
        pool_pairs = column_values(by_role[role]["pool"], column, role)
        my_games = column_games(by_role[role]["me"], column, role)
        my_pairs = []
        for match_id, value, win in my_games:
            my_pairs.append((value, win))
        if len(pool_pairs) < MIN_POOL or len(my_pairs) == 0:
            say("%s %s: skipped (%d mine, %d pool)" % (name, role, len(my_pairs), len(pool_pairs)))
            continue
        pool_values = []
        for value, win in pool_pairs:
            pool_values.append(value)
        pool_mean, pool_sd = mean_sd(pool_values)
        if pool_sd == 0:
            say("%s %s: skipped (pool sd is 0)" % (name, role))
            continue
        s_f = D.GOOD_DIRECTION[column]
        zs = []
        my_total = 0.0
        for match_id, value, win in my_games:
            z_game = s_f * (value - pool_mean) / pool_sd
            zs.append(z_game)
            z_by_match[match_id] = z_game
            my_total += value
        z_role = sum_list(zs) / len(zs)
        d_r = role_d(status, role, column, my_pairs)
        st = status.get((role, column))
        shown_mine = display_value(by_role[role]["me"], D.METRIC_INFO.get(column, {}))
        shown_pool = display_value(by_role[role]["pool"], D.METRIC_INFO.get(column, {}))
        if shown_mine is not None and shown_pool is not None:
            my_total = shown_mine * len(zs)          # per_role "my_value" is my_total / games
            pool_mean = shown_pool
        n_events = None
        events_column = D.METRIC_INFO.get(column, {}).get("events")
        if events_column is not None:
            n_events = 0
            for r in by_role[role]["me"]:
                if r.get(events_column) is not None:
                    n_events += r[events_column]
        per_role[role] = {
            "n": len(zs), "z": z_role, "d": d_r, "column": column, "n_events": n_events,
            "validated": bool(st["validated"]) if st is not None else False,
            "redundant": bool(st.get("redundant", False)) if st is not None else False,
            "my_value": my_total / len(zs), "pool_value": pool_mean,
        }
        z_by_role[role] = zs
    total_n = 0
    for role in per_role:
        total_n += per_role[role]["n"]
    if total_n < D.MIN_GAMES:
        say("%s: only %d games, skipped" % (name, total_n))
        return None

    # general z: each game counts once
    z_sum = 0.0
    for role in z_by_role:
        z_sum += sum_list(z_by_role[role])
    z_bar = z_sum / total_n

    # agreement over roles that have enough games
    voters = 0
    agreeing = 0
    for role in per_role:
        if per_role[role]["n"] < MIN_ROLE_N:
            continue
        voters += 1
        if sign_of(per_role[role]["z"]) == sign_of(z_bar):
            agreeing += 1
    agree = 0.0
    if voters > 0:
        agree = agreeing / float(voters)
    is_general = voters > 0 and agree >= AGREE_CUTOFF

    # effect size weighted by games
    d_num = 0.0
    d_den = 0.0
    for role in per_role:
        if per_role[role]["d"] is None:
            continue
        d_num += per_role[role]["n"] * per_role[role]["d"]
        d_den += per_role[role]["n"]
    d_gen = 0.0
    if d_den > 0:
        d_gen = d_num / d_den
    delta_wr = 25.0 * d_gen * z_bar

    conf = T.bootstrap_conf(z_by_match, D.N_BOOTSTRAP)

    # validated: at least half of the games sit in roles where the stat is validated
    valid_n = 0
    for role in per_role:
        if per_role[role]["validated"]:
            valid_n += per_role[role]["n"]
    validated = valid_n * 2 >= total_n
    red_n = 0
    for role in per_role:
        if per_role[role]["redundant"]:
            red_n += per_role[role]["n"]
    redundant = red_n * 2 >= total_n          # most of my games sit in roles where the metric is explained by the lead

    # exceptions: a role that clearly goes the other way
    exceptions = []
    if is_general:
        for role in D.ROLES:
            if role not in per_role:
                continue
            r = per_role[role]
            if r["n"] >= MIN_ROLE_N and sign_of(r["z"]) != sign_of(z_bar) and abs(r["z"]) >= EXCEPTION_Z:
                exceptions.append(role)

    # raw numbers in game units, weighted by how many games I played in each role
    my_value = 0.0
    pool_value = 0.0
    for role in per_role:
        my_value += per_role[role]["n"] * per_role[role]["my_value"]
        pool_value += per_role[role]["n"] * per_role[role]["pool_value"]
    my_value = my_value / total_n
    pool_value = pool_value / total_n

    breakdown = []
    for role in D.ROLES:
        if role in per_role:
            entry = {"role": role, "n": per_role[role]["n"], "z": per_role[role]["z"]}
            if per_role[role]["n_events"] is not None:
                entry["n_events"] = per_role[role]["n_events"]
                entry["events_name"] = D.METRIC_INFO[per_role[role]["column"]]["events_name"]
            breakdown.append(entry)
    some_column = per_role[list(per_role)[0]]["column"]
    info = D.METRIC_INFO.get(some_column)
    kappa = None
    blocked = None
    if info is not None:
        kappa = info["kappa"]
        if info["outcome_like"] and validated:
            kappa = D.KAPPA_HABIT
        if info["contains_outcome"]:
            blocked = "outcome_in_metric"
    say("%s: z per role %s | z_bar %+.2f agree %d/%d -> %s | d_gen %.2f delta_wr %+.1f conf %.2f validated %s%s"
        % (name, format_roles(per_role), z_bar, agreeing, voters, "GENERAL" if is_general else "not general",
           d_gen, delta_wr, conf, validated,
           (" | exceptions: " + ", ".join(exceptions)) if exceptions else ""))
    return {
        "kind": "general", "module": GENERAL_MODULE.get(name, "general"), "feature": name, "role": None, "z": z_bar,
        "agree": agree, "agree_text": "%d/%d" % (agreeing, voters), "is_general": is_general, "d_gen": d_gen,
        "d_source": "general.role_d: pooled status d, weighted by my games per role", "conf_method": "match_bootstrap",
        "kappa": kappa, "blocked": blocked, "redundant": redundant,
        "delta_wr": delta_wr, "conf": conf, "validated": validated, "n": total_n, "per_role": per_role,
        "role_breakdown": breakdown, "exceptions": exceptions, "my_value": my_value, "pool_value": pool_value,
    }


def sum_list(values):
    total = 0.0
    for v in values:
        total += v
    return total


def format_roles(per_role):
    parts = []
    for role in D.ROLES:
        if role in per_role:
            parts.append("%s %+.2f (n=%d)" % (D.ROLE_LABEL[role], per_role[role]["z"], per_role[role]["n"]))
    return ", ".join(parts)


def all_general(game_rows, status):
    """Every general feature that has data, plus relative z (z minus the mean z of all of them)."""
    by_role = split_rows(game_rows)
    out = []
    for name in GENERAL_FEATURES:
        result = general_feature(name, GENERAL_FEATURES[name], by_role, status)
        if result is not None:
            out.append(result)
    for name in DISPLAY_ONLY:
        say("%s: style trait, display only (never a pro or con)" % name)
    return out


def add_relative_z(general_items):
    """z_rel_f = z_bar_f - mean(z_bar over all general features).  Works for any list of items with 'z'."""
    values = []
    for item in general_items:
        if item.get("z") is not None:
            values.append(item["z"])
    if len(values) == 0:
        return 0.0
    average = sum_list(values) / len(values)
    for item in general_items:
        if item.get("z") is None:
            item["z_rel"] = None
        else:
            item["z_rel"] = item["z"] - average
    return average


# ---------------------------------------------------------------------------
# Step 2: every role-level candidate (typical ones too, the tiers need them)
# ---------------------------------------------------------------------------
def role_candidates(game_rows, status):
    """
    One item per (role, feature) where I have >= MIN_GAMES games and the pool has >= MIN_POOL.
    Same fields the profile cards hand to Takeaways, so the scoring code treats them the same.
    """
    by_role = split_rows(game_rows)
    items = []
    del SKIPPED[:]
    for role in D.ROLES:
        if role not in by_role:
            continue
        if len(by_role[role]["me"]) < D.MIN_GAMES:
            continue
        for feature in P.features_for_role(role, status):
            if feature in D.STYLE_FEATURES:
                SKIPPED.append({"feature": feature, "role": role, "reason": "style"})
                continue
            if D.is_deduped(feature):
                SKIPPED.append({"feature": feature, "role": role, "reason": "dedup_profile"})
                continue          # another module covers this feature (shared check)
            mine = []
            z_by_match = {}
            n_events = None
            events_column = D.METRIC_INFO.get(feature, {}).get("events")
            for match_id, value, win in column_games(by_role[role]["me"], feature, role):
                mine.append(value)
            pool = []
            for value, win in column_values(by_role[role]["pool"], feature, role):
                pool.append(value)
            if len(mine) < D.MIN_GAMES or len(pool) < MIN_POOL:
                continue
            boot = T.bootstrap_position(mine, pool, D.GOOD_DIRECTION[feature])
            for match_id, value, win in column_games(by_role[role]["me"], feature, role):
                if boot["pool_sd"] > 0:
                    z_by_match[match_id] = D.GOOD_DIRECTION[feature] * (value - boot["pool_mean"]) / boot["pool_sd"]
                else:
                    z_by_match[match_id] = 0.0
            st = status[(role, feature)]
            percentile = P.percentile_of(boot["my_mean"], pool)
            shown_mine = display_value(by_role[role]["me"], D.METRIC_INFO.get(feature, {}))
            shown_pool = display_value(by_role[role]["pool"], D.METRIC_INFO.get(feature, {}))
            if shown_mine is not None and shown_pool is not None:
                boot["my_mean"] = shown_mine         # shown number is pooled over all events, not a mean of games
                boot["pool_mean"] = shown_pool
            if events_column is not None:
                n_events = 0
                for r in by_role[role]["me"]:
                    if r.get(feature) is not None and r.get(events_column) is not None:
                        n_events += r[events_column]
            if boot["z"] > 0:
                side = "strength"
            else:
                side = "weakness"
            d_value = 0.0
            if st["d"] is not None:
                d_value = abs(st["d"])
            item = {
                "kind": "role", "module": D.module_of(feature, "profile"), "feature": feature, "role": role,
                "card_label": P.card_name(feature, side), "confidence": "confirmed",
                "z_oriented": boot["z"], "importance_d": d_value, "p_bad": boot["p_bad"],
                "validated": bool(st["validated"]), "role_games": len(by_role[role]["me"]),
                "is_style_trait": False, "my_value": boot["my_mean"], "pool_value": boot["pool_mean"],
                "percentile": percentile, "n": len(mine),
                "kappa": st.get("kappa", P.kappa_for(feature)),
                "n_events": n_events, "val": st.get("val"), "redundant": bool(st.get("redundant", False)),
                "events_name": D.METRIC_INFO.get(feature, {}).get("events_name"),
                "blocked": "outcome_in_metric" if D.METRIC_INFO.get(feature, {}).get("contains_outcome") else None,
                "conf_value": T.bootstrap_conf(z_by_match, D.N_BOOTSTRAP), "conf_method": "match_bootstrap",
                "d_source": st.get("d_source", "status.d: pooled effect_sizes (profile feature)"),
            }
            items.append(item)
            say("candidate %s %s: z %+.2f p_bad %.2f n %d" % (role, feature, boot["z"], boot["p_bad"], len(mine)))
    return items
