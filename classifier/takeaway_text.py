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
    ("duel_selection_14", "keep"): (
        "Picking your fights",
        "You take 1v1s when you have the level or gold edge: about {mine_pp} points of win chance above even in an "
        "average game. Keep taking fights you are ahead in."),
    ("duel_selection_14", "improve"): (
        "Take fewer duels from behind",
        "You often start 1v1s when you are behind in level or gold (about {mine_pp} points below even). "
        "Players who fight from behind tend to lose those fights."),
    ("duel_execution_14", "keep"): (
        "Winning duels you should not",
        "You win more 1v1s than your level and gold predict (about {mine_pp} points more). "
        "Your mechanics are doing extra work in fights."),
    ("duel_execution_14", "improve"): (
        "Losing even duels",
        "You win fewer 1v1s than your level and gold predict (about {mine_pp} points fewer). "
        "Even fights are slipping away."),
    ("death_cost_14", "keep"): (
        "Cheap deaths",
        "Your deaths before 14 minutes cost about {mine} gold-equivalents a game; most {role} players about {normal}. "
        "Cheaper deaths keep gold, levels and objectives with your team."),
    ("death_cost_14", "improve"): (
        "Expensive deaths",
        "Your deaths before 14 minutes cost about {mine} gold-equivalents a game; most {role} players about {normal}. "
        "Each death costs gold, experience and map time."),
    ("holding_gold_deaths_14", "keep"): (
        "Spending before you fight",
        "You die with 1,000+ unspent gold about {mine} times a game before 14 minutes; most {role} players about {normal}."),
    ("holding_gold_deaths_14", "improve"): (
        "Recall before you die with gold",
        "You die with 1,000+ unspent gold about {mine} times a game before 14 minutes; most {role} players about {normal}. "
        "That gold does nothing while you are dead."),
    ("objective_presence_14", "keep"): (
        "Showing up to objectives",
        "You are within range at {mine_pct}% of the early objectives (void grubs, herald, first dragon) before 14 minutes; most {role} players {normal_pct}%."),
    ("objective_presence_14", "improve"): (
        "Show up to objectives",
        "You are within range at {mine_pct}% of the early objectives (void grubs, herald, first dragon) before 14 minutes; most {role} players {normal_pct}%."),
    ("objective_dead_14", "keep"): (
        "Alive when objectives fall",
        "You are dead at {mine_pct}% of objectives before 14 minutes; most {role} players {normal_pct}%."),
    ("objective_dead_14", "improve"): (
        "Dead when objectives fall",
        "You are dead at {mine_pct}% of objectives before 14 minutes; most {role} players {normal_pct}%."),
    ("spike_first", "keep"): (
        "First to your level spikes",
        "You reach levels 2, 3 and 6 before your lane opponent {mine_pct}% of the time; most {role} players {normal_pct}%."),
    ("spike_first", "improve"): (
        "Late to your level spikes",
        "You reach levels 2, 3 and 6 before your lane opponent {mine_pct}% of the time; most {role} players {normal_pct}%."),
    ("duel_score_shrunk_14", "keep"): (
        "Winning early duels",
        "Your early 1v1 results are better than most {role} players ({pct} percentile)."),
    ("duel_score_shrunk_14", "improve"): (
        "Losing early duels",
        "Your early 1v1 results are worse than most {role} players ({pct} percentile)."),
}


TWO_DECIMALS = set()                                      # (kept for callers; fights now use points)
WHOLE_NUMBERS = set(["cs_10", "jg_cs_10", "lead_conversion", "early_farm", "death_cost_14", "death_cost",
                     "session_after_loss", "champ_top3"])
# features whose per-role raw numbers cannot be printed in a general sentence (units differ or are not stored)
NO_ROLE_NUMBERS = set(["duel_selection", "duel_execution"])


def scaled_fields(item):
    """my / pool value of a per-game metric that is a share or a win chance, shown in points or percent."""
    mine = item.get("my_value") or 0.0
    normal = item.get("pool_value") or 0.0
    return {"mine_pp": "%.1f" % abs(mine * 100.0), "normal_pp": "%+.1f" % (normal * 100.0),
            "mine_pct": "%.0f" % (mine * 100.0), "normal_pct": "%.0f" % (normal * 100.0)}


