"""
classifier/modules/death_cost.py

Module 4: Which of your deaths are expensive, and why do they happen?

  Cost_k = bounty_k + t_dead_k * (GPM_14 + c * XPM_14) + V_obj * [enemy objective within 90 s]

Deaths before 25:00 only.  First matching bucket wins:
  holding gold (>= 1000 unspent) > solo > gank (before 14:00) > fight (3+ kill cluster) > other
"""

from classifier import cards as C
from classifier import data as data_loader
from classifier import definitions as D
from classifier import events as E
from classifier import stats_toolkit as T
from classifier import validation as V

VERBOSE = False
MODULE = "death_cost"
BUCKETS = ["Holding gold", "Solo", "Gank", "Fight", "Other"]


def say(text):
    if VERBOSE:
        print("[death_cost] " + text)


def confidence_from_z(z):
    """confirmed >= 1.96, leaning >= 1.0, otherwise None (rule does not fire)."""
    if z >= D.Z_SINGLE:
        return "confirmed"
    if z >= 1.0:
        return "leaning"
    return None


def bucket_for(holding_gold, solo, is_gank, in_fight):
    """Pure function (unit tested). First match wins."""
    if holding_gold:
        return "Holding gold"
    if solo:
        return "Solo"
    if is_gank:
        return "Gank"
    if in_fight:
        return "Fight"
    return "Other"


def rate_at_14(frames, match_id, pid):
    """(gold per minute, xp per minute) at minute 14, or at the last frame if the game was shorter."""
    for index in [14, 13, 12, 11, 10]:
        f = frames.get((match_id, pid, index))
        if f is not None:
            return f["total_gold"] / float(index), f["xp"] / float(index)
    return 0.0, 0.0


def death_cost(bounty, timer_s, gpm, xpm, obj_value):
    return bounty + (timer_s / 60.0) * (gpm + D.XP_TO_GOLD_C * xpm) + obj_value


def build_death_rows(game_rows, features_db):
    """One dict per death before 25:00 for every eligible player."""
    frames = E.load_frames()
    kills = E.load_kills()
    objectives = E.load_objectives()
    fights = E.load_fights()
    players = E.player_index(game_rows)

    gank = set()
    for r in features_db.execute("SELECT match_id, participant_id, timestamp_ms, is_gank_death FROM deaths_classified"):
        if r["is_gank_death"]:
            gank.add((r["match_id"], r["participant_id"], r["timestamp_ms"]))

    rates = {}
    out = []
    for match_id, events in kills.items():
        match_fights = fights.get(match_id, [])
        match_objs = objectives.get(match_id, [])
        for k in events:
            minute = k["ts"] / 60000.0
            if minute >= D.DEATH_WINDOW_MIN:
                continue
            victim = players.get((match_id, k["victim"]))
            if victim is None:
                continue
            pid = k["victim"]
            before = E.frame_before(frames, match_id, pid, k["ts"])
            level = before["level"] if before else 1
            holding = bool(before and before["current_gold"] >= D.HOLDING_GOLD)
            solo = (k["killer"] is not None and k["killer"] > 0 and len(k["assists"]) == 0)
            is_gank = (match_id, pid, k["ts"]) in gank and minute < D.GANK_BEFORE_MIN
            in_fight = False
            for f in match_fights:
                if f["start"] <= k["ts"] <= f["end"]:
                    in_fight = True
            obj_value = 0.0
            obj_loss = False
            for o in match_objs:
                if o["kind"] == "plate":
                    continue          # plates fall every minute or so; they would flag nearly every death
                if o["lost_by_team"] == victim["team_id"] and 0 <= o["ts"] - k["ts"] <= D.OBJECTIVE_WINDOW_S * 1000:
                    obj_loss = True
                    value = E.objective_value(o)
                    if value > obj_value:
                        obj_value = value
            key = (match_id, pid)
            if key not in rates:
                rates[key] = rate_at_14(frames, match_id, pid)
            gpm, xpm = rates[key]
            timer = E.respawn_seconds(level, minute)
            out.append({
                "match_id": match_id, "pid": pid, "role": victim["team_position"], "is_me": victim["is_me"],
                "minute": minute,
                "bucket": bucket_for(holding, solo, is_gank, in_fight),
                "cost": death_cost(k["bounty"], timer, gpm, xpm, obj_value),
                "obj_loss": 1 if obj_loss else 0})
    say("%d deaths before %d:00" % (len(out), D.DEATH_WINDOW_MIN))
    return out


