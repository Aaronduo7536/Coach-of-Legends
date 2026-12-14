"""
classifier/definitions.py

One place for every shared threshold, name and lookup, so all modules agree.
"""

import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FEATURES_DIR = os.path.join(BASE_DIR, "data", "features")
FEATURES_DB = os.path.join(BASE_DIR, "data", "features.db")      # replaced by set_subject()
SUBJECT = None


def features_path(folder):
    return os.path.join(FEATURES_DIR, folder + ".db")


def set_subject(folder):
    """Point every module at one tracked account's features database."""
    global FEATURES_DB, SUBJECT
    FEATURES_DB = features_path(folder)
    SUBJECT = folder

LEAGUE_DB = os.path.join(BASE_DIR, "data", "league.db")

ROLES = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]
ROLE_LABEL = {"TOP": "Top", "JUNGLE": "Jungle", "MIDDLE": "Mid", "BOTTOM": "ADC", "UTILITY": "Support"}

# ---- statistics constants -------------------------------------------------
SHRINK_K = 10                 # shrinkage strength
MIN_EVENTS = 15               # duels / fights
MIN_GAMES = 20                # per-role stats
Z_SINGLE = 1.96               # one test
Z_BONFERRONI_5 = 2.58         # five tests on one card
N_BOOTSTRAP = 1000
BOOT_LO = 10                  # 80% interval
BOOT_HI = 90
N_FOLDS = 5
RANDOM_SEED = 42

# ---- duels ----------------------------------------------------------------
SELECTION_PP_CUTOFF = 5.0     # percentage points

# ---- where you sit --------------------------------------------------------
PROFILE_Z_CUTOFF = 0.5

# ---- takeaways ------------------------------------------------------------
MIN_DELTA_WR_PP = 1.0
MIN_CONF = 0.8
KEEP_LIMIT = 5
IMPROVE_LIMIT = 3
KAPPA_HABIT = 1.0
KAPPA_MODULE = 0.6
KAPPA_OUTCOME = 0.3
KAPPA_NONE = 0.0

# ---- later modules (kept here so tuning happens in one place) -------------
XP_TO_GOLD_C = 0.5
V_OBJ = {"dragon": 300, "herald": 250, "grubs": 150, "tower": 400, "plate": 100, "baron": 600}
COMPLETED_ITEMS = set()       # hand-kept per patch; filled in when the spikes module is built

# ---- good direction per feature (League logic, not the model) -------------
GOOD_DIRECTION = {
    "lane_lead_14": 1, "bot_lead_14": 1, "jg_gold_diff_14": 1,
    "cs_10": 1, "jg_cs_10": 1,
    "early_deaths_14": -1, "gank_deaths_14": -1, "objective_costing_deaths_14": -1,
    "plates_14": 1, "early_takedowns_14": 1, "roam_takedowns_14": 1, "tp_impact_14": 1,
    "wards_placed_14": 1, "ward_kills_14": 1,
    "duel_score_shrunk_14": 1,
}

# Features that are style traits: they get a card but never reach Takeaways.
STYLE_FEATURES = set(["wards_placed_14", "ward_kills_14"])

# Habits can be changed directly; outcomes are results of habits.
HABIT_FEATURES = set(["cs_10", "jg_cs_10", "early_deaths_14", "gank_deaths_14",
                      "objective_costing_deaths_14", "plates_14", "early_takedowns_14",
                      "roam_takedowns_14", "tp_impact_14", "duel_score_shrunk_14"])
OUTCOME_FEATURES = set(["lane_lead_14", "bot_lead_14", "jg_gold_diff_14"])

# Each lead feature per role (the lead the habits build toward).
LEAD_FEATURE = {"TOP": "lane_lead_14", "MIDDLE": "lane_lead_14", "JUNGLE": "jg_gold_diff_14",
                "BOTTOM": "bot_lead_14", "UTILITY": "bot_lead_14"}

# Names in features.db that differ from the column names used in player_game_features.
# (analyze_features stores lead_primary under the role's lead feature name.)
LEAD_ALIASES = ["lane_lead_14", "bot_lead_14", "jg_gold_diff_14"]

