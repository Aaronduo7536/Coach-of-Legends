"""
SUPERSEDED for field names and types: see riot_fields_real_match.py (built from a real match).
Still useful here for endpoints, hosts and query params.

Riot API field reference for the League stats project.

Source: developer.riotgames.com/api-details/match-v5 (pulled 2026-12-13).
The page was long and my pull of it was truncated in places, so:
  - ChallengesDto is only PARTIALLY listed here (the real object has many more fields).
  - Timeline event fields beyond type/timestamp/realTimestamp are NOT in the docs I got.
  - The docs list playerAugment1 to playerAugment4. Check a real Arena and Mayhem
    match JSON to see how many augment slots actually show up.
Best habit: save one real match JSON and one real timeline JSON, then print their keys.
"""

# ---------------------------------------------------------------
# Hosts and endpoints
# ---------------------------------------------------------------
REGIONAL_HOST = "americas.api.riotgames.com"   # account-v1 and match-v5 (NA, BR, LAN, LAS)
PLATFORM_HOST = "na1.api.riotgames.com"        # summoner-v4, league-v4, etc.

ACCOUNT_BY_RIOT_ID = "/riot/account/v1/accounts/by-riot-id/{gameName}/{tagLine}"
ACCOUNT_BY_PUUID = "/riot/account/v1/accounts/by-puuid/{puuid}"
MATCH_IDS_BY_PUUID = "/lol/match/v5/matches/by-puuid/{puuid}/ids"
MATCH_BY_ID = "/lol/match/v5/matches/{matchId}"
MATCH_TIMELINE = "/lol/match/v5/matches/{matchId}/timeline"

# Query params for MATCH_IDS_BY_PUUID
MATCH_IDS_PARAMS = {
    "startTime": "long (epoch seconds)",
    "endTime": "long (epoch seconds)",
    "queue": "int (queue id, look up in queues.json)",
    "type": "string: ranked, normal, tourney, tutorial",
    "start": "int, default 0",
    "count": "int, default 20, range 0 to 100",
}

# ---------------------------------------------------------------
# MatchDto
# ---------------------------------------------------------------
METADATA_FIELDS = {
    "dataVersion": "string",
    "matchId": "string",
    "participants": "List[string]  (PUUIDs)",
}

INFO_FIELDS = {
    "endOfGameResult": "string",
    "gameCreation": "long",
    "gameDuration": "long",
    "gameEndTimestamp": "long",
    "gameId": "long",
    "gameMode": "string",
    "gameName": "string",
    "gameStartTimestamp": "long",
    "gameType": "string",
    "gameVersion": "string",
    "mapId": "int",
    "participants": "List[ParticipantDto]",
    "platformId": "string",
    "queueId": "int",
    "teams": "List[TeamDto]",
    "tournamentCode": "string",
}

# ---------------------------------------------------------------
# ParticipantDto, grouped by type
# ---------------------------------------------------------------
PARTICIPANT_INT_FIELDS = [
    "allInPings", "assistMePings", "assists", "baronKills", "bountyLevel",
    "champExperience", "champLevel", "championId", "championTransform",
    "commandPings", "consumablesPurchased", "damageDealtToBuildings",
    "damageDealtToObjectives", "damageDealtToTurrets", "damageSelfMitigated",
    "deaths", "detectorWardsPlaced", "doubleKills", "dragonKills",
    "enemyMissingPings", "enemyVisionPings", "getBackPings", "goldEarned",
    "goldSpent", "holdPings", "inhibitorKills", "inhibitorTakedowns",
    "inhibitorsLost", "itemsPurchased", "killingSprees", "kills",
    "largestCriticalStrike", "largestKillingSpree", "largestMultiKill",
    "longestTimeSpentLiving", "magicDamageDealt", "magicDamageDealtToChampions",
    "magicDamageTaken", "needVisionPings", "neutralMinionsKilled", "nexusKills",
    "nexusLost", "nexusTakedowns", "objectivesStolen", "objectivesStolenAssists",
    "onMyWayPings", "participantId", "pentaKills", "physicalDamageDealt",
    "physicalDamageDealtToChampions", "physicalDamageTaken",
    "placement",              # Arena finishing place
    "playerSubteamId",        # Arena duo id
    "subteamPlacement",       # Arena duo placement
    "profileIcon", "pushPings", "quadraKills", "sightWardsBoughtInGame",
    "summoner1Casts", "summoner1Id", "summoner2Casts", "summoner2Id",
    "summonerLevel", "teamId", "timeCCingOthers", "timePlayed",
    "totalAllyJungleMinionsKilled", "totalDamageDealt",
    "totalDamageDealtToChampions", "totalDamageShieldedOnTeammates",
    "totalDamageTaken", "totalEnemyJungleMinionsKilled", "totalHeal",
    "totalHealsOnTeammates", "totalMinionsKilled", "totalTimeCCDealt",
    "totalTimeSpentDead", "totalUnitsHealed", "tripleKills", "trueDamageDealt",
    "trueDamageDealtToChampions", "trueDamageTaken", "turretKills",
    "turretTakedowns", "turretsLost", "unrealKills", "visionClearedPings",
    "visionScore", "visionWardsBoughtInGame", "wardsKilled", "wardsPlaced",
]

