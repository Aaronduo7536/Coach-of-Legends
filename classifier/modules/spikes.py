"""
classifier/modules/spikes.py

Module 7: Do you reach your level and item spikes before your lane opponent, and do you use them?

  HitFirst_L = P(t_you_L < t_opp_L)          compared with the pooled rate for the role (about 50%)
  Use_L      = P(kill, assist or death within 30 s | hit first)      (approximation: no damage events)
Spikes: levels 2, 3, 6 and the first completed item.
"""

import math

from classifier import cards as C
from classifier import data as data_loader
from classifier import definitions as D
from classifier import events as E

VERBOSE = False
MODULE = "spikes"
SPIKES = ["Level 2", "Level 3", "Level 6", "First item"]


def say(text):
    if VERBOSE:
        print("[spikes] " + text)


def spike_label(hit, pooled_hit, use, pooled_use, hit_z):
    """Pure rule (unit tested). Returns (label, confidence)."""
    above = hit > pooled_hit
    below = hit < pooled_hit
    if above and use > pooled_use:
        label = "Spike abuser"
    elif above:
        label = "Wastes spikes"
    elif below:
        label = "Slow leveler"
    else:
        return "Even spikes", "confirmed"
    if abs(hit_z) >= D.Z_SINGLE:
        return label, "confirmed"
    if abs(hit_z) >= 1.0:
        return label, "leaning"
    return "Even spikes", "confirmed"


def binomial_z(hits, n, p0):
    var = n * p0 * (1.0 - p0)
    if var <= 0:
        return 0.0
    return (hits - n * p0) / math.sqrt(var)


def spike_time(spike, match_id, pid, levels, items, completed):
    """Time (ms) a player hit a spike, or None."""
    if spike.startswith("Level"):
        level = int(spike.split()[1])
        return levels.get((match_id, pid), {}).get(level)
    for ts, item in items.get((match_id, pid), []):
        if item in completed:
            return ts
    return None


def involved_in_kill(kills, pid, start_ms):
    end_ms = start_ms + D.SPIKE_USE_WINDOW_S * 1000
    for k in kills:
        if k["ts"] < start_ms:
            continue
        if k["ts"] > end_ms:
            break
        if k["killer"] == pid or k["victim"] == pid or pid in k["assists"]:
            return True
    return False


def collect(game_rows, opponents):
    """List of event dicts: role, is_me, spike, hit (0/1), used (0/1/None)."""
    levels = E.load_level_ups()
    items = E.load_item_purchases()
    kills = E.load_kills()
    completed = E.derive_completed_items()
    out = []
    for g in game_rows:
        opp = opponents.get((g["match_id"], g["participant_id"]))
        if opp is None:
            continue
        mk = kills.get(g["match_id"], [])
        for spike in SPIKES:
            t_me = spike_time(spike, g["match_id"], g["participant_id"], levels, items, completed)
            t_opp = spike_time(spike, g["match_id"], opp, levels, items, completed)
            if t_me is None and t_opp is None:
                continue
            if t_me is not None and t_opp is not None and t_me == t_opp:
                continue
            hit = 1 if (t_me is not None and (t_opp is None or t_me < t_opp)) else 0
            used = None
            if hit == 1:
                used = 1 if involved_in_kill(mk, g["participant_id"], t_me) else 0
            known = [t for t in (t_me, t_opp) if t is not None]
            out.append({"role": g["team_position"], "is_me": g["is_me"], "spike": spike, "hit": hit, "used": used,
                        "match_id": g["match_id"], "pid": g["participant_id"], "t": min(known)})
    return out


def load_opponents(db):
    out = {}
    for r in db.execute("SELECT match_id, participant_id, opp_participant_id FROM lane_opponent"):
        out[(r["match_id"], r["participant_id"])] = r["opp_participant_id"]
    return out


def rates(events):
    n = len(events)
    hits = sum(e["hit"] for e in events)
    used_events = [e for e in events if e["used"] is not None]
    used = sum(e["used"] for e in used_events)
    return {"n": n, "hits": hits, "hit": hits / float(n) if n else 0.0,
            "n_hit": len(used_events), "used": used, "use": used / float(len(used_events)) if used_events else 0.0}


LEVEL_SPIKES = ["Level 2", "Level 3", "Level 6"]