def per_game_counts(game_rows, deaths):
    """{(match, pid): dict(n, cost, buckets{}, obj)} for every eligible game, zero-filled."""
    games = {}
    for g in game_rows:
        games[(g["match_id"], g["participant_id"])] = {"n": 0, "cost": 0.0, "obj": 0,
                                                       "buckets": dict((b, 0) for b in BUCKETS)}
    for d in deaths:
        rec = games.get((d["match_id"], d["pid"]))
        if rec is None:
            continue
        rec["n"] += 1
        rec["cost"] += d["cost"]
        rec["obj"] += d["obj_loss"]
        rec["buckets"][d["bucket"]] += 1
    return games


def per_game_metrics(game_rows, db, **kwargs):
    """
    Per-game metrics of this module: {metric: {(match_id, pid): value}}, for every eligible player-game (zero-filled).
    Takeaway versions use deaths before 14:00:
      death_cost_14             total death cost of the deaths before 14:00                 (good direction -1)
      holding_gold_deaths_14    deaths before 14:00 while holding >= 1000 gold              (good direction -1)
    Descriptive versions (audit / cards only, never takeaways) use deaths before 25:00: death_cost_25,
    holding_gold_deaths_25.
    """
    deaths = build_death_rows(game_rows, db)
    early = []
    for d in deaths:
        if d["minute"] < D.GANK_BEFORE_MIN:
            early.append(d)
    out = {}
    for suffix, rows in [("14", early), ("25", deaths)]:
        games = per_game_counts(game_rows, rows)
        cost = {}
        holding = {}
        for key in games:
            cost[key] = games[key]["cost"]
            holding[key] = float(games[key]["buckets"]["Holding gold"])
        out["death_cost_" + suffix] = cost
        out["holding_gold_deaths_" + suffix] = holding
        say("per-game death metrics (%s) for %d player-games" % (suffix, len(games)))
    return out


def decide_label(pos, my_cost, pooled_cost, shares, top_bucket, obj_ratio, obj_pooled, obj_z):
    """Label rules in order. shares[bucket] = (yours, pooled, z). Returns (label, confidence)."""
    if pos["z"] >= D.PROFILE_Z_CUTOFF and pos["lo"] > 0 and my_cost < pooled_cost:
        return "Clean", "confirmed"
    if top_bucket == "Solo" and shares["Solo"][0] > shares["Solo"][1] and confidence_from_z(shares["Solo"][2]):
        return "Overextender", confidence_from_z(shares["Solo"][2])
    if shares["Gank"][0] - shares["Gank"][1] >= 0.10 and confidence_from_z(shares["Gank"][2]):
        return "Gank magnet", confidence_from_z(shares["Gank"][2])
    if shares["Holding gold"][0] >= 0.20 and confidence_from_z(shares["Holding gold"][2]):
        return "Late recaller", confidence_from_z(shares["Holding gold"][2])
    if obj_ratio > obj_pooled and confidence_from_z(obj_z):
        return "Dies before objectives", confidence_from_z(obj_z)
    return "Typical deaths", "confirmed"


