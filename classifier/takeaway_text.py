"""
classifier/takeaway_text.py

Title + description templates for Takeaways, keyed by (feature, direction).
Rules: number in game units first, say what is normal, say why it matters in one short clause,
never claim cause.  Off-role items get a role chip and "(not your main role)" from the caller.
"""

from classifier import definitions as D

# (feature, "keep"/"improve") -> (title, description template)
# fields: {mine} {normal} {pct} {role} {unit}
TEMPLATES = {
    ("lane_lead_14", "keep"): (
        "Winning your lane",
        "You are ahead of your lane opponent at 14 minutes more than most {role} players ({pct} percentile). "
        "{role} players who lead at 14 tend to win more often."),
    ("lane_lead_14", "improve"): (
        "Stop falling behind in lane",
        "You are behind your lane opponent at 14 minutes more often than most {role} players ({pct} percentile). "
        "Players who are behind at 14 tend to win less often."),
    ("bot_lead_14", "keep"): (
        "Winning bot lane",
        "Your bot lane is ahead at 14 minutes more than most ({pct} percentile). Early gold leads tend to go with wins."),
    ("bot_lead_14", "improve"): (
        "Fix your bot lane starts",
        "Your bot lane is behind at 14 minutes more than most ({pct} percentile). Early gold deficits tend to go with losses."),
    ("jg_gold_diff_14", "keep"): (
        "Out-gold the enemy jungler",
        "You are ahead of the enemy jungler at 14 minutes more than most junglers. That extra gold tends to go with wins."),
    ("jg_gold_diff_14", "improve"): (
        "Keep pace with their jungler",
        "You are behind the enemy jungler at 14 minutes more than most junglers. Jungle gold gaps tend to go with losses."),
    ("cs_10", "keep"): (
        "Strong early farm",
        "You have about {mine} CS at 10 minutes; most {role} players have about {normal}. "
        "That extra gold is part of why you are usually ahead."),
    ("cs_10", "improve"): (
        "Farm faster early",
        "You have about {mine} CS at 10 minutes; most {role} players have about {normal}. "
        "Less farm means less gold and slower levels."),
    ("jg_cs_10", "keep"): (
        "Clear your jungle fast",
        "You have about {mine} CS at 10 minutes; most junglers have about {normal}. "
        "A faster clear means earlier levels and stronger first ganks."),
    ("jg_cs_10", "improve"): (
        "Farm faster as jungler",
        "You have about {mine} CS at 10 minutes as jungler; most junglers have about {normal} "
        "(you are around the {pct} percentile). That means slower levels and weaker first ganks, "
        "so try a full clear before looking for fights."),
    ("early_deaths_14", "keep"): (
        "Staying alive early",
        "You die about {mine} times before 14 minutes in {role}; most {role} players die about {normal}. "
        "Fewer early deaths keep your gold and lane time with you."),
    ("early_deaths_14", "improve"): (
        "Die less early",
        "You die about {mine} times before 14 minutes in {role}; most {role} players die about {normal}. "
        "Each early death gives the enemy gold and time on the map."),
    ("gank_deaths_14", "improve"): (
        "Track the enemy jungler",
        "You die to ganks about {mine} times before 14 minutes; most {role} players about {normal}. "
        "Each gank death hands over gold and tempo."),
    ("gank_deaths_14", "keep"): (
        "Hard to gank",
        "You die to ganks about {mine} times before 14 minutes; most {role} players about {normal}."),
    ("objective_costing_deaths_14", "improve"): (
        "Stay alive for objectives",
        "You have {mine} deaths before 14 minutes that came right before an enemy objective; "
        "most {role} players have {normal}. Dying just before dragons or towers tends to hand them over."),
    ("objective_costing_deaths_14", "keep"): (
        "Alive for objectives",
        "You have {mine} early deaths just before enemy objectives; most {role} players have {normal}."),
    ("plates_14", "keep"): (
        "Taking turret plates",
        "You take about {mine} plates by 14 minutes; most {role} players take about {normal}. "
        "Plates are early gold and tower pressure."),
    ("plates_14", "improve"): (
        "Take more turret plates",
        "You take about {mine} plates by 14 minutes; most {role} players take about {normal}. "
        "Plates are early gold you are leaving behind."),
    ("early_takedowns_14", "keep"): (
        "Early kill pressure",
        "You are in about {mine} kills or assists by 14 minutes; most {role} players about {normal}."),
    ("early_takedowns_14", "improve"): (
        "Join more early fights",
        "You are in about {mine} kills or assists by 14 minutes; most {role} players about {normal}."),
    ("roam_takedowns_14", "keep"): (
        "Roaming that pays off",
        "You get about {mine} roam takedowns by 14 minutes; most {role} players about {normal}."),
    ("roam_takedowns_14", "improve"): (
        "Roam more when the wave allows",
        "You get about {mine} roam takedowns by 14 minutes; most {role} players about {normal}."),
    ("tp_impact_14", "keep"): (
        "Using teleport well",
        "You get about {mine} teleport takedowns by 14 minutes; most {role} players about {normal}."),
    ("tp_impact_14", "improve"): (
        "Use teleport for fights",
        "You get about {mine} teleport takedowns by 14 minutes; most {role} players about {normal}."),
    ("duel_selection", "keep"): (
        "Picking your fights",
        "You win {raw_wr}% of your 1v1s, mostly because you take them when you have the level or gold edge "
        "(about {sel_pp} points of that). Keep taking fights you are ahead in."),
    ("duel_selection", "improve"): (
        "Take fewer duels from behind",
        "You often start 1v1s when you are behind in level or gold (about {sel_pp} points below even). "
        "Players who fight from behind tend to lose those fights."),
    ("duel_execution", "keep"): (
        "Winning duels you should not",
        "You win more 1v1s than your level and gold predict (about {exe_pp} points more). "
        "Your mechanics are doing extra work in fights."),
    ("duel_execution", "improve"): (
        "Losing even duels",
        "You win fewer 1v1s than your level and gold predict (about {exe_pp} points fewer). "
        "Even fights are slipping away."),
    ("lead_conversion", "keep"): (
        "Closing out your leads",
        "When you are ahead at 14 minutes you win about {mine}% of those games, more than the {normal}% the lead alone predicts. "
        "Players who convert leads like this tend to win more."),
    ("lead_conversion", "improve"): (
        "Turn leads into wins",
        "When you are ahead at 14 minutes you win about {mine}% of those games; the lead alone predicts {normal}%. "
        "Take towers and objectives while the lead is there."),
    ("fight_impact", "keep"): (
        "Showing up to fights",
        "Your team wins about {mine} points more than expected in fights you are in, versus {normal} without you. "
        "Keep joining the big fights."),
    ("fight_impact", "improve"): (
        "Fights go worse with you in them",
        "Your team wins about {mine} points less than expected in fights you are in, versus {normal} without you. "
        "Check where you start those fights."),
    ("duel_score_shrunk_14", "keep"): (
        "Winning early duels",
        "Your early 1v1 results are better than most {role} players ({pct} percentile)."),
    ("duel_score_shrunk_14", "improve"): (
        "Losing early duels",
        "Your early 1v1 results are worse than most {role} players ({pct} percentile)."),
}


