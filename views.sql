-- Plain joins only. These views do not change, hide, or average any stored data.

-- Every participant row that belongs to a tracked player (is_me = 1).
-- Several accounts can be tracked: ALWAYS filter by player_folder (e.g. 'Elder-Andre_jesus')
-- or the rows of all tracked accounts are mixed together.
CREATE VIEW v_my_participants AS
SELECT *
FROM participants
WHERE is_me = 1;

-- Each of my rows joined to the player in the same team_position on the other team.
-- Only the columns you need to start; join back to participants on (match_id, participant_id)
-- to get any other field of either player.
CREATE VIEW v_lane_pairs AS
SELECT
    me.match_id                 AS match_id,
    me.player_folder            AS player_folder,
    me.participant_id           AS my_participant_id,
    me.team_position            AS team_position,
    me.champion_name            AS my_champion,
    opp.participant_id          AS opp_participant_id,
    opp.champion_name           AS opp_champion
FROM participants AS me
JOIN participants AS opp
  ON opp.match_id = me.match_id
 AND opp.team_position = me.team_position
 AND opp.team_id <> me.team_id
WHERE me.is_me = 1
  AND me.team_position <> '';