def all_roles_card(game_rows, games):
    """General card: every death compared with the same role's pooled rates."""
    role_stats = {}
    for role in D.ROLES:
        pool_recs = [games[(g["match_id"], g["participant_id"])] for g in game_rows
                     if g["is_me"] == 0 and g["team_position"] == role]
        n_total = sum(r["n"] for r in pool_recs)
        if n_total == 0 or len(pool_recs) < 30:
            continue
        counts = [r["n"] for r in pool_recs]
        mean = sum(counts) / float(len(counts))
        sd = (sum((c - mean) ** 2 for c in counts) / len(counts)) ** 0.5
        role_stats[role] = {
            "mean": mean, "sd": sd, "cost": sum(r["cost"] for r in pool_recs) / float(n_total),
            "obj": sum(r["obj"] for r in pool_recs) / float(n_total),
            "buckets": dict((b, sum(r["buckets"][b] for r in pool_recs) / float(n_total)) for b in BUCKETS),
            "pool_z": [(c - mean) / sd if sd > 0 else 0.0 for c in counts]}
    mine = [g for g in game_rows if g["is_me"] == 1 and g["team_position"] in role_stats]
    if len(mine) < D.MIN_GAMES:
        return []
    my_z = []
    pool_z = []
    cost_triples = []
    obj_triples = []
    bucket_triples = dict((b, []) for b in BUCKETS)
    total_deaths = 0
    seg = dict((b, 0) for b in BUCKETS)
    for role in role_stats:
        pool_z = pool_z + role_stats[role]["pool_z"]
    for g in mine:
        rec = games[(g["match_id"], g["participant_id"])]
        st = role_stats[g["team_position"]]
        my_z.append(-(rec["n"] - st["mean"]) / st["sd"] if st["sd"] > 0 else 0.0)      # oriented: fewer deaths = good
        cost_triples.append((rec["cost"], rec["n"], st["cost"]))
        obj_triples.append((rec["obj"], rec["n"], st["obj"]))
        for b in BUCKETS:
            bucket_triples[b].append((rec["buckets"][b], rec["n"], st["buckets"][b]))
            seg[b] += rec["buckets"][b]
        total_deaths += rec["n"]
    if total_deaths < D.MIN_EVENTS:
        return []
    pool_oriented = [-v for v in pool_z]
    pos = T.bootstrap_position(my_z, pool_oriented, 1)
    cost = T.ratio_vs_expected(cost_triples)
    obj = T.ratio_vs_expected(obj_triples)
    shares = {}
    rows = []
    segments = []
    for b in BUCKETS:
        t = T.ratio_vs_expected(bucket_triples[b])
        shares[b] = (t["ratio"], t["expected"], t["z"])
        rows.append([b, seg[b], C.r(t["ratio"] * 100), C.r(t["expected"] * 100), C.r(t["z"], 2)])
        segments.append({"name": b, "value": seg[b]})
    rows.append(["Before an enemy objective (90 s)", int(sum(t[0] for t in obj_triples)), C.r(obj["ratio"] * 100),
                 C.r(obj["expected"] * 100), C.r(obj["z"], 2)])
    top_bucket = max(BUCKETS, key=lambda b: shares[b][0])
    label, confidence = decide_label(pos, cost["ratio"], cost["expected"], shares, top_bucket, obj["ratio"],
                                     obj["expected"], obj["z"])
    why = ["Across all roles you die %.1f times per game before 25:00; role-adjusted z (positive = fewer deaths) is %+.2f."
           % (total_deaths / float(len(mine)), pos["z"]),
           "Your average death costs about %d gold-equivalent; the role-adjusted expectation is %d."
           % (round(cost["ratio"]), round(cost["expected"])),
           "%.0f%% of your deaths are %s (expected %.0f%%)." % (shares[top_bucket][0] * 100, top_bucket.lower(),
                                                              shares[top_bucket][1] * 100)]
    return [C.make_card(
        MODULE, "ALL", label, confidence, headline_for(label), "Avg death cost", C.r(cost["ratio"], 0), "gold",
        ["Bucket", "Your deaths", "Your share %", "Expected share %", "z"], rows, why,
        ["Cost_k = bounty_k + t^{dead}_k (GPM_{14} + c \\cdot XPM_{14}) + V_{obj} \\cdot 1[\\text{enemy objective within 90 s}]"],
        ["Each game is compared with other players in the same role, then all roles are combined.",
         "Death timers are approximated from level and game time.", V.GANK_NOTE],
        bars=[{"title": "Your deaths by bucket", "segments": segments}])]