def fmt_number(value, feature):
    if value is None:
        return "?"
    if feature in ("cs_10", "jg_cs_10", "lead_conversion"):
        return str(int(round(value)))
    return "%.1f" % value


def ordinal_pct(p):
    if p is None:
        return "?"
    n = int(round(p))
    if 10 <= n % 100 <= 20:
        suffix = "th"
    elif n % 10 == 1:
        suffix = "st"
    elif n % 10 == 2:
        suffix = "nd"
    elif n % 10 == 3:
        suffix = "rd"
    else:
        suffix = "th"
    return "%d%s" % (n, suffix)


def pct_phrase(item):
    """Percentile as a plain 'good side' number: for bad-direction stats flip to 'bottom x%'."""
    p = item.get("percentile")
    return ordinal_pct(p)


def write_text(item, direction, main_role):
    """Returns (title, description). direction is 'keep' or 'improve'."""
    feature = item["feature"]
    key = (feature, direction)
    if key not in TEMPLATES:
        return feature, "Players who do better on this tend to win more."
    title, template = TEMPLATES[key]
    role_name = D.ROLE_LABEL.get(item["role"], item["role"])
    fields = {
        "mine": fmt_number(item.get("my_value"), feature),
        "normal": fmt_number(item.get("pool_value"), feature),
        "pct": pct_phrase(item),
        "role": role_name,
        "raw_wr": "%.1f" % (item.get("raw_wr", 0.0) * 100.0),
        "sel_pp": "%.1f" % abs(item.get("sel_pp", 0.0)),
        "exe_pp": "%.1f" % abs(item.get("exe_pp", 0.0)),
    }
    description = template.format(**fields)
    if item["role"] != main_role:
        description = description + " (not your main role)"
    return title, description