def per_game_metrics(game_rows, db, **kwargs):
    """
    Per-game metrics of this module: {metric: {(match_id, pid): value}}.
      spike_first  share of levels 2, 3 and 6 reached before the lane opponent, counting only spikes decided before
                   14:00                                                                       (direction +1)
    Games with none of those levels decided (ties or missing data) are absent.
    """
    events = collect(game_rows, load_opponents(db))
    hits = {}
    counts = {}
    for e in events:
        if e["spike"] not in LEVEL_SPIKES:
            continue
        if e["t"] >= 14 * 60000:
            continue                      # Takeaways are minute-14 only: a spike decided later does not count
        key = (e["match_id"], e["pid"])
        hits[key] = hits.get(key, 0) + e["hit"]
        counts[key] = counts.get(key, 0) + 1
    out = {}
    for key in counts:
        out[key] = hits[key] / float(counts[key])
    say("per-game spike metric for %d player-games" % len(out))
    return {"spike_first": out}


def build_cards(game_rows, events, other_cards):
    cards = []
    role_games = {}
    for g in game_rows:
        if g["is_me"] == 1:
            role_games[g["team_position"]] = role_games.get(g["team_position"], 0) + 1
    cards = cards + all_roles_card(events, sum(role_games.values()), other_cards)
    for role in D.ROLES:
        n_games = role_games.get(role, 0)
        if n_games == 0:
            continue
        if n_games < D.MIN_GAMES:
            cards.append(C.not_enough_card(MODULE, role, "You have %d %s games; %d are needed."
                                           % (n_games, D.ROLE_LABEL[role], D.MIN_GAMES)))
            continue
        mine = [e for e in events if e["role"] == role and e["is_me"] == 1]
        pool = [e for e in events if e["role"] == role and e["is_me"] == 0]
        rows = []
        for spike in SPIKES:
            m = rates([e for e in mine if e["spike"] == spike])
            p = rates([e for e in pool if e["spike"] == spike])
            z = binomial_z(m["hits"], m["n"], p["hit"]) if m["n"] else 0.0
            rows.append([spike, m["n"], C.r(m["hit"] * 100), C.r(p["hit"] * 100), C.r(z, 2),
                         C.r(m["use"] * 100), C.r(p["use"] * 100)])
        all_mine = rates(mine)
        all_pool = rates(pool)
        hit_z = binomial_z(all_mine["hits"], all_mine["n"], all_pool["hit"])
        label, confidence = spike_label(all_mine["hit"], all_pool["hit"], all_mine["use"], all_pool["use"], hit_z)
        if all_mine["n"] < D.MIN_EVENTS:
            confidence = "not_enough"
            label = "Not enough spikes"
        rows.append(["All spikes", all_mine["n"], C.r(all_mine["hit"] * 100), C.r(all_pool["hit"] * 100), C.r(hit_z, 2),
                     C.r(all_mine["use"] * 100), C.r(all_pool["use"] * 100)])
        say("%s: hit first %.2f vs %.2f (z %.2f), use %.2f vs %.2f -> %s" % (
            role, all_mine["hit"], all_pool["hit"], hit_z, all_mine["use"], all_pool["use"], label))
        why = [
            "You hit a level or item spike before your lane opponent in %.0f%% of spikes; other %s players %.0f%%."
            % (all_mine["hit"] * 100, D.ROLE_LABEL[role], all_pool["hit"] * 100),
            "After hitting one first, you were in a kill, assist or death within 30 s %.0f%% of the time; others %.0f%%."
            % (all_mine["use"] * 100, all_pool["use"] * 100),
        ]
        for c in other_cards:
            if c["module"] == "duels" and c["role"] == role and c["label"] == "Selective duelist" and label == "Spike abuser":
                why.append("You are also a Selective duelist, so your duel selection edge probably comes from playing around level spikes.")
        cards.append(C.make_card(
            MODULE, role, label, confidence, headline_for(label), "Hit first", C.r(all_mine["hit"] * 100), "%",
            ["Spike", "Spikes", "Hit first %", "Pooled %", "z", "Used %", "Pooled used %"], rows, why,
            ["\\text{HitFirst}_L = P(t^{you}_L < t^{opp}_L), \\quad \\text{Use}_L = P(\\text{trade or duel within 30 s} \\mid \\text{hit first})"],
            ["'Use' is an approximation: any kill, assist or death of yours within 30 s (damage events are not in the data).",
             "First completed item is detected from games, not a hand-kept list: items in many final builds that are rarely consumed (boots and trinkets excluded).",
             "z compares your hit-first rate with other players in the role (about 50%, since every spike has two sides).",
             "Spike results from the same game are correlated, so treat the z as a guide."]))
    return cards