def fmt_number(value, feature):
    if value is None:
        return "?"
    if feature in WHOLE_NUMBERS:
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
    }
    fields.update(scaled_fields(item))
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
    ("death_cost", "pro"): (
        "Cheap deaths",
        "Across your roles, your deaths before 14 minutes cost about {mine} gold-equivalents a game; other players in the "
        "same roles about {normal}."),
    ("death_cost", "con"): (
        "Expensive deaths",
        "Across your roles, your deaths before 14 minutes cost about {mine} gold-equivalents a game; other players in the "
        "same roles about {normal}. Each death costs gold, experience and map time."),
    ("holding_gold_deaths", "pro"): (
        "Spending before you fight",
        "Across your roles, you die with 1,000+ unspent gold about {mine} times a game before 14 minutes; other players "
        "in the same roles about {normal}."),
    ("holding_gold_deaths", "con"): (
        "Recall before you die with gold",
        "Across your roles, you die with 1,000+ unspent gold about {mine} times a game before 14 minutes; other players "
        "in the same roles about {normal}."),
    ("lead_conversion", "pro"): (
        "Closing out your leads",
        "Across your roles, you win more of the games you lead at 14 minutes than the lead alone predicts."),
    ("lead_conversion", "con"): (
        "Turn leads into wins",
        "Across your roles, you win fewer of the games you lead at 14 minutes than the lead alone predicts."),
    ("objective_presence", "pro"): (
        "Showing up to objectives",
        "Across your roles, you are within range at {mine_pct}% of the early objectives (void grubs, herald, first dragon) before 14 minutes; other "
        "players in the same roles {normal_pct}%."),
    ("objective_presence", "con"): (
        "Show up to objectives",
        "Across your roles, you are within range at {mine_pct}% of the early objectives (void grubs, herald, first dragon) before 14 minutes; other "
        "players in the same roles {normal_pct}%."),
    ("objective_dead", "pro"): (
        "Alive when objectives fall",
        "Across your roles, you are dead at {mine_pct}% of objectives before 14 minutes; other players in the same roles "
        "{normal_pct}%."),
    ("objective_dead", "con"): (
        "Dead when objectives fall",
        "Across your roles, you are dead at {mine_pct}% of objectives before 14 minutes; other players in the same roles "
        "{normal_pct}%."),
    ("spike_first", "pro"): (
        "First to your level spikes",
        "Across your roles, you reach levels 2, 3 and 6 before your lane opponent {mine_pct}% of the time; other players "
        "in the same roles {normal_pct}%."),
    ("spike_first", "con"): (
        "Late to your level spikes",
        "Across your roles, you reach levels 2, 3 and 6 before your lane opponent {mine_pct}% of the time; other players "
        "in the same roles {normal_pct}%."),
    ("session_after_loss", "pro"): (
        "Bouncing back after a loss",
        "You win {mine}% of the games you play right after a loss in the same session; your overall win rate is {normal}%."),
    ("session_after_loss", "con"): (
        "You tend to win less right after a loss",
        "You win {mine}% of the games you play right after a loss in the same session; your overall win rate is {normal}%. "
        "Consider stopping after 2 losses in a row."),
    ("champ_top3", "pro"): (
        "Your main champions win",
        "You win {mine}% of your games on your three most-played champions in a role, against {normal}% on the others. "
        "Keep leaning on them."),
    ("champ_top3", "con"): (
        "Your main champions are not winning",
        "You win {mine}% of your games on your three most-played champions in a role, against {normal}% on the others."),
    ("duel_selection", "pro"): (
        "Picking your fights",
        "Across your roles, you take 1v1s when you have the level or gold edge: about {mine_pp} points of win chance "
        "above even in an average game. Keep taking fights you are ahead in."),
    ("duel_selection", "con"): (
        "Take fewer duels from behind",
        "Across your roles, you often start 1v1s when you are behind in level or gold (about {mine_pp} points below even). "
        "Players who fight from behind tend to lose those fights."),
    ("duel_execution", "pro"): (
        "Winning duels you should not",
        "Across your roles, you win more 1v1s than your level and gold predict (about {mine_pp} points more). "
        "Your mechanics are doing extra work in fights."),
    ("duel_execution", "con"): (
        "Losing even duels",
        "Across your roles, you win fewer 1v1s than your level and gold predict (about {mine_pp} points fewer). "
        "Even fights are slipping away."),
}

ROLE_NOUN = {"TOP": "top laner", "JUNGLE": "jungler", "MIDDLE": "mid laner", "BOTTOM": "ADC", "UTILITY": "support"}

RELATIVE_PRO = " It is not far from average, but it is your best stat compared with your others."
RELATIVE_CON = " Still around average, but it's your lowest stat."


def fmt_general(value, feature):
    if value is None:
        return "?"
    if feature in WHOLE_NUMBERS:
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
    title, template = GENERAL_TEMPLATES[(feature, side)]
    description = template.format(mine=fmt_general(item.get("my_value"), feature),
                                  normal=fmt_general(item.get("pool_value"), feature),
                                  **scaled_fields(item))
    exceptions = item.get("exceptions", [])
    if len(exceptions) > 0:
        names = []
        for role in exceptions:
            names.append(D.ROLE_LABEL.get(role, role))
        title = title + " (except " + ", ".join(names) + ")"
        role = exceptions[0]
        per_role = item.get("per_role", {}).get(role)
        if feature in NO_ROLE_NUMBERS:
            description += " Except as %s, where this goes the other way." % ROLE_NOUN.get(role, role)
        elif per_role is not None:
            description += " Except as %s, where you average about %s versus %s." % (
                ROLE_NOUN.get(role, role), fmt_general(per_role["my_value"], feature),
                fmt_general(per_role["pool_value"], feature))
    if item["tier"] == "relative":
        description += RELATIVE_PRO if side == "pro" else RELATIVE_CON
    return title, description