# ---------------------------------------------------------------------------
# General (cross-role) items
# ---------------------------------------------------------------------------
# (general feature, "pro"/"con") -> (title, description).  Fields: {mine} {normal}
# Descriptive, never causal: "players who do X tend to win more".
GENERAL_TEMPLATES = {
    ("early_farm", "pro"): (
        "Strong early farm",
        "Across your roles, you average about {mine} CS at 10 minutes; other players in the same roles average about {normal}. "
        "Players who farm more early tend to win more."),
    ("early_farm", "con"): (
        "Slow early farm",
        "Across your roles, you average about {mine} CS at 10 minutes; other players in the same roles average about {normal}. "
        "Players with less early farm tend to win less."),
    ("early_deaths", "pro"): (
        "Staying alive early",
        "Across your roles, you die about {mine} times before 14 minutes; other players in the same roles die about {normal}. "
        "Players who die less early tend to win more."),
    ("early_deaths", "con"): (
        "Dying too much early",
        "Across your roles, you die about {mine} times before 14 minutes; other players in the same roles die about {normal}. "
        "Players who die more early tend to win less."),
    ("lead_14", "pro"): (
        "Ahead at 14 minutes",
        "Across your roles, you are ahead of your lane opponent at 14 minutes more often than other players in the same roles. "
        "Players who are ahead at 14 tend to win more."),
    ("lead_14", "con"): (
        "Behind at 14 minutes",
        "Across your roles, you are behind your lane opponent at 14 minutes more often than other players in the same roles. "
        "Players who are behind at 14 tend to win less."),
    ("early_takedowns", "pro"): (
        "Early kill pressure",
        "Across your roles, you are in about {mine} kills or assists by 14 minutes; other players in the same roles about {normal}. "
        "Players who join more early fights tend to win more."),
    ("early_takedowns", "con"): (
        "Few early fights joined",
        "Across your roles, you are in about {mine} kills or assists by 14 minutes; other players in the same roles about {normal}. "
        "Players who join fewer early fights tend to win less."),
}

ROLE_NOUN = {"TOP": "top laner", "JUNGLE": "jungler", "MIDDLE": "mid laner", "BOTTOM": "ADC", "UTILITY": "support"}

RELATIVE_PRO = " It is not far from average, but it is your best stat compared with your others."
RELATIVE_CON = " Still around average, but it's your lowest stat."


def fmt_general(value, feature):
    if value is None:
        return "?"
    if feature == "early_farm":
        return str(int(round(value)))
    return "%.1f" % value          # lead_14 never prints a raw number: its unit differs by role


GENERAL_NAME = {"early_farm": "early farm", "early_deaths": "early deaths", "lead_14": "your lead at 14 minutes",
                "early_takedowns": "early kills and assists", "duel_selection": "duel selection",
                "duel_execution": "duel execution"}


def neutral_text(name, zsign, group, who, z=0.0):
    """
    Relative-tier item whose z points the other way from its slot (e.g. a slightly positive stat that is still
    the lowest of your stats).  Honest wording: no 'you are bad at this'.
    """
    pro = group.endswith("_pro")
    title = ("Best area: " if pro else "Weakest area: ") + name
    others = "other players in the same roles"
    if who:
        others = "other " + who + " players"
    amount = "slightly " if abs(z) < 0.5 else ""
    if zsign > 0:
        description = "You are " + amount + "ahead of " + others + " on " + name + "."
    else:
        description = "You are " + amount + "behind " + others + " on " + name + "."
    if pro:
        description += RELATIVE_PRO
    else:
        description += RELATIVE_CON
    return title, description


def slot_sign(group):
    if group.endswith("_pro"):
        return 1
    return -1


def badge_for(tier, group):
    """confirmed = no badge, likely = 'Likely', relative = best / weakest area."""
    if tier == "likely":
        return "Likely"
    if tier == "relative":
        if group.endswith("_pro"):
            return "Your best area"
        return "Your weakest area"
    return None


def write_general_text(item, group):
    """
    Title + description for a general item.  Exceptions add 'except <role>' to the title and one clause to the text.
    Duel items reuse the duel templates with an 'Across your roles' lead-in.
    """
    side = "pro" if group.endswith("_pro") else "con"
    feature = item["feature"]
    if item["tier"] == "relative" and item["zsign"] != slot_sign(group):
        title, description = neutral_text(GENERAL_NAME.get(feature, feature), item["zsign"], group, None, item["z"])
        return title, description
    if feature in ("duel_selection", "duel_execution"):
        direction = "keep" if side == "pro" else "improve"
        info = dict(item)
        info["role"] = "ALL"
        if feature == "duel_selection":
            info["sel_pp"] = item["my_value"]
        else:
            info["exe_pp"] = item["my_value"]
        title, description = write_text(info, direction, "ALL")
        description = "Across your roles: " + description[0].lower() + description[1:]
    else:
        title, template = GENERAL_TEMPLATES[(feature, side)]
        description = template.format(mine=fmt_general(item.get("my_value"), feature),
                                      normal=fmt_general(item.get("pool_value"), feature))
    exceptions = item.get("exceptions", [])
    if len(exceptions) > 0:
        names = []
        for role in exceptions:
            names.append(D.ROLE_LABEL.get(role, role))
        title = title + " (except " + ", ".join(names) + ")"
        role = exceptions[0]
        per_role = item.get("per_role", {}).get(role)
        if feature in ("duel_selection", "duel_execution"):
            description += " Except as %s, where this goes the other way." % ROLE_NOUN.get(role, role)
        elif per_role is not None:
            description += " Except as %s, where you average about %s versus %s." % (
                ROLE_NOUN.get(role, role), fmt_general(per_role["my_value"], feature),
                fmt_general(per_role["pool_value"], feature))
    if item["tier"] == "relative":
        description += RELATIVE_PRO if side == "pro" else RELATIVE_CON
    return title, description
