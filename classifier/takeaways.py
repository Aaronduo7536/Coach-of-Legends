"""
classifier/takeaways.py

Second scoring pass: labels + how much each stat affects winning -> ranked Keep doing / Improve / Watch.

Steps (spec): delta WR in points -> chain habits through the lead -> score -> filter -> combos -> text.
Run with verbose=True to print every skip reason.
"""

from classifier import definitions as D
from classifier import general as G
from classifier import takeaway_text as TT

VERBOSE = False


def say(text):
    if VERBOSE:
        print("[takeaways] " + text)


# ---------------------------------------------------------------------------
# Step 1 and 2: effect in win-rate points
# ---------------------------------------------------------------------------
def delta_wr_points(d, z_oriented):
    """25 * |d| * z.  Negative result = costing you."""
    return 25.0 * abs(d) * z_oriented


def effective_d(role, feature, own_d, lead_coefs, status):
    """
    Habits matter partly because they build a lead:  d_eff = |beta(habit -> lead)| * d(lead -> win).
    Use the larger of d_eff and the habit's own d.
    """
    own = abs(own_d) if own_d is not None else 0.0
    if feature not in D.HABIT_FEATURES:
        return own
    lead_feature = D.LEAD_FEATURE.get(role)
    beta = lead_coefs.get((role, feature))
    lead_status = status.get((role, lead_feature))
    if beta is None or lead_status is None or lead_status["d"] is None:
        return own
    d_eff = abs(beta) * abs(lead_status["d"])
    if d_eff > own:
        return d_eff
    return own


# ---------------------------------------------------------------------------
# Step 3: score + eligibility (follows the spec's scoring code)
# ---------------------------------------------------------------------------
def collect_items(cards):
    """Flatten every card's takeaway inputs into one list of items."""
    items = []
    for card in cards:
        if card["role"] == "ALL":
            continue          # general cards summarise the role cards; takeaways come from the role-level items
        inputs = card.get("takeaway_inputs")
        if inputs is not None:
            item = dict(inputs)
            item["card_label"] = card["label"]
            item["module"] = card["module"]
            item["confidence"] = card["confidence"]
            items.append(item)
        for extra in card.get("takeaway_inputs_extra", []):
            item = dict(extra)
            item["card_label"] = card["label"]
            item["module"] = card["module"]
            item["confidence"] = card["confidence"]
            item["raw_wr_source"] = card
            items.append(item)
    return items


def score_items(items, main_role_games, lead_coefs, status):
    """
    Returns (keep, improve, watch) lists, each item carrying delta_wr and score.
      keep/improve : validated feature + confirmed label
      watch        : passes the size and confidence rules but is not validated, or the label is only Leaning
    Style traits and unconfirmed (not enough games) items never appear anywhere.
    """
    keep_list = []
    improve_list = []
    watch_list = []
    for item in items:
        name = item["feature"] + " " + item["role"]
        say("checking " + name)
        if item.get("is_style_trait"):
            say("  skipped: style trait")
            continue
        if item["confidence"] == "not_enough":
            say("  skipped: not enough data")
            continue
        if item["module"] == "profile" and item["feature"] == "duel_score_shrunk_14":
            say("  skipped: duels are covered by the duels module")
            continue
        is_direct = "delta_wr_direct" in item
        if not is_direct and item["feature"] not in D.GOOD_DIRECTION and not item["feature"].startswith("duel_"):
            say("  skipped: no known good direction")
            continue

        d = item["importance_d"]
        if item["module"] == "profile":
            d = effective_d(item["role"], item["feature"], d, lead_coefs, status)
        item["d_used"] = d
        if is_direct:
            delta_wr = item["delta_wr_direct"]      # module stat already in win-rate points
        else:
            delta_wr = delta_wr_points(d, item["z_oriented"])
        if abs(delta_wr) < D.MIN_DELTA_WR_PP:
            say("  skipped: under 1 pp (%.2f)" % delta_wr)
            continue

        if delta_wr > 0:
            conf = 1.0 - item["p_bad"]
        else:
            conf = item["p_bad"]
        if conf < D.MIN_CONF:
            say("  skipped: confidence %.2f" % conf)
            continue

        role_weight = (item["role_games"] / float(main_role_games)) ** 0.5
        score = abs(delta_wr) * conf * item["kappa"] * role_weight
        item["delta_wr"] = delta_wr
        item["conf"] = conf
        item["score"] = score
        say("  delta_wr = %.1f score = %.2f" % (delta_wr, score))

        goes_to_watch = False
        if not item["validated"]:
            goes_to_watch = True
            item["watch_reason"] = "not validated yet"
        if item["confidence"] == "leaning":
            goes_to_watch = True
            item["watch_reason"] = "leaning only"
        if goes_to_watch:
            watch_list.append(item)
        elif delta_wr > 0:
            keep_list.append(item)
        else:
            improve_list.append(item)
    return keep_list, improve_list, watch_list


