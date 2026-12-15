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
# Audit: records every candidate and the gate that stopped it (no effect on scoring)
# ---------------------------------------------------------------------------
AUDIT_ROWS = []
AUDIT_INFO = {}
SUSPICIOUS_D = 0.5            # implied d above this is flagged
SUSPICIOUS_DELTA = 12.0       # |delta_wr| above this (pp) is flagged


def pass_text(flag):
    if flag is None:
        return "n/a"
    if flag:
        return "pass"
    return "fail"


def audit_row(item, module, feature, role, reason, status="dropped"):
    """One audit row.  item may be None (dropped before it had numbers)."""
    row = {"module": module, "feature": feature, "role": role if role else "ALL", "status": status, "reason": reason,
           "z": None, "d": None, "d_source": "", "implied_d": None, "delta_wr": None, "conf": None,
           "conf_method": "", "tier": None, "score": None, "group": "", "suspicious": False,
           "d_inc": None, "d_inc_lo": None, "d_inc_hi": None, "val_ci": "", "val_null": "", "val_time": "",
           "val_inc": "", "validated": "", "redundant": "", "concept": "", "own_p": None, "own_n": None,
           "own_time": "", "passed_direction": True, "note": ""}
    if item is not None:
        if item.get("z") is not None:
            row["z"] = item["z"]
        elif item.get("z_oriented") is not None:
            row["z"] = item["z_oriented"]
        if item.get("d_used") is not None:
            row["d"] = item["d_used"]
        elif item.get("d_gen") is not None:
            row["d"] = item["d_gen"]
        elif item.get("importance_d") is not None:
            row["d"] = item["importance_d"]
        row["delta_wr"] = item.get("delta_wr")
        row["conf"] = item.get("conf")
        row["conf_method"] = item.get("conf_method", "legacy_p_bad")
        row["d_source"] = item.get("d_source", "")
        row["tier"] = item.get("tier")
        row["score"] = item.get("score")
        if item.get("validated") is not None:
            row["validated"] = "yes" if item["validated"] else "no"
        own = item.get("own")
        if own is not None:
            row["own_p"] = own["p"]
            row["own_n"] = own["n"]
            row["own_time"] = pass_text(own["time"])
        val = item.get("val")
        if val is not None:
            row["d_inc"] = val.get("d_inc")
            row["d_inc_lo"] = val.get("d_inc_lo")
            row["d_inc_hi"] = val.get("d_inc_hi")
            row["val_ci"] = pass_text(val.get("ci"))
            row["val_null"] = pass_text(val.get("null"))
            row["val_time"] = pass_text(val.get("time"))
            row["val_inc"] = pass_text(val.get("inc"))
        if row["delta_wr"] is not None and row["z"] is not None and row["z"] != 0:
            row["implied_d"] = abs(row["delta_wr"]) / (25.0 * abs(row["z"]))
        flag = False
        if row["implied_d"] is not None and row["implied_d"] > SUSPICIOUS_D:
            flag = True
        if row["delta_wr"] is not None and abs(row["delta_wr"]) > SUSPICIOUS_DELTA:
            flag = True
        row["suspicious"] = flag
    if reason in ("style", "not_enough", "direction", "no_general_path", "dedup_profile"):
        row["passed_direction"] = False
    AUDIT_ROWS.append(row)
    return row


def tier_fail_reason(item):
    """Why assign_tier returned None."""
    if item["conf"] < LIKELY_CONF:
        return "conf"
    if item["z"] is not None and abs(item["z"]) < LIKELY_Z:
        return "min_z"
    return "small_n"


def confirmed_blocker(item):
    """For an item that is not 'confirmed': which confirmed rule it failed first (shown in the note column)."""
    if item["tier"] == "confirmed":
        return ""
    if item.get("conf_method") != "match_bootstrap":
        return "conf_method"
    if item.get("redundant"):
        return "explained_by_lead"
    if not item["validated"]:
        return "not_validated"
    if item["conf"] < CONFIRMED_CONF:
        return "conf"
    if abs(item["delta_wr"]) < D.MIN_DELTA_WR_PP:
        return "min_delta"
    return ""


