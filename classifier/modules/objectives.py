"""
classifier/modules/objectives.py

Module 8: Where are you when your team or the enemy takes an objective?

For every elite monster and tower kill before 25:00, take your nearest per-minute frame and classify yourself as
  Present (alive, within 3,000 units), Elsewhere (alive, farther away) or Dead.
Positions update only every 60 s, so "present" is approximate.
"""

from classifier import cards as C
from classifier import data as data_loader
from classifier import definitions as D
from classifier import events as E
from classifier import stats_toolkit as T
from classifier.modules.death_cost import confidence_from_z

VERBOSE = False
MODULE = "objectives"
PRESSURE_WINDOW_MS = 60 * 1000


def say(text):
    if VERBOSE:
        print("[objectives] " + text)


def classify_position(alive, distance_units):
    """Pure rule (unit tested)."""
    if not alive:
        return "dead"
    if distance_units <= D.NEARBY_UNITS:
        return "present"
    return "elsewhere"


def objective_label(present_z, present_above, secure_above, dead_z, dead_above, else_z, else_above, pressure_above):
    """
    Pure rule (unit tested).  Returns (label, confidence).
    Order: Objective player, Dies before objectives, Split pressure / Absent at objectives, Typical.
    """
    c = confidence_from_z(present_z)
    if present_above and secure_above and c:
        return "Objective player", c
    c = confidence_from_z(dead_z)
    if dead_above and c:
        return "Dies before objectives", c
    c = confidence_from_z(else_z)
    if else_above and c:
        if pressure_above:
            return "Split pressure", c
        return "Absent at objectives", c
    return "Typical", "confirmed"


def death_windows(game_rows):
    """{(match, pid): [(start_ms, end_ms)]} while the player was dead (approximate timers)."""
    frames = E.load_frames()
    kills = E.load_kills()
    wanted = set((g["match_id"], g["participant_id"]) for g in game_rows)
    out = {}
    for match_id, events in kills.items():
        for k in events:
            key = (match_id, k["victim"])
            if key not in wanted:
                continue
            before = E.frame_before(frames, match_id, k["victim"], k["ts"])
            level = before["level"] if before else 1
            timer_ms = E.respawn_seconds(level, k["ts"] / 60000.0) * 1000.0
            out.setdefault(key, []).append((k["ts"], k["ts"] + timer_ms))
    return out


EARLY_MONSTERS = ("HORDE", "RIFTHERALD")          # void grubs and rift herald


def early_objective(o, first_dragon_ts):
    """Elite objectives that matter before 14:00: grubs, herald and the first dragon of the match."""
    if o["kind"] != "elite":
        return False
    if o.get("monster") in EARLY_MONSTERS:
        return True
    return o.get("monster") == "DRAGON" and o["ts"] == first_dragon_ts


def per_game_counts(game_rows, limit_min=None, early_only=False):
    """limit_min: only objectives before this minute (default 25).  early_only: grubs, herald, first dragon."""
    if limit_min is None:
        limit_min = D.DEATH_WINDOW_MIN
    frames = E.load_frames()
    objectives = E.load_objectives()
    windows = death_windows(game_rows)
    limit_ms = limit_min * 60 * 1000
    games = {}
    for g in game_rows:
        key = (g["match_id"], g["participant_id"])
        rec = {"total": 0, "present": 0, "elsewhere": 0, "dead": 0, "enemy_total": 0, "enemy_dead": 0,
               "else_pressure": 0, "elite_total": 0, "elite_ours": 0}
        first_dragon_ts = None
        for o in objectives.get(g["match_id"], []):
            if o["kind"] == "elite" and o.get("monster") == "DRAGON":
                first_dragon_ts = o["ts"]
                break
        if early_only:
            match_objs = [o for o in objectives.get(g["match_id"], []) if o["ts"] < limit_ms
                          and early_objective(o, first_dragon_ts)]
        else:
            match_objs = [o for o in objectives.get(g["match_id"], []) if o["ts"] < limit_ms
                          and o["kind"] in ("elite", "tower")]
        pressure_objs = [o for o in objectives.get(g["match_id"], []) if o["kind"] in ("tower", "plate")]
        for o in match_objs:
            alive = True
            for (start, end) in windows.get(key, []):
                if start <= o["ts"] < end:
                    alive = False
            f = E.frame_near(frames, g["match_id"], g["participant_id"], o["ts"])
            if f is None or o["x"] is None:
                continue
            distance = E.distance(f["x"], f["y"], o["x"], o["y"])
            state = classify_position(alive, distance)
            rec["total"] += 1
            rec[state] += 1
            enemy_taken = (o["lost_by_team"] == g["team_id"])
            if enemy_taken:
                rec["enemy_total"] += 1
                if state == "dead":
                    rec["enemy_dead"] += 1
            if o["kind"] == "elite":
                rec["elite_total"] += 1
                if o["taken_by_team"] == g["team_id"]:
                    rec["elite_ours"] += 1
            if state == "elsewhere":
                for p in pressure_objs:
                    if p["taken_by_team"] == g["team_id"] and abs(p["ts"] - o["ts"]) <= PRESSURE_WINDOW_MS:
                        rec["else_pressure"] += 1
                        break
        games[key] = rec
    return games