# ---------------------------------------------------------------------------
# Step 4 rule 3: outcomes become habits
# ---------------------------------------------------------------------------
def swap_outcomes_for_habits(improve_list, all_items, lead_coefs, status):
    """
    If an outcome (lane_lead_14 ...) is a weakness, do not say 'get more gold'.
    Replace it by the habit that explains the most of the lead gap:  |beta| * max(0, -z_habit).
    If no habit of that role is below normal, the outcome item is dropped.
    """
    result = []
    taken = set()
    for item in improve_list:
        taken.add((item["feature"], item["role"]))
    for item in improve_list:
        if item["feature"] not in D.OUTCOME_FEATURES:
            result.append(item)
            continue
        say("outcome weakness %s %s: looking for its habit driver" % (item["feature"], item["role"]))
        best = None
        best_value = 0.0
        for other in all_items:
            if other["role"] != item["role"] or other["feature"] not in D.HABIT_FEATURES:
                continue
            if other["z_oriented"] >= 0 or other.get("is_style_trait"):
                continue
            beta = lead_coefs.get((other["role"], other["feature"]))
            if beta is None:
                continue
            value = abs(beta) * (-other["z_oriented"])
            if value > best_value:
                best_value = value
                best = other
        if best is None:
            say("  no weak habit found, dropped")
            continue
        if (best["feature"], best["role"]) in taken:
            say("  habit already listed, dropped")
            continue
        say("  replaced by " + best["feature"])
        result.append(best)
        taken.add((best["feature"], best["role"]))
    return result


# ---------------------------------------------------------------------------
# Step 4 rules 4 and 5: contradictions and combos
# ---------------------------------------------------------------------------
COMBOS = [
    # (labels required, direction, title, description)
    (["Selective duelist", "Spike abuser"], "keep", "Fight on your power spikes",
     "You win duels mostly by picking moments when you are ahead, and you hit level and item spikes before your lane opponent."),
    (["Lane winner", "Gives leads away"], "improve", "Turn lane leads into towers and objectives",
     "You win lane more than most, but leads at 14 do not turn into wins as often as expected."),
    (["Lane winner", "Closer"], "keep", "Win lane, then close",
     "You win lane more than most and you finish the games you are ahead in."),
    (["Early deaths", "Gank magnet"], "improve", "Track the enemy jungler before you push",
     "You die early more than most players and a large share of those deaths are ganks."),
    (["Early deaths", "Overextender"], "improve", "Take fewer 1v1s you are not ahead in",
     "You die early more than most players and many of those deaths are solo."),
    (["Slow early farm", "Early deaths"], "improve", "Clear first, fight second as jungler",
     "Your jungle clear is slower than most junglers and you die early more than most."),
]


def apply_combos(keep_list, improve_list, cards):
    """
    One combined takeaway replaces its parts. Labels are looked up on the cards (same role).
    Returns (keep_list, improve_list, extra_top_of_improve)
    """
    labels_by_role = {}
    for card in cards:
        if card["confidence"] != "confirmed":
            continue
        labels_by_role.setdefault(card["role"], set()).add(card["label"])
    for combo_labels, direction, title, description in COMBOS:
        for role in labels_by_role:
            have = labels_by_role[role]
            all_present = True
            for needed in combo_labels:
                if needed not in have:
                    all_present = False
            if not all_present:
                continue
            say("combo '%s' fires for %s" % (title, role))
            target = keep_list if direction == "keep" else improve_list
            parts = []
            for item in target:
                if item["role"] == role and item.get("card_label") in combo_labels:
                    parts.append(item)
            if not parts:
                continue
            first = parts[0]
            for p in parts:
                target.remove(p)
            first = dict(first)
            numbers = []
            for p in parts:
                unit = D.FEATURE_UNIT.get(p["feature"], p["feature"])
                numbers.append("%s: you %s, most %s players %s"
                               % (unit, TT.fmt_number(p.get("my_value"), p["feature"]),
                                  D.ROLE_LABEL.get(p["role"], p["role"]),
                                  TT.fmt_number(p.get("pool_value"), p["feature"])))
            first["combo_title"] = title
            first["combo_description"] = description + " (" + "; ".join(numbers) + ")"
            first["delta_wr"] = max((p["delta_wr"] for p in parts), key=abs)   # parts overlap, so do not add
            first["score"] = max(p["score"] for p in parts)
            target.append(first)
    return keep_list, improve_list


