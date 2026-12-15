"""
classifier/metrics.py

One place that turns every module's per-game metric into data Takeaways can use.

Each module in PER_GAME_MODULES exposes per_game_metrics(game_rows, db) -> {metric: {(match_id, pid): value}}.
attach_all() then, for every metric in definitions.METRIC_INFO:

  1. adds it as a column on every player-game row (None when the player has no value that game),
  2. pooled metrics: for every role, d (wins vs losses over the OTHER players of that role), the incremental d and the
     full validation (stats_toolkit.validate_metric) are computed with the same shared code, and stored in
     status[(role, metric)] exactly like the profile features.  d_source says which code computed it; it is never
     borrowed from another feature.
  3. unpooled metrics (session_after_loss, champ_top3): there are no pooled rows, so the effect is the metric's own
     win-rate difference in percentage points, the confidence comes from the shared match-level bootstrap, and the
     result is never validated.  They become ready-made general items.

After that the normal candidate path (general.py: z against the pool, cross-role agreement, d_gen) treats them like any
other feature.
"""

from classifier import definitions as D
from classifier import general as G
from classifier import stats_toolkit as T
from classifier.modules import (champ_pool, death_cost, duels, fights, lead_conversion, objectives, session_tilt,
                                spikes)

VERBOSE = False
PER_GAME_MODULES = [duels, fights, death_cost, lead_conversion, objectives, spikes, session_tilt, champ_pool]

RESULTS = {}        # (role, metric) -> validate_metric result (also the comparison-only metrics)
COVERAGE = {}       # metric -> {"mine": games of mine with a value, "pool": pooled games with a value}
D_SOURCE = "metrics.validate_metric: Cohen's d wins vs losses over pooled same-role rows (match-level bootstrap)"


def say(text):
    if VERBOSE:
        print("[metrics] " + text)


def info_for(metric):
    if metric in D.METRIC_INFO:
        return D.METRIC_INFO[metric]
    if metric in D.COMPARISON_METRICS:
        return D.COMPARISON_METRICS[metric]
    return None


def evaluate_role(metric, role, info, game_rows, starts):
    """Validation result for one pooled metric in one role, or None when the pool is too small."""
    values = {}
    wins = {}
    golds = {}
    for g in game_rows:
        if g["is_me"] != 0 or g["team_position"] != role:
            continue
        value = g.get(metric)
        if value is None:
            continue
        key = (g["match_id"], g["participant_id"])
        values[key] = value
        wins[key] = g.get("win")
        golds[key] = g.get("lead_primary")
    if len(values) < G.MIN_POOL:
        say("%s %s: only %d pooled games, skipped" % (metric, role, len(values)))
        return None
    result = T.validate_metric(values, golds, wins, starts, info["direction"], info["outcome_like"])
    say("%s %s: n %d d %s ci %s null %s time %s inc %s -> validated %s %s"
        % (metric, role, result["n"], result["d"], result["ci"], result["null"], result["time"], result["inc"],
           result["validated"], "; ".join(result["notes"])))
    return result


def attach_all(game_rows, db, status):
    """
    Adds the metric columns to game_rows, fills status for pooled metrics and returns the list of ready-made general
    items for the unpooled metrics.
    """
    RESULTS.clear()
    COVERAGE.clear()
    tables = {}
    for module in PER_GAME_MODULES:
        say("per_game_metrics: " + module.MODULE)
        got = module.per_game_metrics(game_rows, db)
        for name in got:
            tables[name] = got[name]
    for g in game_rows:
        key = (g["match_id"], g["participant_id"])
        for name in tables:
            g[name] = tables[name].get(key)
    starts = {}
    for g in game_rows:
        if g.get("game_start") is not None:
            starts[g["match_id"]] = g["game_start"]

    for name in tables:
        mine = 0
        pool = 0
        for g in game_rows:
            if g.get(name) is None:
                continue
            if g["is_me"] == 1:
                mine += 1
            else:
                pool += 1
        COVERAGE[name] = {"mine": mine, "pool": pool}
        if mine == 0:
            say("%s: none of my games has a value" % name)

    for name in tables:
        info = info_for(name)
        if info is None or not info.get("pooled", True):
            continue
        for role in D.ROLES:
            result = evaluate_role(name, role, info, game_rows, starts)
            if result is None:
                continue
            RESULTS[(role, name)] = result
            if name in D.COMPARISON_METRICS or result["d"] is None:
                continue
            blocked = info["contains_outcome"]
            validated = bool(result["validated"]) and not blocked
            reasons = list(result["notes"])
            if blocked:
                reasons.append("the metric contains the win label, so its d is mechanical")
            kappa = info["kappa"]
            if info["outcome_like"] and validated:
                kappa = D.KAPPA_HABIT
            status[(role, name)] = {
                "d": result["d"], "d_lo": result["d_lo"], "d_hi": result["d_hi"], "validated": validated,
                "reasons": reasons, "checks": {}, "style": False, "d_source": D_SOURCE, "kappa": kappa,
                "redundant": bool(result.get("redundant", False)), "val": result}
    return unpooled_items(game_rows, tables, db)


