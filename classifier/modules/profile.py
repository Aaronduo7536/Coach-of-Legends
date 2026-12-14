"""
classifier/modules/profile.py

Module 2: Where you sit.  For each per-role feature, are you clearly better or worse than other players
in that role?  (Sign bug fixed: z is oriented, positive = good, using the hand-written GOOD_DIRECTION.)

  z_f = s_f * (mean_you - mean_pool) / sd_pool
"""

from classifier import cards as C
from classifier import data as data_loader
from classifier import definitions as D
from classifier import stats_toolkit as T
from classifier import validation as V

VERBOSE = False
MODULE = "profile"

# NULL means "nothing happened" for these, so the pool uses 0 instead of dropping the row
ZERO_FILL = set(["deaths_enemy_side_14", "objective_costing_deaths_14", "gank_deaths_14",
                 "roam_takedowns_14", "early_takedowns_14", "plates_14", "tp_impact_14"])


def say(text):
    if VERBOSE:
        print("[profile] " + text)


def profile_label(z, lo, hi):
    """
    Pure rule (unit tested).  z = oriented point z, lo/hi = oriented 80% interval.
    Returns "strength", "weakness", "leaning" or "typical".
    """
    if z >= D.PROFILE_Z_CUTOFF and lo > 0:
        return "strength"
    if z <= -D.PROFILE_Z_CUTOFF and hi < 0:
        return "weakness"
    if abs(z) >= D.PROFILE_Z_CUTOFF:
        return "leaning"
    return "typical"


def feature_value(row, feature, role):
    """The value of a feature for one player-game, or None."""
    if feature in D.LEAD_ALIASES:
        if D.LEAD_FEATURE[role] != feature:
            return None
        return row.get("lead_primary")
    value = row.get(feature)
    if value is None and feature in ZERO_FILL:
        return 0.0
    return value


def percentile_of(value, pool):
    below = 0
    for v in pool:
        if v < value:
            below += 1
    return 100.0 * below / len(pool)


def features_for_role(role, status):
    names = []
    for (r, feature) in status:
        if r != role:
            continue
        if feature in D.GOOD_DIRECTION and feature not in names:
            if feature in D.LEAD_ALIASES and D.LEAD_FEATURE[role] != feature:
                continue
            names.append(feature)
    return names


def card_name(feature, kind):
    key = (feature, kind)
    if key in D.FEATURE_CARD_NAME:
        return D.FEATURE_CARD_NAME[key]
    return feature