def attach_deduped_to_general(role_items, role_slots, general_slots, listed):
    """
    A role item dropped because a general item lists the same feature with the same sign is not lost: its numbers go
    into that general item's role_breakdown (z, delta_wr in pp, conf, tier), so the UI can still show them.
    """
    taken = set()
    for c in role_slots:
        taken.add(item_key(c))
    for c in role_items:
        name = general_name_of(c)
        if name is None or name not in listed or listed[name] != c["zsign"]:
            continue
        if item_key(c) in taken:
            continue
        for g in general_slots:
            if g["feature"] != name:
                continue
            entry = None
            for b in g["role_breakdown"]:
                if b["role"] == c["role"]:
                    entry = b
            if entry is None:
                entry = {"role": c["role"], "n": c["n"], "z": c["z"]}
                g["role_breakdown"].append(entry)
            entry["z"] = c["z"] if c["z"] is not None else entry.get("z")
            entry["delta_wr"] = c["delta_wr"]
            entry["conf"] = c["conf"]
            entry["tier"] = c["tier"]
            entry["from_feature"] = c["feature"]
            if c.get("n_events") is not None:
                entry["n_events"] = c["n_events"]
                entry["events_name"] = c.get("events_name")
            entry["note"] = "shown here because the general item already lists this feature"
            say("dedup: %s %s attached to general %s (z %s, %+.1f pp)" % (c["feature"], c["role"], name, c["z"], c["delta_wr"]))


def attach_related(candidates, chosen_items, listed):
    """
    Within a concept the best chosen item (highest score, same sign) hosts the others: every candidate of that concept
    that did not get a slot is attached to the host as a 'related' row (shown in role_breakdown).
    Role items already attached to a general item by the dedup rule are not repeated.
    """
    chosen_keys = set()
    for c in chosen_items:
        chosen_keys.add((item_key(c), c["is_general_item"]))
    hosts = {}
    for c in chosen_items:
        key = (concept_of_item(c), c["zsign"])
        if key not in hosts or c["score"] > hosts[key]["score"]:
            hosts[key] = c
    for c in candidates:
        if (item_key(c), c["is_general_item"]) in chosen_keys or c.get("tier") is None:
            continue
        host = hosts.get((concept_of_item(c), c["zsign"]))
        if host is None:
            continue
        name = general_name_of(c)
        if not c["is_general_item"] and name is not None and name in listed and listed[name] == c["zsign"]:
            continue
        where = c["role"] if c["role"] else "ALL"
        host.setdefault("related", []).append({
            "role": where, "n": c["n"], "z": c["z"], "delta_wr": c["delta_wr"], "conf": c["conf"], "tier": c["tier"],
            "related": True, "from_feature": c["feature"]})
        c["related_to"] = host["feature"]
        say("related: %s %s attached to %s" % (c["feature"], where, host["feature"]))


def audit_candidates(general_items, role_items, listed, final_keys, keys_before_combos, final_items):
    """After slot filling: one row per surviving candidate, with group or the reason it did not get a slot."""
    taken_concepts = set()
    for c in final_items:
        taken_concepts.add((concept_of_item(c), c["zsign"], c["is_general_item"]))
    for kind, items in [("general", general_items), ("role", role_items)]:
        for item in items:
            key = item_key(item)
            module = item["module"]
            role = item["role"]
            if key in final_keys:
                reason = ""
                status = "slot"
            elif kind == "role" and general_name_of(item) in listed and listed[general_name_of(item)] == item["zsign"]:
                reason = "dedup"
                status = "dropped"
            elif item["tier"] is None:
                reason = tier_fail_reason(item)
                status = "dropped"
            elif key in keys_before_combos:
                reason = "dedup"                      # merged into a combo takeaway
                status = "dropped"
            elif (concept_of_item(item), item["zsign"], kind == "general") in taken_concepts:
                reason = "concept_cap"                # the concept already has an item of that sign in the group
                status = "dropped"
            elif kind == "general" and not item["is_general"]:
                reason = "not_general"
                status = "dropped"
            else:
                reason = "slot_full"
                status = "dropped"
            row = audit_row(item, module, item["feature"], role, reason, status)
            row["note"] = confirmed_blocker(item)
            row["concept"] = concept_of_item(item)
            row["redundant"] = "yes" if item.get("redundant") else "no"
            if item.get("related_to"):
                row["note"] = (row["note"] + " related_to:" + item["related_to"]).strip()
            if key in final_keys:
                row["group"] = final_keys[key]