def all_roles_card(events, n_games, other_cards):
    """General card: each spike is compared with its own role's pooled rates, then added up."""
    pooled = {}
    for role in D.ROLES:
        pooled[role] = rates([e for e in events if e["role"] == role and e["is_me"] == 0])
    mine = [e for e in events if e["is_me"] == 1 and pooled[e["role"]]["n"] > 0]
    if n_games < D.MIN_GAMES or len(mine) < D.MIN_EVENTS:
        return []
    hits = sum(e["hit"] for e in mine)
    exp_hits = sum(pooled[e["role"]]["hit"] for e in mine)
    var = sum(pooled[e["role"]]["hit"] * (1 - pooled[e["role"]]["hit"]) for e in mine)
    hit_z = (hits - exp_hits) / math.sqrt(var) if var > 0 else 0.0
    used_events = [e for e in mine if e["used"] is not None]
    use = sum(e["used"] for e in used_events) / float(len(used_events)) if used_events else 0.0
    exp_use = sum(pooled[e["role"]]["use"] for e in used_events) / float(len(used_events)) if used_events else 0.0
    my_hit = hits / float(len(mine))
    exp_hit = exp_hits / float(len(mine))
    label, confidence = spike_label(my_hit, exp_hit, use, exp_use, hit_z)
    rows = []
    for spike in SPIKES:
        sub = [e for e in mine if e["spike"] == spike]
        if not sub:
            continue
        h = sum(e["hit"] for e in sub)
        eh = sum(pooled[e["role"]]["hit"] for e in sub)
        v = sum(pooled[e["role"]]["hit"] * (1 - pooled[e["role"]]["hit"]) for e in sub)
        z = (h - eh) / math.sqrt(v) if v > 0 else 0.0
        used_sub = [e for e in sub if e["used"] is not None]
        u = sum(e["used"] for e in used_sub) / float(len(used_sub)) if used_sub else 0.0
        eu = sum(pooled[e["role"]]["use"] for e in used_sub) / float(len(used_sub)) if used_sub else 0.0
        rows.append([spike, len(sub), C.r(h / float(len(sub)) * 100), C.r(eh / float(len(sub)) * 100), C.r(z, 2),
                     C.r(u * 100), C.r(eu * 100)])
    rows.append(["All spikes", len(mine), C.r(my_hit * 100), C.r(exp_hit * 100), C.r(hit_z, 2), C.r(use * 100), C.r(exp_use * 100)])
    why = ["Across all roles you hit a spike before your lane opponent in %.0f%% of spikes; role-adjusted expectation %.0f%%."
           % (my_hit * 100, exp_hit * 100),
           "After hitting one first you were in a kill, assist or death within 30 s %.0f%% of the time; expected %.0f%%."
           % (use * 100, exp_use * 100)]
    return [C.make_card(
        MODULE, "ALL", label, confidence, headline_for(label), "Hit first", C.r(my_hit * 100), "%",
        ["Spike", "Spikes", "Hit first %", "Expected %", "z", "Used %", "Expected used %"], rows, why,
        ["\\text{HitFirst}_L = P(t^{you}_L < t^{opp}_L)"],
        ["Each spike is compared with the same role's pooled rate, then all roles are added up.",
         "'Use' is an approximation: any kill, assist or death of yours within 30 s."])]


def headline_for(label):
    return {
        "Spike abuser": "You reach spikes first and then fight on them.",
        "Wastes spikes": "You reach spikes first but do not turn them into fights.",
        "Slow leveler": "Your lane opponent reaches levels and items before you.",
        "Even spikes": "Your spike timing matches your opponents'.",
    }.get(label, "")


def run(role=None, db=None, game_rows=None, status=None, other_cards=None, **kwargs):
    own = db is None
    if own:
        db = data_loader.open_db()
    if game_rows is None:
        game_rows = data_loader.load_game_rows(db)
    opponents = load_opponents(db)
    events = collect(game_rows, opponents)
    say("%d spike events" % len(events))
    cards = build_cards(game_rows, events, other_cards or [])
    if own:
        db.close()
    if role is not None:
        cards = [c for c in cards if c["role"] == role]
    return cards