def build_cards(game_rows, status):
    cards = []
    my_games = {}
    for r in game_rows:
        if r["is_me"] == 1:
            my_games[r["team_position"]] = my_games.get(r["team_position"], 0) + 1

    for role in D.ROLES:
        n_games = my_games.get(role, 0)
        mine_rows = [r for r in game_rows if r["is_me"] == 1 and r["team_position"] == role]
        pool_rows = [r for r in game_rows if r["is_me"] == 0 and r["team_position"] == role]
        if n_games == 0:
            continue
        if n_games < D.MIN_GAMES:
            say("%s: only %d games, one 'not enough games' card" % (role, n_games))
            cards.append({
                "module": MODULE, "role": role, "label": "Not enough games", "confidence": "not_enough",
                "headline": "You have %d %s games; %d are needed to compare you with other players."
                            % (n_games, D.ROLE_LABEL[role], D.MIN_GAMES),
                "key_stat": {"name": "Games", "value": n_games, "unit": ""},
                "table": {"columns": ["Feature", "You", "Pooled", "Percentile", "z (+ is good)", "Result"], "rows": []},
                "why": ["Per-role comparisons need at least %d of your games in the role." % D.MIN_GAMES],
                "math": [], "caveats": ["Counts only until the sample grows."],
                "takeaway_inputs": None,
            })
            continue

        table_rows = []
        pending = []
        for feature in features_for_role(role, status):
            mine = []
            for r in mine_rows:
                v = feature_value(r, feature, role)
                if v is not None:
                    mine.append(float(v))
            pool = []
            for r in pool_rows:
                v = feature_value(r, feature, role)
                if v is not None:
                    pool.append(float(v))
            if len(mine) < D.MIN_GAMES or len(pool) < 30:
                say("%s %s: skipped (%d mine, %d pool)" % (role, feature, len(mine), len(pool)))
                continue
            direction = D.GOOD_DIRECTION[feature]
            boot = T.bootstrap_position(mine, pool, direction)
            kind = profile_label(boot["z"], boot["lo"], boot["hi"])
            pct = percentile_of(boot["my_mean"], pool)
            st = status[(role, feature)]
            say("%s %s: you %.2f pool %.2f z %+.2f [%+.2f, %+.2f] p_bad %.2f -> %s"
                % (role, feature, boot["my_mean"], boot["pool_mean"], boot["z"], boot["lo"], boot["hi"],
                   boot["p_bad"], kind))
            table_rows.append([feature, round(boot["my_mean"], 2), round(boot["pool_mean"], 2), round(pct),
                               round(boot["z"], 2), kind.capitalize()])
            pending.append((feature, kind, boot, pct, st, len(mine)))

        columns = ["Feature", "You", "Pooled", "Percentile", "z (+ is good)", "Result"]
        for feature, kind, boot, pct, st, n_mine in pending:
            if kind == "typical":
                continue          # typical = no card
            side = "strength" if boot["z"] > 0 else "weakness"
            name = card_name(feature, side)
            is_style = feature in D.STYLE_FEATURES
            if is_style:
                name = name + " (style)"
            if kind == "leaning":
                confidence = "leaning"
            else:
                confidence = "confirmed"
            unit = D.FEATURE_UNIT.get(feature, feature)
            why = [
                "Your average is %.1f %s; other %s players average %.1f." % (boot["my_mean"], unit, D.ROLE_LABEL[role], boot["pool_mean"]),
                "That puts you at about the %d%s percentile of %s players." % (round(pct), ordinal(round(pct)), D.ROLE_LABEL[role]),
                "Oriented z = %+.2f (positive is good for this stat); 80%% interval %+.2f to %+.2f."
                % (boot["z"], boot["lo"], boot["hi"]),
            ]
            if kind == "leaning":
                why.append("The 80% interval crosses the pooled average, so this is a lean, not a finding.")
            if not st["validated"]:
                why.append("This stat is not validated as a driver of winning yet, so it is descriptive only.")
            if is_style:
                why.append("Style trait: it describes how you play, not whether it helps you win.")
            caveats = ["Based on %d of your %s games against %d games from other players in the role."
                       % (n_mine, D.ROLE_LABEL[role], len(pool_rows)),
                       "Comparison is descriptive, not causal."]
            if feature == "gank_deaths_14":
                caveats.append(V.GANK_NOTE)
            if not st["validated"] and st["reasons"]:
                caveats.append("Not validated: " + "; ".join(st["reasons"]) + ".")
            cards.append({
                "module": MODULE, "role": role, "label": name, "confidence": confidence,
                "headline": headline_for(feature, side, boot, role),
                "key_stat": {"name": "z", "value": round(boot["z"], 2), "unit": ""},
                "table": {"columns": columns, "rows": table_rows},
                "why": why,
                "math": ["z_f = s_f \\cdot \\frac{\\mu_{you} - \\mu_{pool}}{\\sigma_{pool}}",
                         "\\text{80\\% interval: 10th and 90th percentile of } z_f \\text{ over 1,000 bootstrap resamples of your games}"],
                "caveats": caveats,
                "takeaway_inputs": {
                    "feature": feature, "role": role, "z_oriented": boot["z"],
                    "importance_d": abs(st["d"]) if st["d"] is not None else 0.0,
                    "p_bad": boot["p_bad"], "validated": bool(st["validated"]),
                    "controllable": feature in D.HABIT_FEATURES,
                    "role_games": my_games.get(role, 0),
                    "is_style_trait": is_style,
                    "my_value": boot["my_mean"], "pool_value": boot["pool_mean"], "percentile": pct,
                    "n": n_mine, "confidence": confidence,
                    "kappa": kappa_for(feature),
                },
            })
        if not pending:
            say("%s: no features compared" % role)
    return cards