def remove_contradictions(keep_list, improve_list):
    """A (feature, role) cannot be in both lists. Role-level beats all-roles (there is no all-roles item yet)."""
    keep_keys = set((i["feature"], i["role"]) for i in keep_list)
    clean = []
    for item in improve_list:
        if (item["feature"], item["role"]) in keep_keys:
            say("contradiction: %s %s in both lists, dropped from improve" % (item["feature"], item["role"]))
            continue
        clean.append(item)
    return keep_list, clean


# ---------------------------------------------------------------------------
# Slots: general pros / cons (exactly 2 each), role pros / cons (up to 3 each)
# ---------------------------------------------------------------------------
GENERAL_SLOTS = 2
ROLE_SLOTS = 3
LIKELY_CONF = 0.65
LIKELY_Z = 0.2
CONFIRMED_CONF = 0.8
RELATIVE_MIN_GAMES = 20


def sign_of(x):
    if x > 0:
        return 1
    if x < 0:
        return -1
    return 0


def item_key(item):
    """(feature, role): role is None for general items."""
    return (item["feature"], item["role"])


def prepare_role_item(item, main_games, lead_coefs, status):
    """
    Adds z, zsign, d_used, delta_wr, conf, score to a role-level item.  Returns False when the item can never be shown
    (style trait, not enough data, no known direction).
    """
    name = item["feature"] + " " + item["role"]
    if item.get("is_style_trait"):
        say("  %s skipped: style trait" % name)
        return False
    if item["confidence"] == "not_enough":
        say("  %s skipped: not enough data" % name)
        return False
    is_direct = "delta_wr_direct" in item
    if not is_direct and item["feature"] not in D.GOOD_DIRECTION and not item["feature"].startswith("duel_"):
        say("  %s skipped: no known good direction" % name)
        return False
    d = item["importance_d"]
    if item["module"] == "profile":
        d = effective_d(item["role"], item["feature"], d, lead_coefs, status)
    item["d_used"] = d
    if is_direct:
        item["delta_wr"] = item["delta_wr_direct"]          # module stat already in win-rate points
        item["z"] = None
        item["zsign"] = sign_of(item["delta_wr"])
    else:
        item["delta_wr"] = delta_wr_points(d, item["z_oriented"])
        item["z"] = item["z_oriented"]
        item["zsign"] = sign_of(item["z_oriented"])
    if item["zsign"] > 0:
        item["conf"] = 1.0 - item["p_bad"]
    elif item["zsign"] < 0:
        item["conf"] = item["p_bad"]
    else:
        item["conf"] = 0.0
    omega = (item["role_games"] / float(main_games)) ** 0.5
    item["score"] = abs(item["delta_wr"]) * item["conf"] * item["kappa"] * omega
    item["is_general_item"] = False
    return True


def prepare_general_item(item):
    """General items already carry z, delta_wr and conf; add sign, kappa and score (omega = 1)."""
    item["zsign"] = sign_of(item["z"])
    kappa = D.KAPPA_HABIT
    if item["feature"] == "lead_14":
        kappa = D.KAPPA_OUTCOME          # a lead is a result of habits, not a habit
    item["kappa"] = kappa
    item["score"] = abs(item["delta_wr"]) * item["conf"] * kappa
    item["is_general_item"] = True