def audit_tables(module_names):
    """Per-module funnel table (list of dicts), in module order."""
    table = []
    for name in module_names:
        line = {"module": name, "candidates": 0, "passed_direction": 0, "confirmed": 0, "likely": 0, "relative": 0,
                "slots": 0, "groups": []}
        for row in AUDIT_ROWS:
            if row["module"] != name:
                continue
            line["candidates"] += 1
            if row["passed_direction"]:
                line["passed_direction"] += 1
            if row["tier"] == "confirmed":
                line["confirmed"] += 1
            if row["tier"] == "likely":
                line["likely"] += 1
            if row["tier"] == "relative":
                line["relative"] += 1
            if row["status"] == "slot":
                line["slots"] += 1
                if row["group"] not in line["groups"]:
                    line["groups"].append(row["group"])
        table.append(line)
    return table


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
        if D.is_deduped(item["feature"]):
            say("  skipped: " + D.DEDUPED_FEATURES[item["feature"]])
            continue
        is_direct = "delta_wr_direct" in item
        if not is_direct and item["feature"] not in D.GOOD_DIRECTION:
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
RELATED_SHOWN = 3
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


def item_conf(item, z):
    """
    Confidence that the stat really sits on its side.  Items with conf_value (match-level bootstrap, one shared
    function in stats_toolkit) use it directly; older items derive it from p_bad.
    """
    if item.get("conf_value") is not None:
        return item["conf_value"]
    if z > 0:
        return 1.0 - item["p_bad"]
    if z < 0:
        return item["p_bad"]
    return 0.0


def prepare_role_item(item, main_games, lead_coefs, status):
    """
    Adds z, zsign, d_used, delta_wr, conf, score to a role-level item.  Returns False when the item can never be shown
    (style trait, not enough data, no known direction).
    """
    name = item["feature"] + " " + item["role"]
    if item.get("is_style_trait"):
        say("  %s skipped: style trait" % name)
        audit_row(item, item["module"], item["feature"], item["role"], "style")
        return False
    if item["confidence"] == "not_enough":
        say("  %s skipped: not enough data" % name)
        audit_row(item, item["module"], item["feature"], item["role"], "not_enough")
        return False
    is_direct = "delta_wr_direct" in item
    if not is_direct and item["feature"] not in D.GOOD_DIRECTION:
        say("  %s skipped: no known good direction" % name)
        audit_row(item, item["module"], item["feature"], item["role"], "direction")
        return False
    d = item["importance_d"]
    if item["module"] == "profile":
        own_d = d
        d = effective_d(item["role"], item["feature"], d, lead_coefs, status)
        if d != own_d:
            item["d_source"] = "effective_d: |beta(habit -> lead)| * d(lead -> win)"
    item["d_used"] = d
    if is_direct:
        item["delta_wr"] = item["delta_wr_direct"]          # module stat already in win-rate points
        item["z"] = None
        item["zsign"] = sign_of(item["delta_wr"])
    else:
        item["delta_wr"] = delta_wr_points(d, item["z_oriented"])
        item["z"] = item["z_oriented"]
        item["zsign"] = sign_of(item["z_oriented"])
    item["conf"] = item_conf(item, item["z"] if item["z"] is not None else item["delta_wr"])
    if "conf_method" not in item:
        item["conf_method"] = "legacy_p_bad"
    omega = (item["role_games"] / float(main_games)) ** 0.5
    item["score"] = abs(item["delta_wr"]) * item["conf"] * item["kappa"] * omega
    item["is_general_item"] = False
    item["concept"] = concept_of_item(item)
    return True