# Card names for strengths / weaknesses in the Where-you-sit module.
FEATURE_CARD_NAME = {
    ("cs_10", "strength"): "Strong early farm",
    ("cs_10", "weakness"): "Weak early farm",
    ("jg_cs_10", "strength"): "Fast early clear",
    ("jg_cs_10", "weakness"): "Slow early farm",
    ("lane_lead_14", "strength"): "Lane winner",
    ("lane_lead_14", "weakness"): "Loses lane",
    ("bot_lead_14", "strength"): "Bot lane winner",
    ("bot_lead_14", "weakness"): "Loses bot lane",
    ("jg_gold_diff_14", "strength"): "Jungle gold lead",
    ("jg_gold_diff_14", "weakness"): "Behind in jungle gold",
    ("early_deaths_14", "strength"): "Safe early game",
    ("early_deaths_14", "weakness"): "Early deaths",
    ("gank_deaths_14", "strength"): "Hard to gank",
    ("gank_deaths_14", "weakness"): "Gank magnet (early)",
    ("objective_costing_deaths_14", "strength"): "Alive for objectives",
    ("objective_costing_deaths_14", "weakness"): "Dies before objectives",
    ("plates_14", "strength"): "Plate taker",
    ("plates_14", "weakness"): "Few plates",
    ("early_takedowns_14", "strength"): "Early kill pressure",
    ("early_takedowns_14", "weakness"): "Low early kill pressure",
    ("roam_takedowns_14", "strength"): "Effective roamer",
    ("roam_takedowns_14", "weakness"): "Rarely roams",
    ("tp_impact_14", "strength"): "Teleport impact",
    ("tp_impact_14", "weakness"): "Low teleport impact",
    ("wards_placed_14", "strength"): "Heavy warder",
    ("wards_placed_14", "weakness"): "Light warder",
    ("ward_kills_14", "strength"): "Vision denier",
    ("ward_kills_14", "weakness"): "Rarely clears wards",
    ("duel_score_shrunk_14", "strength"): "Wins early duels",
    ("duel_score_shrunk_14", "weakness"): "Loses early duels",
}

# Plain-English units for the text templates.
FEATURE_UNIT = {
    "cs_10": "CS at 10 minutes", "jg_cs_10": "CS at 10 minutes",
    "early_deaths_14": "deaths before 14 minutes", "gank_deaths_14": "gank deaths before 14 minutes",
    "objective_costing_deaths_14": "objective-costing deaths before 14 minutes",
    "plates_14": "plates by 14 minutes", "early_takedowns_14": "early kills and assists",
    "roam_takedowns_14": "roam kills and assists", "tp_impact_14": "teleport takedowns",
    "wards_placed_14": "wards placed by 14 minutes", "ward_kills_14": "wards cleared by 14 minutes",
    "lane_lead_14": "lane lead", "bot_lead_14": "gold lead in bot lane",
    "jg_gold_diff_14": "gold lead vs the enemy jungler",
    "duel_score_shrunk_14": "early duel score",
}

# ---- shared event definitions (modules 4-9) --------------------------------
NEARBY_UNITS = 3000           # "present" at an objective
OBJECTIVE_WINDOW_S = 90       # enemy objective after a death counts against it
DEATH_WINDOW_MIN = 25         # death cost / objective modules only look before this minute
GANK_BEFORE_MIN = 14
HOLDING_GOLD = 1000
SESSION_GAP_MIN = 60
SPIKE_LEVELS = [2, 3, 6]
SPIKE_USE_WINDOW_S = 30
# Riot base respawn seconds by level 1..18 (approximation), plus time increase after 15:00
BASE_RESPAWN = [10, 10, 12, 12, 14, 16, 20, 25, 28, 32.5, 35, 37.5, 40, 42.5, 45, 47.5, 50, 52.5]
TIME_INCREASE_PER_MIN = 0.0085
MIN_SESSIONS = 10
MIN_FIGHTS_PRESENT = 40
BENCH_MIN_GAMES = 8