def assign_tier(item):
    """
    confirmed: validated AND conf >= 0.8 AND |delta_wr| >= 1.0
    likely:    conf >= 0.65 AND |z| >= 0.2 (exploratory is allowed)
    relative:  everything else with n >= 20 games      (None if even that fails)
    """
    z_abs = abs(item["z"]) if item["z"] is not None else 1.0       # direct module stats have no z; they are in pp
    if item["validated"] and item["conf"] >= CONFIRMED_CONF and abs(item["delta_wr"]) >= D.MIN_DELTA_WR_PP:
        return "confirmed"
    if item["conf"] >= LIKELY_CONF and z_abs >= LIKELY_Z:
        return "likely"
    if item["n"] >= RELATIVE_MIN_GAMES:
        return "relative"
    return None


def explain_candidate(item):
    parts = []
    if item.get("per_role"):
        parts.append("z per role: " + G.format_roles(item["per_role"]))
    if item.get("agree_text"):
        parts.append("agree %s%s" % (item["agree_text"], " (general)" if item["is_general"] else " (not general)"))
    z_text = "n/a"
    if item["z"] is not None:
        z_text = "%+.2f" % item["z"]
    where = item["role"] if item["role"] else "ALL"
    say("  %s [%s] z %s delta_wr %+.1f conf %.2f validated %s -> tier %s, score %.2f%s"
        % (item["feature"], where, z_text, item["delta_wr"], item["conf"], item["validated"], item["tier"],
           item["score"], ("; " + "; ".join(parts)) if parts else ""))


def fill_slots(candidates, sign, limit, used, skip_fn, general_first):
    """
    One slot group.  Tier order: confirmed, then likely, then relative.
      confirmed / likely : right sign, sorted by score (high first)
      relative           : sign ignored; pros sort by z_rel high first, cons by z_rel low first
    `used` holds keys already listed in the opposite group (or this one): no item appears twice.
    """
    chosen = []
    for tier in ["confirmed", "likely"]:
        pool = []
        for c in candidates:
            if c["tier"] != tier or c["zsign"] != sign:
                continue
            if item_key(c) in used or skip_fn(c):
                continue
            if general_first and not c["is_general"]:
                continue                          # a feature that does not hold across roles is not a general item
            pool.append(c)
        pool.sort(key=lambda x: x["score"], reverse=True)
        for c in pool:
            if len(chosen) >= limit:
                break
            chosen.append(c)
            used.add(item_key(c))
            say("  %s slot (%s): %s %s" % ("pro" if sign > 0 else "con", tier, c["feature"], c["role"]))
        if len(chosen) >= limit:
            return chosen

    # relative tier: sign of z is ignored
    pool = []
    for c in candidates:
        if item_key(c) in used or skip_fn(c):
            continue
        if c["z_rel"] is None:
            continue
        if general_first:
            # general slots must not stay empty: relative items first; features that do not hold across roles only
            # as a last resort (they carry the same honest 'relative' badge)
            if c["tier"] != "relative" and c["is_general"]:
                continue
        else:
            if c["tier"] != "relative":
                continue
        pool.append(c)
    for pass_number in [0, 1]:
        part = []
        for c in pool:
            is_general_flag = c.get("is_general", True)
            if general_first and ((pass_number == 0) != is_general_flag):
                continue
            if not general_first and pass_number == 1:
                continue
            part.append(c)
        if sign > 0:
            part.sort(key=lambda x: x["z_rel"], reverse=True)
        else:
            part.sort(key=lambda x: x["z_rel"])
        for c in part:
            if len(chosen) >= limit:
                break
            if item_key(c) in used:
                continue
            c["tier"] = "relative"
            chosen.append(c)
            used.add(item_key(c))
            say("  %s slot (relative): %s %s z_rel %+.2f" % ("pro" if sign > 0 else "con", c["feature"], c["role"], c["z_rel"]))

    # last resort for general slots (never empty): any unused general feature, ranked by z_rel, badged relative
    if general_first and len(chosen) < limit:
        rest = []
        for c in candidates:
            if item_key(c) in used or skip_fn(c) or c["z_rel"] is None:
                continue
            rest.append(c)
        if sign > 0:
            rest.sort(key=lambda x: x["z_rel"], reverse=True)
        else:
            rest.sort(key=lambda x: x["z_rel"])
        for c in rest:
            if len(chosen) >= limit:
                break
            c["tier"] = "relative"
            chosen.append(c)
            used.add(item_key(c))
            say("  %s slot (last resort, relative): %s z_rel %+.2f" % ("pro" if sign > 0 else "con", c["feature"], c["z_rel"]))
    return chosen