def per_game_metrics(game_rows, db=None, **kwargs):
    """
    Per-game metrics of this module: {metric: {(match_id, pid): value}}.  Positions are per-minute frames, so
    'present' is approximate.
      objective_presence_14  share of the objectives before 14:00 (void grubs, rift herald, first dragon) where the
                             player was Present                                           (good direction +1)
      objective_dead_14      share where the player was Dead                               (good direction -1)
    Descriptive versions (audit / cards only, never takeaways): objective_presence_25 / objective_dead_25 use every
    elite monster and tower before 25:00.  Games with no objective in the window are absent.
    """
    out = {}
    for suffix, limit_min, early in [("14", 14, True), ("25", D.DEATH_WINDOW_MIN, False)]:
        games = per_game_counts(game_rows, limit_min, early)
        present = {}
        dead = {}
        for key in games:
            rec = games[key]
            if rec["total"] == 0:
                continue
            present[key] = rec["present"] / float(rec["total"])
            dead[key] = rec["dead"] / float(rec["total"])
        out["objective_presence_" + suffix] = present
        out["objective_dead_" + suffix] = dead
        say("per-game objective metrics (%s) for %d player-games" % (suffix, len(present)))
    return out


def all_roles_card(game_rows, games):
    """General card: every game compared with its own role's pooled rates, then added up."""
    def pooled_rate(role, num, den):
        recs = [games[(g["match_id"], g["participant_id"])] for g in game_rows
                if g["is_me"] == 0 and g["team_position"] == role]
        d = sum(r[den] for r in recs)
        return sum(r[num] for r in recs) / float(d) if d else 0.0

    specs = [("Present", "present", "total"), ("Elsewhere", "elsewhere", "total"), ("Dead", "dead", "total"),
             ("Team secured elite objectives", "elite_ours", "elite_total"),
             ("Elsewhere with own tower/plate within 60 s", "else_pressure", "elsewhere")]
    rate = {}
    for role in D.ROLES:
        for name, num, den in specs:
            rate[(role, num)] = pooled_rate(role, num, den)
    mine = [g for g in game_rows if g["is_me"] == 1]
    if len(mine) < D.MIN_GAMES:
        return []
    results = {}
    rows = []
    for name, num, den in specs:
        triples = []
        for g in mine:
            rec = games[(g["match_id"], g["participant_id"])]
            triples.append((rec[num], rec[den], rate[(g["team_position"], num)]))
        res = T.ratio_vs_expected(triples)
        results[num] = res
        rows.append([name, int(sum(t[0] for t in triples)), C.r((res["ratio"] or 0) * 100),
                     C.r((res["expected"] or 0) * 100), C.r(res["z"], 2)])
    total_events = sum(games[(g["match_id"], g["participant_id"])]["total"] for g in mine)
    if total_events < D.MIN_EVENTS:
        return []
    pres, dead, els = results["present"], results["dead"], results["elsewhere"]
    label, confidence = objective_label(
        pres["z"], pres["ratio"] > pres["expected"], results["elite_ours"]["ratio"] > results["elite_ours"]["expected"],
        dead["z"], dead["ratio"] > dead["expected"], els["z"], els["ratio"] > els["expected"],
        (results["else_pressure"]["ratio"] or 0) > (results["else_pressure"]["expected"] or 0))
    why = ["Across all roles at %d objectives before 25:00 you were present %.0f%% of the time (role-adjusted expectation %.0f%%), "
           "elsewhere %.0f%% (%.0f%%) and dead %.0f%% (%.0f%%)." % (
               total_events, pres["ratio"] * 100, pres["expected"] * 100, els["ratio"] * 100, els["expected"] * 100,
               dead["ratio"] * 100, dead["expected"] * 100)]
    return [C.make_card(
        MODULE, "ALL", label, confidence, headline_for(label), "Present", C.r(pres["ratio"] * 100), "%",
        ["State", "Count", "Your %", "Expected %", "z"], rows, why,
        ["\\text{Present} = \\text{alive and within 3,000 units of the objective}"],
        ["Positions update every 60 s, so 'present' is approximate.",
         "Each game is compared with the same role's pooled rate, then all roles are combined."])]