def all_roles_cards(game_rows, status):
    """
    General cards: each game's value is turned into a role-adjusted oriented z
    ((value - role pool mean) / role pool sd, times the good direction), then compared with the same z for other players.
    """
    names = []
    for (role, feature) in status:
        if feature in D.GOOD_DIRECTION and feature not in names and feature != "duel_score_shrunk_14":
            names.append(feature)
    # lead features: one generic entry per role's own lead column
    table_rows = []
    pending = []
    for feature in names:
        mine_z = []
        pool_z = []
        roles_used = []
        for role in D.ROLES:
            if (role, feature) not in status:
                continue
            if feature in D.LEAD_ALIASES and D.LEAD_FEATURE[role] != feature:
                continue
            pool = []
            for r in game_rows:
                if r["is_me"] == 0 and r["team_position"] == role:
                    v = feature_value(r, feature, role)
                    if v is not None:
                        pool.append(float(v))
            if len(pool) < 30:
                continue
            mean = sum(pool) / len(pool)
            var = sum((v - mean) ** 2 for v in pool) / len(pool)
            sd = var ** 0.5
            if sd == 0:
                continue
            direction = D.GOOD_DIRECTION[feature]
            for r in game_rows:
                if r["team_position"] != role:
                    continue
                v = feature_value(r, feature, role)
                if v is None:
                    continue
                z = direction * (float(v) - mean) / sd
                if r["is_me"] == 1:
                    mine_z.append(z)
                else:
                    pool_z.append(z)
            roles_used.append(D.ROLE_LABEL[role])
        if len(mine_z) < D.MIN_GAMES or len(roles_used) < 2:
            continue          # a stat measured in one role only belongs on that role's cards
        boot = T.bootstrap_position(mine_z, pool_z, 1)
        kind = profile_label(boot["z"], boot["lo"], boot["hi"])
        say("ALL %s: z %+.2f [%+.2f, %+.2f] over %s -> %s" % (feature, boot["z"], boot["lo"], boot["hi"], roles_used, kind))
        table_rows.append([feature, len(mine_z), ", ".join(roles_used), round(boot["z"], 2),
                           "%+.2f to %+.2f" % (boot["lo"], boot["hi"]), kind.capitalize()])
        pending.append((feature, kind, boot, roles_used))
    columns = ["Feature", "Your games", "Roles", "z (+ is good)", "80% interval", "Result"]
    cards = []
    for feature, kind, boot, roles_used in pending:
        if kind == "typical":
            continue
        side = "strength" if boot["z"] > 0 else "weakness"
        name = card_name(feature, side)
        if feature in D.STYLE_FEATURES:
            name = name + " (style)"
        unit = D.FEATURE_UNIT.get(feature, feature)
        why = ["Across %s, you are %.2f standard deviations %s the typical player in the same role on %s."
               % (", ".join(roles_used), abs(boot["z"]), "better than" if boot["z"] > 0 else "worse than", unit),
               "80%% interval %+.2f to %+.2f." % (boot["lo"], boot["hi"])]
        if kind == "leaning":
            why.append("The interval crosses zero, so this is a lean, not a finding.")
        cards.append(C.make_card(
            MODULE, "ALL", name, "leaning" if kind == "leaning" else "confirmed",
            "Role-adjusted: you are %s most players on %s." % ("ahead of" if boot["z"] > 0 else "behind", unit),
            "z", round(boot["z"], 2), "", columns, table_rows, why,
            ["z_{game} = s_f \\cdot \\frac{x - \\mu_{role}}{\\sigma_{role}}, \\quad \\text{then your mean of } z_{game} \\text{ vs other players}"],
            ["Each game is compared with the same role's players, then all your games are combined.",
             "Pick a role to see raw numbers (CS, deaths) instead of standardized scores."]))
    if len(cards) == 0 and len(table_rows) > 0:
        cards.append(C.make_card(
            MODULE, "ALL", "Typical profile", "confirmed",
            "Nothing stands out: no stat is clearly better or worse than other players in the same roles.",
            "Stats", len(table_rows), "", columns, table_rows,
            ["No stat's 80% interval is clear of zero by at least half a standard deviation."], [],
            ["Pick a role for the role-specific comparison."]))
    return cards


def kappa_for(feature):
    if feature in D.HABIT_FEATURES:
        return D.KAPPA_HABIT
    if feature in D.OUTCOME_FEATURES:
        return D.KAPPA_OUTCOME
    return D.KAPPA_MODULE


def ordinal(n):
    if 10 <= n % 100 <= 20:
        return "th"
    last = n % 10
    if last == 1:
        return "st"
    if last == 2:
        return "nd"
    if last == 3:
        return "rd"
    return "th"


def headline_for(feature, side, boot, role):
    unit = D.FEATURE_UNIT.get(feature, feature)
    if side == "strength":
        return "You are better than most %s players on %s (%.1f vs %.1f)." % (
            D.ROLE_LABEL[role], unit, boot["my_mean"], boot["pool_mean"])
    return "You are behind most %s players on %s (%.1f vs %.1f)." % (
        D.ROLE_LABEL[role], unit, boot["my_mean"], boot["pool_mean"])


def run(role=None, db=None, game_rows=None, status=None, **kwargs):
    own = db is None
    if own:
        db = data_loader.open_db()
    if game_rows is None:
        game_rows = data_loader.load_game_rows(db)
    if status is None:
        status = V.load_feature_status()
    cards = all_roles_cards(game_rows, status) + build_cards(game_rows, status)
    if own:
        db.close()
    if role is not None:
        cards = [c for c in cards if c["role"] == role]
    return cards