def general_name_of(item):
    """The general feature a role item belongs to (None when it is a role-only stat)."""
    if item["feature"] in G.MODULE_GENERAL:
        return item["feature"]
    return G.general_name_for_column(item["feature"])


def build_general_candidates(game_rows, status, cards):
    """General items from game rows (cross-role z) and from module cards with scope ALL (duels)."""
    items = []
    if game_rows is not None:
        items = G.all_general(game_rows, status)
    for card in cards:
        if card["role"] != "ALL":
            continue
        inputs = []
        if card.get("takeaway_inputs") is not None:
            inputs.append(card["takeaway_inputs"])
        for extra in card.get("takeaway_inputs_extra", []):
            inputs.append(extra)
        for raw in inputs:
            item = module_general_item(raw, cards)
            if item is not None:
                items.append(item)
    return items


def module_general_item(raw, cards):
    """Turn a scope-ALL module input into a general item; the per-role breakdown comes from that module's role cards."""
    feature = raw["feature"]
    if feature not in G.MODULE_GENERAL:
        return None
    breakdown = []
    voters = 0
    agreeing = 0
    z_all = raw["z_oriented"]
    for card in cards:
        if card["role"] == "ALL":
            continue
        inputs = []
        if card.get("takeaway_inputs") is not None:
            inputs.append(card["takeaway_inputs"])
        for extra in card.get("takeaway_inputs_extra", []):
            inputs.append(extra)
        for other in inputs:
            if other["feature"] != feature:
                continue
            breakdown.append({"role": other["role"], "n": other["n"], "z": other["z_oriented"]})
            if other["n"] >= G.MIN_ROLE_N:
                voters += 1
                if sign_of(other["z_oriented"]) == sign_of(z_all):
                    agreeing += 1
    agree = 0.0
    if voters > 0:
        agree = agreeing / float(voters)
    is_general = voters > 0 and agree >= G.AGREE_CUTOFF
    per_role = {}
    for b in breakdown:
        per_role[b["role"]] = {"n": b["n"], "z": b["z"], "my_value": 0.0, "pool_value": 0.0}
    exceptions = []
    if is_general:
        for b in breakdown:
            if b["n"] >= G.MIN_ROLE_N and sign_of(b["z"]) != sign_of(z_all) and abs(b["z"]) >= G.EXCEPTION_Z:
                exceptions.append(b["role"])
    d = raw["importance_d"]
    delta_wr = delta_wr_points(d, z_all)
    if z_all > 0:
        conf = 1.0 - raw["p_bad"]
    else:
        conf = raw["p_bad"]
    item = {
        "kind": "general", "module": "duels", "feature": feature, "role": None, "z": z_all, "agree": agree,
        "agree_text": "%d/%d" % (agreeing, voters), "is_general": is_general, "d_gen": d, "delta_wr": delta_wr,
        "conf": conf, "validated": raw["validated"], "n": raw["n"], "per_role": per_role,
        "role_breakdown": breakdown, "exceptions": exceptions, "my_value": raw["my_value"], "pool_value": 0.0,
        "raw_wr": raw.get("raw_wr", 0.0),
    }
    say("%s: z per role %s | z_all %+.2f agree %d/%d -> %s" % (
        feature, ", ".join("%s %+.2f" % (b["role"], b["z"]) for b in breakdown), z_all, agreeing, voters,
        "GENERAL" if is_general else "not general"))
    return item


def build_role_candidates(cards, game_rows, status, main_games, lead_coefs):
    """Profile items for every (role, feature) with enough games, plus the module items from the cards."""
    raw_items = []
    if game_rows is not None:
        raw_items = G.role_candidates(game_rows, status)
        for card in collect_items(cards):
            if card["module"] != "profile":
                raw_items.append(card)
    else:
        raw_items = collect_items(cards)
    out = []
    for item in raw_items:
        if item["module"] == "profile" and item["feature"] == "duel_score_shrunk_14":
            continue
        if item["role"] == "ALL":
            continue
        if prepare_role_item(item, main_games, lead_coefs, status):
            out.append(item)
    # relative z: the stat against the mean z of the same role's own stats
    by_role = {}
    for item in out:
        if item["module"] == "profile":
            by_role.setdefault(item["role"], []).append(item)
    for role in by_role:
        G.add_relative_z(by_role[role])
    for item in out:
        if "z_rel" not in item:
            item["z_rel"] = None
        item["tier"] = assign_tier(item)
        item["is_general"] = False
        explain_candidate_role(item)
    return out