def build_cards(game_rows):
    games = per_game_counts(game_rows)
    cards = all_roles_card(game_rows, games)
    for role in D.ROLES:
        mine = [g for g in game_rows if g["is_me"] == 1 and g["team_position"] == role]
        pool = [g for g in game_rows if g["is_me"] == 0 and g["team_position"] == role]
        if len(mine) == 0:
            continue
        if len(mine) < D.MIN_GAMES:
            cards.append(C.not_enough_card(MODULE, role, "You have %d %s games; %d are needed."
                                           % (len(mine), D.ROLE_LABEL[role], D.MIN_GAMES)))
            continue
        my_recs = [games[(g["match_id"], g["participant_id"])] for g in mine]
        pool_recs = [games[(g["match_id"], g["participant_id"])] for g in pool]

        def pooled(num, den):
            d = sum(r[den] for r in pool_recs)
            return sum(r[num] for r in pool_recs) / float(d) if d else 0.0

        def test(num, den):
            return T.ratio_vs_pool([(r[num], r[den]) for r in my_recs], pooled(num, den))

        results = {}
        specs = [("Present", "present", "total"), ("Elsewhere", "elsewhere", "total"), ("Dead", "dead", "total"),
                 ("Dead (enemy-taken only)", "enemy_dead", "enemy_total"),
                 ("Team secured elite objectives", "elite_ours", "elite_total"),
                 ("Elsewhere with own tower/plate within 60 s", "else_pressure", "elsewhere")]
        rows = []
        for name, num, den in specs:
            if num == "else_pressure":
                my_den = sum(r["elsewhere"] for r in my_recs)
            else:
                my_den = sum(r[den] for r in my_recs)
            res = test(num, den) if num != "else_pressure" else T.ratio_vs_pool(
                [(r["else_pressure"], r["elsewhere"]) for r in my_recs if r["elsewhere"] > 0], pooled("else_pressure", "elsewhere"))
            results[num] = res
            rows.append([name, int(sum(r[num] for r in my_recs)), C.r((res["ratio"] or 0) * 100),
                         C.r(pooled(num, den) * 100), C.r(res["z"], 2)])
        total_events = sum(r["total"] for r in my_recs)
        if total_events < D.MIN_EVENTS:
            cards.append(C.not_enough_card(MODULE, role, "Only %d objective moments in %s." % (total_events, D.ROLE_LABEL[role])))
            continue
        pres, dead, els = results["present"], results["dead"], results["elsewhere"]
        label, confidence = objective_label(
            pres["z"], pres["ratio"] > pooled("present", "total"),
            results["elite_ours"]["ratio"] is not None and results["elite_ours"]["ratio"] > pooled("elite_ours", "elite_total"),
            dead["z"], dead["ratio"] > pooled("dead", "total"),
            els["z"], els["ratio"] > pooled("elsewhere", "total"),
            (results["else_pressure"]["ratio"] or 0) > pooled("else_pressure", "elsewhere"))
        say("%s: present %.2f (z %.2f) dead %.2f (z %.2f) elsewhere %.2f (z %.2f) -> %s" % (
            role, pres["ratio"], pres["z"], dead["ratio"], dead["z"], els["ratio"], els["z"], label))
        note = ""
        if label == "Split pressure" and role == "TOP":
            note = " Split pressure is normal for Top."
        why = [
            "At %d objectives before 25:00 you were present %.0f%% of the time (others %.0f%%), elsewhere %.0f%% (%.0f%%) and dead %.0f%% (%.0f%%)."
            % (total_events, pres["ratio"] * 100, pooled("present", "total") * 100, els["ratio"] * 100,
               pooled("elsewhere", "total") * 100, dead["ratio"] * 100, pooled("dead", "total") * 100) + note,
        ]
        cards.append(C.make_card(
            MODULE, role, label, confidence, headline_for(label), "Present", C.r(pres["ratio"] * 100), "%",
            ["State", "Count", "Your %", "Pooled %", "z"], rows, why,
            ["\\text{Present} = \\text{alive and within 3,000 units of the objective}"],
            ["Positions update every 60 s, so 'present' is approximate.",
             "Objectives counted: elite monsters and tower kills before 25:00 (plates only count as 'pressure').",
             "z comes from a bootstrap over your games."]))
    return cards


def headline_for(label):
    return {
        "Objective player": "You are at objectives more than other players in your role, and your team secures them.",
        "Dies before objectives": "You are dead at objective time more often than other players in your role.",
        "Split pressure": "You are away from objectives, usually while your team takes a tower or plate.",
        "Absent at objectives": "You are away from objectives more than others, without pressure to show for it.",
        "Typical": "Your objective presence looks like other players' in your role.",
    }.get(label, "")


def run(role=None, db=None, game_rows=None, status=None, **kwargs):
    own = db is None
    if own:
        db = data_loader.open_db()
    if game_rows is None:
        game_rows = data_loader.load_game_rows(db)
    cards = build_cards(game_rows)
    if own:
        db.close()
    if role is not None:
        cards = [c for c in cards if c["role"] == role]
    return cards