def prepare_general_item(item):
    """General items already carry z, delta_wr and conf; add sign, kappa and score (omega = 1)."""
    if item["z"] is not None:
        item["zsign"] = sign_of(item["z"])
    else:
        item["zsign"] = sign_of(item["delta_wr"])        # measured directly in pp, no z
    kappa = D.KAPPA_HABIT
    if item["feature"] == "lead_14":
        kappa = D.KAPPA_OUTCOME          # a lead is a result of habits, not a habit
    if item.get("kappa") is not None:
        kappa = item["kappa"]            # per-game metrics carry their own kappa (outcome-like: 1.0 only if validated)
    item["kappa"] = kappa
    item["score"] = abs(item["delta_wr"]) * item["conf"] * kappa
    item["is_general_item"] = True
    item["concept"] = concept_of_item(item)


def assign_tier(item):
    """
    confirmed: validated AND conf >= 0.8 AND |delta_wr| >= 1.0
    likely:    conf >= 0.65 AND |z| >= 0.2 (exploratory is allowed)
    relative:  everything else with n >= 20 games      (None if even that fails)
    """
    if item.get("own_tier") is not None:
        return item["own_tier"]              # metrics that exist only in my games use the shuffle test
    z_abs = abs(item["z"]) if item["z"] is not None else 1.0       # direct module stats have no z; they are in pp
    solid_conf = item.get("conf_method") == "match_bootstrap"      # only the match-level bootstrap can confirm
    if solid_conf and not item.get("redundant") and item["validated"] and item["conf"] >= CONFIRMED_CONF and abs(item["delta_wr"]) >= D.MIN_DELTA_WR_PP:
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


def concept_of_item(item):
    """Concept of a role item (its feature) or of a general item (the column it is built from)."""
    if item.get("concept") is not None:
        return item["concept"]
    feature = item["feature"]
    if feature in G.GENERAL_FEATURES:
        feature = G.GENERAL_FEATURES[feature]["TOP"]
    return D.concept_of(feature)


def fill_slots(candidates, sign, limit, used, skip_fn, general_first, concept_counts=None):
    """
    One slot group.  Tier order: confirmed, then likely, then relative.
      confirmed / likely : right sign, best adjusted score first
      relative           : sign ignored; pros sort by z_rel high first, cons by z_rel low first
    `used` holds keys already listed in the opposite group (or this one): no item appears twice.
    Concepts (definitions.CONCEPTS): hard cap of ONE item per concept in this group; soft penalty
      score_adj = score * 0.5 ** k, k = items of that concept already picked in ANY group (concept_counts is shared
      between the four calls).
    """
    if concept_counts is None:
        concept_counts = {}
    chosen = []
    group_concepts = set()

    def take(c, tier_name, how):
        c["tier"] = tier_name
        chosen.append(c)
        used.add(item_key(c))
        group_concepts.add(concept_of_item(c))
        concept_counts[concept_of_item(c)] = concept_counts.get(concept_of_item(c), 0) + 1
        say("  %s slot (%s): %s %s %s" % ("pro" if sign > 0 else "con", how, c["feature"], c["role"],
                                          "concept " + concept_of_item(c)))

    def adjusted(c):
        return c["score"] * (0.5 ** concept_counts.get(concept_of_item(c), 0))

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
        while len(chosen) < limit:
            best = None
            for c in pool:
                if item_key(c) in used or concept_of_item(c) in group_concepts:
                    continue
                if best is None or adjusted(c) > adjusted(best):
                    best = c
            if best is None:
                break
            take(best, tier, tier)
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
            if item_key(c) in used or concept_of_item(c) in group_concepts:
                continue
            take(c, "relative", "relative z_rel %+.2f" % c["z_rel"])

    # last resort for general slots (never empty): any unused general feature, ranked by z_rel, badged relative
    if general_first and len(chosen) < limit:
        rest = []
        for c in candidates:
            if item_key(c) in used or skip_fn(c) or c["z_rel"] is None:
                continue
            if concept_of_item(c) in group_concepts:
                continue
            rest.append(c)
        if sign > 0:
            rest.sort(key=lambda x: x["z_rel"], reverse=True)
        else:
            rest.sort(key=lambda x: x["z_rel"])
        for c in rest:
            if len(chosen) >= limit:
                break
            if concept_of_item(c) in group_concepts:
                continue
            take(c, "relative", "last resort, relative z_rel %+.2f" % c["z_rel"])
    return chosen