# Numbered families, spelled out with simple loops
PARTICIPANT_ITEM_FIELDS = []
for i in range(0, 7):
    PARTICIPANT_ITEM_FIELDS.append("item" + str(i))

PARTICIPANT_SPELL_CAST_FIELDS = []
for i in range(1, 5):
    PARTICIPANT_SPELL_CAST_FIELDS.append("spell" + str(i) + "Casts")

PARTICIPANT_PLAYER_SCORE_FIELDS = []
for i in range(0, 12):
    PARTICIPANT_PLAYER_SCORE_FIELDS.append("playerScore" + str(i))

# Docs list 1 to 4. Verify against a real Arena/Mayhem match.
PARTICIPANT_AUGMENT_FIELDS = []
for i in range(1, 5):
    PARTICIPANT_AUGMENT_FIELDS.append("playerAugment" + str(i))

PARTICIPANT_STRING_FIELDS = [
    "championName", "individualPosition", "lane", "puuid", "riotIdGameName",
    "riotIdTagline", "role", "summonerId", "summonerName", "teamPosition",
]

PARTICIPANT_BOOL_FIELDS = [
    "eligibleForProgression", "firstBloodAssist", "firstBloodKill",
    "firstTowerAssist", "firstTowerKill", "gameEndedInEarlySurrender",
    "gameEndedInSurrender", "teamEarlySurrendered", "win",
]

PARTICIPANT_OBJECT_FIELDS = {
    "challenges": "ChallengesDto",
    "missions": "MissionsDto",
    "perks": "PerksDto",
}

# Challenges: PARTIAL list (the docs page I pulled cut off). Verify in real JSON.
CHALLENGES_KNOWN_FIELDS = {
    "kda": "float",
    "killParticipation": "float",
    "damagePerMinute": "float",
    "soloKills": "int",
    "teamDamagePercentage": "float",
    "visionScorePerMinute": "float",
    "turretPlatesTaken": "int",
    "turretTakedowns": "int",
    "takedownsInEnemyFountain": "int",
    "teamBaronKills": "int",
    "teamElderDragonKills": "int",
    "teamRiftHeraldKills": "int",
    "tookLargeDamageSurvived": "int",
    "turretsTakenWithRiftHerald": "int",
    "twentyMinionsIn3SecondsCount": "int",
    "twoWardsOneSweeperCount": "int",
    "unseenRecalls": "int",
    "wardsGuarded": "int",
    "wardTakedowns": "int",
    "wardTakedownsBefore20M": "int",
    "legendaryItemUsed": "List[int]",
}

# ---------------------------------------------------------------
# Perks, teams, objectives
# ---------------------------------------------------------------
PERKS_FIELDS = {
    "statPerks": {"defense": "int", "flex": "int", "offense": "int"},
    "styles": "List[PerkStyleDto]",
}
PERK_STYLE_FIELDS = {
    "description": "string",
    "selections": "List[PerkStyleSelectionDto]",
    "style": "int",
}
PERK_STYLE_SELECTION_FIELDS = {"perk": "int", "var1": "int", "var2": "int", "var3": "int"}