def explain_candidate_role(item):
    item["agree"] = None
    item["agree_text"] = None
    item["is_general"] = False
    explain_candidate(item)


def build_takeaways(cards, main_role, role_game_counts, lead_coefs, status, game_rows=None):
    """
    Fixed slots: general pros 2, general cons 2, role pros up to 3, role cons up to 3.
    Returns {"general_pro": [...], "general_con": [...], "role_pro": [...], "role_con": [...], "items": [...],
             "session_rule": ...}
    """
    main_games = role_game_counts.get(main_role, 1)
    say("== general candidates")
    general_items = build_general_candidates(game_rows, status, cards)
    kept_general = []
    for item in general_items:
        prepare_general_item(item)
        kept_general.append(item)
    average = G.add_relative_z(kept_general)
    say("mean z over %d general features: %+.2f" % (len(kept_general), average))
    for item in kept_general:
        item["tier"] = assign_tier(item)
        explain_candidate(item)

    say("== role candidates")
    role_items = build_role_candidates(cards, game_rows, status, main_games, lead_coefs)

    say("== filling slots")
    used_general = set()
    gen_pro = fill_slots(kept_general, 1, GENERAL_SLOTS, used_general, lambda c: False, True)
    gen_con = fill_slots(kept_general, -1, GENERAL_SLOTS, used_general, lambda c: False, True)
    for item in gen_pro:
        item["group"] = "general_pro"
    for item in gen_con:
        item["group"] = "general_con"

    # dedup: a role item is skipped when the same general feature is listed with the same sign
    listed = {}
    for item in gen_pro:
        listed[item["feature"]] = 1
    for item in gen_con:
        listed[item["feature"]] = -1

    def same_sign_as_general(c):
        name = general_name_of(c)
        if name is None or name not in listed:
            return False
        return listed[name] == c["zsign"]

    # exceptions come first in their group: the general title says "except Jungle", so the role item must be there
    forced_pro = []
    forced_con = []
    for item in gen_pro + gen_con:
        for role in item.get("exceptions", []):
            for c in role_items:
                if c["role"] != role or general_name_of(c) != item["feature"]:
                    continue
                c["exception_of"] = item["feature"]
                say("exception: %s %s goes against general %s" % (c["feature"], role, item["feature"]))
                if c["zsign"] > 0:
                    forced_pro.append(c)
                else:
                    forced_con.append(c)
    used_role = set()
    role_pro = []
    for c in forced_pro:
        if len(role_pro) < ROLE_SLOTS and item_key(c) not in used_role:
            role_pro.append(c)
            used_role.add(item_key(c))
    role_con = []
    for c in forced_con:
        if len(role_con) < ROLE_SLOTS and item_key(c) not in used_role:
            role_con.append(c)
            used_role.add(item_key(c))
    more = fill_slots(role_items, 1, ROLE_SLOTS - len(role_pro), used_role, same_sign_as_general, False)
    role_pro = role_pro + more
    more = fill_slots(role_items, -1, ROLE_SLOTS - len(role_con), used_role, same_sign_as_general, False)
    role_con = role_con + more

    # combo rules run after filling
    role_pro, role_con = apply_combos(role_pro, role_con, cards)
    tier_rank = {"confirmed": 0, "likely": 1, "relative": 2}
    role_pro.sort(key=lambda x: (tier_rank[x["tier"]], -x["score"]))
    role_con.sort(key=lambda x: (tier_rank[x["tier"]], -x["score"]))
    gen_pro.sort(key=lambda x: (tier_rank[x["tier"]], -x["score"]))
    gen_con.sort(key=lambda x: (tier_rank[x["tier"]], -x["score"]))
    for item in role_pro:
        item["group"] = "role_pro"
    for item in role_con:
        item["group"] = "role_con"

    # session rule goes to the top of Improve when a tilt label exists
    session_rule = None
    for card in cards:
        if card["module"] == "session_tilt" and card.get("session_rule") and card["confidence"] == "confirmed":
            session_rule = card["session_rule"]
            say("session rule added: " + session_rule)

    result = {"general_pro": [], "general_con": [], "role_pro": [], "role_con": [], "items": [],
              "session_rule": session_rule}
    for group, items in [("general_pro", gen_pro), ("general_con", gen_con), ("role_pro", role_pro),
                         ("role_con", role_con)]:
        for item in items:
            rendered = render_slot_item(item, group, main_role)
            result[group].append(rendered)
            result["items"].append(rendered)
    return result