def general_name_of(item):
    """The general feature a role item belongs to (None when it is a role-only stat)."""
    return G.general_name_for_column(item["feature"])


def build_general_candidates(game_rows, status, cards, extra_general=None):
    """
    General items: every general feature computed from the per-game columns (cross-role z, agreement, d_gen), plus
    the ready-made items of metrics that have no pooled rows (extra_general).
    """
    items = []
    if game_rows is not None:
        items = G.all_general(game_rows, status)
    if extra_general is not None:
        for item in extra_general:
            items.append(dict(item))
    return items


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
        if D.is_deduped(item["feature"]):
            audit_row(item, item["module"], item["feature"], item["role"], "dedup_profile")
            continue
        if item["role"] == "ALL":
            continue
        if prepare_role_item(item, main_games, lead_coefs, status):
            if item.get("blocked"):
                say("  %s %s skipped: %s" % (item["feature"], item["role"], item["blocked"]))
                audit_row(item, item["module"], item["feature"], item["role"], item["blocked"])
                continue
            out.append(item)
    # relative z: the stat against the mean z of the same role's own stats
    by_role = {}
    for item in out:
        if item.get("kind") == "role":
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


def build_takeaways(cards, main_role, role_game_counts, lead_coefs, status, game_rows=None, extra_general=None):
    """
    Fixed slots: general pros 2, general cons 2, role pros up to 3, role cons up to 3.
    Returns {"general_pro": [...], "general_con": [...], "role_pro": [...], "role_con": [...], "items": [...],
             "session_rule": ...}
    """
    main_games = role_game_counts.get(main_role, 1)
    del AUDIT_ROWS[:]
    AUDIT_INFO.clear()
    for card in cards:
        info = AUDIT_INFO.setdefault(card["module"], {"cards": 0, "with_inputs": 0})
        info["cards"] += 1
        if card.get("takeaway_inputs") is not None or card.get("takeaway_inputs_extra"):
            info["with_inputs"] += 1
    say("== general candidates")
    general_items = build_general_candidates(game_rows, status, cards, extra_general)
    kept_general = []
    for item in general_items:
        prepare_general_item(item)
        if item.get("blocked"):
            say("%s skipped: %s" % (item["feature"], item["blocked"]))
            item["tier"] = None
            audit_row(item, item["module"], item["feature"], None, item["blocked"])
            continue
        kept_general.append(item)
    average = G.add_relative_z(kept_general)
    say("mean z over %d general features: %+.2f" % (len(kept_general), average))
    for item in kept_general:
        item["tier"] = assign_tier(item)
        explain_candidate(item)

    say("== role candidates")
    role_items = build_role_candidates(cards, game_rows, status, main_games, lead_coefs)
    for entry in G.SKIPPED:
        audit_row(None, "profile", entry["feature"], entry["role"], entry["reason"])

    say("== filling slots")
    used_general = set()
    concept_counts = {}                      # items picked per concept so far, across all four groups
    gen_pro = fill_slots(kept_general, 1, GENERAL_SLOTS, used_general, lambda c: False, True, concept_counts)
    gen_con = fill_slots(kept_general, -1, GENERAL_SLOTS, used_general, lambda c: False, True, concept_counts)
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
    forced_concepts = {"pro": set(), "con": set()}
    for c in forced_pro:
        if len(role_pro) < ROLE_SLOTS and item_key(c) not in used_role and c["concept"] not in forced_concepts["pro"]:
            role_pro.append(c)
            used_role.add(item_key(c))
            forced_concepts["pro"].add(c["concept"])
            concept_counts[c["concept"]] = concept_counts.get(c["concept"], 0) + 1
    role_con = []
    for c in forced_con:
        if len(role_con) < ROLE_SLOTS and item_key(c) not in used_role and c["concept"] not in forced_concepts["con"]:
            role_con.append(c)
            used_role.add(item_key(c))
            forced_concepts["con"].add(c["concept"])
            concept_counts[c["concept"]] = concept_counts.get(c["concept"], 0) + 1
    more = fill_slots(role_items, 1, ROLE_SLOTS - len(role_pro), used_role,
                      lambda c: same_sign_as_general(c) or c["concept"] in forced_concepts["pro"], False, concept_counts)
    role_pro = role_pro + more
    more = fill_slots(role_items, -1, ROLE_SLOTS - len(role_con), used_role,
                      lambda c: same_sign_as_general(c) or c["concept"] in forced_concepts["con"], False, concept_counts)
    role_con = role_con + more

    attach_deduped_to_general(role_items, role_pro + role_con, gen_pro + gen_con, listed)
    attach_related(kept_general + role_items, gen_pro + gen_con + role_pro + role_con, listed)
    keys_before_combos = set()
    for c in role_pro + role_con:
        keys_before_combos.add(item_key(c))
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

    final_keys = {}
    for group, items in [("general_pro", gen_pro), ("general_con", gen_con), ("role_pro", role_pro),
                         ("role_con", role_con)]:
        for item in items:
            final_keys[item_key(item)] = group
    audit_candidates(kept_general, role_items, listed, final_keys, keys_before_combos,
                     gen_pro + gen_con + role_pro + role_con)

    # session rule goes to the top of Improve when the session card has a rule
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
            entry = {"role": b["role"], "n": b["n"], "z": None if b["z"] is None else round(b["z"], 2)}
            if b.get("n_events") is not None:
                entry[b["events_name"]] = b["n_events"]          # e.g. n_duels: events next to the games count
            if "delta_wr" in b:
                entry["delta_wr"] = round(b["delta_wr"], 1)
                entry["conf"] = round(b["conf"], 2)
                entry["tier"] = b["tier"]
                entry["note"] = b["note"]
            breakdown.append(entry)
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
            title, description = TT.write_text(dict(item), direction, main_role)
            if tier == "relative":
                description += TT.RELATIVE_PRO if direction == "keep" else TT.RELATIVE_CON
        if item.get("exception_of"):
            title = title + " (exception)"
        z_value = item["z"] if item["z"] is not None else 0.0
        breakdown = [{"role": item["role"], "n": item["n"], "z": round(z_value, 2)}]
        if item.get("n_events") is not None:
            breakdown[0][item["events_name"]] = item["n_events"]
        role = item["role"]
        agree = None
    # related rows: the 3 with the largest |z| are shown, the rest are collapsed behind "+N more"
    related_rows = []
    for related in item.get("related", []):
        related_rows.append({"role": related["role"], "n": related["n"],
                             "z": None if related["z"] is None else round(related["z"], 2),
                             "delta_wr": round(related["delta_wr"], 1), "conf": round(related["conf"], 2),
                             "tier": related["tier"], "related": True, "from_feature": related["from_feature"]})
    related_rows.sort(key=lambda r: abs(r["z"]) if r["z"] is not None else 0.0, reverse=True)
    breakdown = breakdown + related_rows[:RELATED_SHOWN]
    related_hidden = related_rows[RELATED_SHOWN:]
    z_rel = item.get("z_rel")
    return {
        "group": group, "feature": item["feature"], "role": role,
        "role_label": D.ROLE_LABEL.get(role, "All roles") if role else "All roles",
        "off_role": bool(role) and role != main_role,
        "title": title, "description": description, "tier": tier, "badge": TT.badge_for(tier, group),
        "z": None if item["z"] is None else round(item["z"], 2),
        "z_rel": None if z_rel is None else round(z_rel, 2),
        "delta_wr": round(item["delta_wr"], 1), "conf": round(item["conf"], 2), "agree": agree,
        "score": round(item["score"], 2), "role_breakdown": breakdown, "related_hidden": related_hidden,
    }


def render_item(item, kind, main_role):
    direction = "keep" if item["delta_wr"] > 0 else "improve"
    if "combo_title" in item:
        title = item["combo_title"]
        description = item["combo_description"]
        if item["role"] != main_role:
            description += " (not your main role)"
    else:
        title, description = TT.write_text(dict(item), direction, main_role)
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


def basis_text(item):
    if "delta_wr_direct" in item:
        return "%s, \u0394WR = %+.1f pp (measured directly)" % (item["feature"], item["delta_wr"])
    return "%s, z = %+.2f, d = %.2f, \u0394WR = %+.1f pp" % (
        item["feature"], item["z_oriented"], item.get("d_used", item["importance_d"]), item["delta_wr"])