def build_cards(game_rows, deaths):
    cards = []
    games = per_game_counts(game_rows, deaths)
    cards = cards + all_roles_card(game_rows, games)
    for role in D.ROLES:
        mine = [g for g in game_rows if g["is_me"] == 1 and g["team_position"] == role]
        pool = [g for g in game_rows if g["is_me"] == 0 and g["team_position"] == role]
        if len(mine) < D.MIN_GAMES:
            if len(mine) > 0:
                cards.append(C.not_enough_card(MODULE, role, "You have %d %s games; %d are needed for death cost."
                                               % (len(mine), D.ROLE_LABEL[role], D.MIN_GAMES)))
            continue
        my_recs = [games[(g["match_id"], g["participant_id"])] for g in mine]
        pool_recs = [games[(g["match_id"], g["participant_id"])] for g in pool]
        my_total = sum(r["n"] for r in my_recs)
        pool_total = sum(r["n"] for r in pool_recs)
        if my_total < D.MIN_EVENTS or pool_total == 0:
            cards.append(C.not_enough_card(MODULE, role, "Only %d deaths before 25:00 in %s; need %d."
                                           % (my_total, D.ROLE_LABEL[role], D.MIN_EVENTS)))
            continue

        pos = T.bootstrap_position([r["n"] for r in my_recs], [r["n"] for r in pool_recs], -1)
        pooled_cost = sum(r["cost"] for r in pool_recs) / float(pool_total)
        my_cost = sum(r["cost"] for r in my_recs) / float(my_total)
        cost_test = T.ratio_vs_pool([(r["cost"], r["n"]) for r in my_recs], pooled_cost)

        shares = {}
        rows = []
        segments = []
        for b in BUCKETS:
            pooled_share = sum(r["buckets"][b] for r in pool_recs) / float(pool_total)
            test = T.ratio_vs_pool([(r["buckets"][b], r["n"]) for r in my_recs], pooled_share)
            shares[b] = (test["ratio"], pooled_share, test["z"])
            rows.append([b, sum(r["buckets"][b] for r in my_recs), C.r(test["ratio"] * 100), C.r(pooled_share * 100),
                         C.r(test["z"], 2)])
            segments.append({"name": b, "value": sum(r["buckets"][b] for r in my_recs)})
        pooled_obj = sum(r["obj"] for r in pool_recs) / float(pool_total)
        obj_test = T.ratio_vs_pool([(r["obj"], r["n"]) for r in my_recs], pooled_obj)
        rows.append(["Before an enemy objective (90 s)", sum(r["obj"] for r in my_recs), C.r(obj_test["ratio"] * 100),
                     C.r(pooled_obj * 100), C.r(obj_test["z"], 2)])
        say("%s: deaths/game z(+good)=%+.2f cost %.0f vs %.0f" % (role, pos["z"], my_cost, pooled_cost))

        top_bucket = max(BUCKETS, key=lambda b: shares[b][0])
        label, confidence = decide_label(pos, my_cost, pooled_cost, shares, top_bucket, obj_test["ratio"], pooled_obj,
                                         obj_test["z"])

        why = [
            "You die %.1f times per game before 25:00; other %s players die %.1f." % (
                my_total / float(len(my_recs)), D.ROLE_LABEL[role], pool_total / float(len(pool_recs))),
            "Your average death costs about %d gold-equivalent; others %d." % (round(my_cost), round(pooled_cost)),
            "%.0f%% of your deaths are %s (others: %.0f%%)." % (
                shares[top_bucket][0] * 100, top_bucket.lower(), shares[top_bucket][1] * 100),
        ]
        if label == "Late recaller":
            why.append("%.0f%% of your deaths happen while holding 1,000+ unspent gold." % (shares["Holding gold"][0] * 100))
        caveats = [
            "Death timers are approximated from level and game time; the XP-to-gold rate is %.1f." % D.XP_TO_GOLD_C,
            "Objective values are flat guesses (see definitions.V_OBJ) and only change the cost number, not the buckets.",
            "Bucket order: holding gold, solo, gank, fight, other. A death counts in the first bucket that fits.",
            V.GANK_NOTE,
            "Share z-values use a bootstrap over your games.",
        ]
        cards.append(C.make_card(
            MODULE, role, label, confidence, headline_for(label),
            "Avg death cost", C.r(my_cost, 0), "gold",
            ["Bucket", "Your deaths", "Your share %", "Pooled share %", "z"], rows,
            why,
            ["Cost_k = bounty_k + t^{dead}_k (GPM_{14} + c \\cdot XPM_{14}) + V_{obj} \\cdot 1[\\text{enemy objective within 90 s}]"],
            caveats, takeaway_inputs=None,
            bars=[{"title": "Your deaths by bucket", "segments": segments}]))
    return cards


def headline_for(label):
    return {
        "Clean": "You die less than most players in your role, and your deaths cost less.",
        "Overextender": "Most of your deaths are solo deaths, more than other players.",
        "Gank magnet": "You die to ganks far more often than other players in your role.",
        "Late recaller": "A big share of your deaths happen while holding unspent gold.",
        "Dies before objectives": "Your deaths come right before enemy objectives more than others'.",
    }.get(label, "Your deaths look like other players' in your role.")


def run(role=None, db=None, game_rows=None, status=None, **kwargs):
    own = db is None
    if own:
        db = data_loader.open_db()
    if game_rows is None:
        game_rows = data_loader.load_game_rows(db)
    deaths = build_death_rows(game_rows, db)
    cards = build_cards(game_rows, deaths)
    if own:
        db.close()
    if role is not None:
        cards = [c for c in cards if c["role"] == role]
    return cards