def render_slot_item(item, group, main_role):
    """The output row for one slot (spec step 6)."""
    tier = item["tier"]
    if item["is_general_item"]:
        title, description = TT.write_general_text(item, group)
        breakdown = []
        for b in item["role_breakdown"]:
            breakdown.append({"role": b["role"], "n": b["n"], "z": round(b["z"], 2)})
        role = None
        agree = round(item["agree"], 2)
    else:
        direction = "keep" if group.endswith("_pro") else "improve"
        if "combo_title" in item:
            title = item["combo_title"]
            description = item["combo_description"]
            if item["role"] != main_role:
                description += " (not your main role)"
        elif tier == "relative" and item["zsign"] != TT.slot_sign(group):
            unit = D.FEATURE_UNIT.get(item["feature"], item["feature"])
            title, description = TT.neutral_text(unit, item["zsign"], group, D.ROLE_LABEL.get(item["role"], item["role"]), item["z"] or 0.0)
        else:
            info = dict(item)
            if item["feature"] in ("duel_selection", "duel_execution"):
                info = duel_text_fields(info)
            title, description = TT.write_text(info, direction, main_role)
            if tier == "relative":
                description += TT.RELATIVE_PRO if direction == "keep" else TT.RELATIVE_CON
        if item.get("exception_of"):
            title = title + " (exception)"
        z_value = item["z"] if item["z"] is not None else 0.0
        breakdown = [{"role": item["role"], "n": item["n"], "z": round(z_value, 2)}]
        role = item["role"]
        agree = None
    z_rel = item.get("z_rel")
    return {
        "group": group, "feature": item["feature"], "role": role,
        "role_label": D.ROLE_LABEL.get(role, "All roles") if role else "All roles",
        "off_role": bool(role) and role != main_role,
        "title": title, "description": description, "tier": tier, "badge": TT.badge_for(tier, group),
        "z": None if item["z"] is None else round(item["z"], 2),
        "z_rel": None if z_rel is None else round(z_rel, 2),
        "delta_wr": round(item["delta_wr"], 1), "conf": round(item["conf"], 2), "agree": agree,
        "score": round(item["score"], 2), "role_breakdown": breakdown,
    }


def render_item(item, kind, main_role):
    direction = "keep" if item["delta_wr"] > 0 else "improve"
    if "combo_title" in item:
        title = item["combo_title"]
        description = item["combo_description"]
        if item["role"] != main_role:
            description += " (not your main role)"
    else:
        info = dict(item)
        write_info = info
        if item["feature"] in ("duel_selection", "duel_execution"):
            write_info = duel_text_fields(info)
        title, description = TT.write_text(write_info, direction, main_role)
    return {
        "title": title,
        "description": description,
        "role": item["role"],
        "role_label": D.ROLE_LABEL.get(item["role"], item["role"]),
        "off_role": item["role"] != main_role,
        "feature": item["feature"],
        "delta_wr": round(item["delta_wr"], 1),
        "score": round(item["score"], 2),
        "confidence": round(item.get("conf", 0.0), 2),
        "basis": "%s, z = %+.2f, d = %.2f, ΔWR = %+.1f pp" % (
            item["feature"], item["z_oriented"], item.get("d_used", item["importance_d"]), item["delta_wr"]),
        "tag": item.get("watch_reason") if kind == "watch" else None,
    }


def duel_text_fields(item):
    """The duel text needs raw win rate and the pp parts; they live on the card the item came from."""
    card = item.get("raw_wr_source")
    info = dict(item)
    info["raw_wr"] = item.get("raw_wr", 0.0)
    if item["feature"] == "duel_selection":
        info["sel_pp"] = item["my_value"]
    else:
        info["exe_pp"] = item["my_value"]
    return info


def basis_text(item):
    if "delta_wr_direct" in item:
        return "%s, \u0394WR = %+.1f pp (measured directly)" % (item["feature"], item["delta_wr"])
    return "%s, z = %+.2f, d = %.2f, \u0394WR = %+.1f pp" % (
        item["feature"], item["z_oriented"], item.get("d_used", item["importance_d"]), item["delta_wr"])