TEAM_FIELDS = {
    "bans": "List[BanDto]",
    "objectives": "ObjectivesDto",
    "teamId": "int",
    "win": "boolean",
}
BAN_FIELDS = {"championId": "int", "pickTurn": "int"}
OBJECTIVE_KEYS = ["baron", "champion", "dragon", "horde", "inhibitor", "riftHerald", "tower"]
OBJECTIVE_FIELDS = {"first": "boolean", "kills": "int"}

# ---------------------------------------------------------------
# Timeline (matches/{matchId}/timeline)
# ---------------------------------------------------------------
TIMELINE_INFO_FIELDS = {
    "endOfGameResult": "string",
    "frameInterval": "long (ms between frames)",
    "gameId": "long",
    "participants": "List[{participantId:int, puuid:string}]",
    "frames": "List[FramesTimeLineDto]",
}
TIMELINE_FRAME_FIELDS = {
    "events": "List[EventsTimeLineDto]",
    "participantFrames": "dict keyed by participantId as a string",
    "timestamp": "int (ms)",
}
PARTICIPANT_FRAME_FIELDS = [
    "championStats", "currentGold", "damageStats", "goldPerSecond",
    "jungleMinionsKilled", "level", "minionsKilled", "participantId",
    "position", "timeEnemySpentControlled", "totalGold", "xp",
]
CHAMPION_STATS_FIELDS = [
    "abilityHaste", "abilityPower", "armor", "armorPen", "armorPenPercent",
    "attackDamage", "attackSpeed", "bonusArmorPenPercent", "bonusMagicPenPercent",
    "ccReduction", "cooldownReduction", "health", "healthMax", "healthRegen",
    "lifesteal", "magicPen", "magicPenPercent", "magicResist", "movementSpeed",
    "omnivamp", "physicalVamp", "power", "powerMax", "powerRegen", "spellVamp",
]
DAMAGE_STATS_FIELDS = [
    "magicDamageDone", "magicDamageDoneToChampions", "magicDamageTaken",
    "physicalDamageDone", "physicalDamageDoneToChampions", "physicalDamageTaken",
    "totalDamageDone", "totalDamageDoneToChampions", "totalDamageTaken",
    "trueDamageDone", "trueDamageDoneToChampions", "trueDamageTaken",
]
POSITION_FIELDS = {"x": "int", "y": "int"}

# Only these three event fields were confirmed in the docs I pulled.
EVENT_CONFIRMED_FIELDS = {"timestamp": "long", "realTimestamp": "long", "type": "string"}
# From memory, NOT verified here. Print real event types from your own timeline to confirm.
EVENT_TYPES_FROM_MEMORY = [
    "CHAMPION_KILL", "ELITE_MONSTER_KILL", "BUILDING_KILL", "TURRET_PLATE_DESTROYED",
    "ITEM_PURCHASED", "WARD_PLACED", "WARD_KILL", "LEVEL_UP", "SKILL_LEVEL_UP",
]

# ---------------------------------------------------------------
# Fields I'd start with for each of your three angles
# ---------------------------------------------------------------
RIFT_COACH_FIELDS = [
    "championName", "teamPosition", "win", "kills", "deaths", "assists",
    "totalMinionsKilled", "neutralMinionsKilled", "visionScore", "wardsPlaced",
    "detectorWardsPlaced", "goldEarned", "totalDamageDealtToChampions",
    "damageDealtToObjectives", "timePlayed", "firstBloodKill",
]
ARENA_FIELDS = [
    "championName", "placement", "subteamPlacement", "playerSubteamId", "win",
    "kills", "deaths", "assists", "totalDamageDealtToChampions", "timePlayed",
] + PARTICIPANT_AUGMENT_FIELDS
CROSS_MODE_FIELDS = [
    "kills", "deaths", "assists", "totalDamageDealtToChampions", "timePlayed", "win",
]