def comparison_items(game_rows):
    """
    Audit-only rows for D.COMPARISON_METRICS (e.g. the plain-sum fight metric): same z / d / validation numbers as a
    real candidate, so the old and new definitions can be compared.  Never used for slots.
    """
    out = []
    for name in D.COMPARISON_METRICS:
        info = D.COMPARISON_METRICS[name]
        for role in D.ROLES:
            result = RESULTS.get((role, name))
            if result is None or result["d"] is None:
                continue
            mine = {}
            pool = []
            for g in game_rows:
                if g["team_position"] != role or g.get(name) is None:
                    continue
                if g["is_me"] == 1:
                    mine[g["match_id"]] = g[name]
                else:
                    pool.append(g[name])
            if len(mine) < D.MIN_GAMES or len(pool) < G.MIN_POOL:
                continue
            mean, sd = G.mean_sd(pool)
            if sd == 0:
                continue
            z_by_match = {}
            for match_id in mine:
                z_by_match[match_id] = info["direction"] * (mine[match_id] - mean) / sd
            z_bar = sum(z_by_match.values()) / float(len(z_by_match))
            out.append({
                "module": info["module"], "feature": name, "role": role, "z": z_bar, "d_used": abs(result["d"]),
                "delta_wr": 25.0 * abs(result["d"]) * z_bar, "conf": T.bootstrap_conf(z_by_match, D.N_BOOTSTRAP),
                "conf_method": "match_bootstrap", "d_source": D_SOURCE, "val": result, "validated": result["validated"],
                "window": info["window"]})
    return out


# ---------------------------------------------------------------------------
# metrics without pooled rows: ready-made general items
# ---------------------------------------------------------------------------
def my_win_by_match(game_rows):
    wins = {}
    for g in game_rows:
        if g["is_me"] == 1:
            wins[g["match_id"]] = g["win"]
    return wins


def general_item(name, delta_wr, conf, n, d, d_source, my_value, pool_value):
    info = D.METRIC_INFO[name]
    return {
        "kind": "general", "module": info["module"], "feature": name, "role": None, "z": None, "agree": 1.0,
        "agree_text": "n/a", "is_general": True, "d_gen": d, "d_source": d_source, "conf_method": "match_bootstrap",
        "delta_wr": delta_wr, "conf": conf, "validated": False, "n": n, "per_role": {},
        "role_breakdown": [{"role": "ALL", "n": n, "z": None}],
        "exceptions": [], "my_value": my_value, "pool_value": pool_value, "kappa": info["kappa"], "direct": True,
        "blocked": None}


def unpooled_items(game_rows, tables, db=None):
    """session_after_loss and champ_top3 as general items (direct win-rate difference in percentage points)."""
    items = []
    wins = my_win_by_match(game_rows)

    after = tables.get("session_after_loss", {})
    by_match = {}
    after_wins = []
    for key in after:
        by_match[key[0]] = after[key]
        after_wins.append(wins.get(key[0], 0))
    if len(by_match) >= D.MIN_GAMES:
        mean = sum(by_match.values()) / float(len(by_match))
        wr_after = sum(after_wins) / float(len(after_wins))
        conf = T.bootstrap_conf(by_match, D.N_BOOTSTRAP)
        say("session_after_loss: %d games after a loss, win rate %.3f vs overall %.3f" % (
            len(by_match), wr_after, wr_after - mean))
        item = general_item(
            "session_after_loss", 100.0 * mean, conf, len(by_match), None,
            "none: the metric is win minus my average, so d is undefined; delta_wr is the win-rate difference",
            100.0 * wr_after, 100.0 * (wr_after - mean))
        sessions = []
        for s in session_tilt.load_sessions(db):
            sessions.append([(g["win"], g["start_ms"]) for g in s])
        own = T.validate_own_metric("session", sessions)
        item["own"] = own
        item["own_tier"] = own["tier"]
        item["validated"] = own["tier"] == "confirmed"
        say("session_after_loss own validation: delta %.2f pp, p %.3f, n %d, newest-30%% same sign %s -> %s"
            % (own["delta"], own["p"], own["n"], own["time"], own["tier"]))
        items.append(item)
    else:
        say("session_after_loss: only %d games after a loss, no item" % len(by_match))

    top = tables.get("champ_top3", {})
    xs = {}
    for key in top:
        xs[key[0]] = top[key]
    if len(xs) >= D.MIN_GAMES:
        on = []
        off = []
        pairs = []
        for match_id in xs:
            win = wins.get(match_id)
            if win is None:
                continue
            pairs.append((xs[match_id], win))
            if xs[match_id] == 1.0:
                on.append(win)
            else:
                off.append(win)
        if len(on) >= 10 and len(off) >= 10:
            wr_on = sum(on) / float(len(on))
            wr_off = sum(off) / float(len(off))
            x_bar = sum(p[0] for p in pairs) / float(len(pairs))
            w_bar = sum(p[1] for p in pairs) / float(len(pairs))
            per_match = {}
            for match_id in xs:
                if match_id in wins:
                    per_match[match_id] = (xs[match_id] - x_bar) * (wins[match_id] - w_bar)
            conf = T.bootstrap_conf(per_match, D.N_BOOTSTRAP)
            d = G.cohens_d(pairs)
            say("champ_top3: %d games on top-3 (win rate %.3f), %d on others (%.3f)" % (len(on), wr_on, len(off), wr_off))
            item = general_item(
                "champ_top3", 100.0 * (wr_on - wr_off), conf, len(pairs), d,
                "general.cohens_d over my games only (no pooled rows)", 100.0 * wr_on, 100.0 * wr_off)
            by_role = {}
            for g in game_rows:
                if g["is_me"] == 1 and (g["match_id"], g["participant_id"]) in top:
                    by_role.setdefault(g["team_position"], []).append(
                        (top[(g["match_id"], g["participant_id"])], g["win"], g.get("game_start") or 0))
            own = T.validate_own_metric("champ", by_role)
            item["own"] = own
            item["own_tier"] = own["tier"]
            item["validated"] = own["tier"] == "confirmed"
            say("champ_top3 own validation: delta %.2f pp, p %.3f, n %d, newest-30%% same sign %s -> %s"
                % (own["delta"], own["p"], own["n"], own["time"], own["tier"]))
            items.append(item)
        else:
            say("champ_top3: %d games on top-3, %d on others: too few, no item" % (len(on), len(off)))
    return items
