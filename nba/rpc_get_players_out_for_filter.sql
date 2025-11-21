-- ============================================================
-- RPC: Get Players Out for Filter Dropdown
-- ============================================================
-- Returns all unique players who were out during a player's games.
-- Used to build the filter dropdown in the drilldown UI.
--
-- Returns both teammates and opponents with:
-- - Number of games they were out
-- - Their season averages
-- - Whether they're a teammate or opponent
--
-- Usage:
--   SELECT * FROM get_players_out_for_filter(201935, '2025-26');
-- ============================================================

DROP FUNCTION IF EXISTS get_players_out_for_filter(BIGINT, TEXT);

CREATE OR REPLACE FUNCTION get_players_out_for_filter(
    p_player_id BIGINT,
    p_season TEXT DEFAULT '2025-26'
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_team_id BIGINT;
    v_result JSONB;
BEGIN
    -- Get player's current team
    SELECT team_id INTO v_team_id
    FROM nba_players_hr
    WHERE nba_player_id = p_player_id;

    SELECT jsonb_build_object(
        'player_id', p_player_id,
        'team_id', v_team_id,
        'teammates_out', (
            -- Teammates who were out during this player's games
            SELECT COALESCE(jsonb_agg(
                jsonb_build_object(
                    'player_id', out_player_id,
                    'name', name,
                    'position', position,
                    'games_out', games_out,
                    'avg_pts', avg_pts,
                    'avg_reb', avg_reb,
                    'avg_ast', avg_ast
                ) ORDER BY games_out DESC
            ), '[]'::jsonb)
            FROM (
                SELECT 
                    gpo.player_id AS out_player_id,
                    p.name,
                    COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT) AS position,
                    COUNT(DISTINCT gpo.game_id) AS games_out,
                    ROUND(AVG(bs2.pts), 1) AS avg_pts,
                    ROUND(AVG(bs2.reb), 1) AS avg_reb,
                    ROUND(AVG(bs2.ast), 1) AS avg_ast
                FROM nba_player_box_scores bs
                JOIN game_players_out gpo 
                    ON gpo.game_id = bs.game_id 
                    AND gpo.team_id = bs.team_id  -- Same team = teammate
                JOIN nba_players_hr p ON p.nba_player_id = gpo.player_id
                LEFT JOIN nba_player_box_scores bs2 
                    ON bs2.player_id = gpo.player_id 
                    AND bs2.season = p_season
                WHERE bs.player_id = p_player_id
                  AND bs.season = p_season
                  AND bs.season_type != 'Preseason'
                  AND gpo.player_id != p_player_id  -- Exclude the player themselves
                GROUP BY gpo.player_id, p.name, p.depth_chart_pos, p.position
                HAVING COUNT(DISTINCT gpo.game_id) >= 1
            ) teammates
        ),
        'opponents_out', (
            -- Opponent players who were out during this player's games
            SELECT COALESCE(jsonb_agg(
                jsonb_build_object(
                    'player_id', out_player_id,
                    'name', name,
                    'team_id', opp_team_id,
                    'position', position,
                    'games_out', games_out,
                    'avg_pts', avg_pts,
                    'avg_reb', avg_reb,
                    'avg_ast', avg_ast
                ) ORDER BY games_out DESC
            ), '[]'::jsonb)
            FROM (
                SELECT 
                    gpo.player_id AS out_player_id,
                    p.name,
                    gpo.team_id AS opp_team_id,
                    COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT) AS position,
                    COUNT(DISTINCT gpo.game_id) AS games_out,
                    ROUND(AVG(bs2.pts), 1) AS avg_pts,
                    ROUND(AVG(bs2.reb), 1) AS avg_reb,
                    ROUND(AVG(bs2.ast), 1) AS avg_ast
                FROM nba_player_box_scores bs
                JOIN game_players_out gpo 
                    ON gpo.game_id = bs.game_id 
                    AND gpo.team_id = bs.opponent_team_id  -- Opponent team
                JOIN nba_players_hr p ON p.nba_player_id = gpo.player_id
                LEFT JOIN nba_player_box_scores bs2 
                    ON bs2.player_id = gpo.player_id 
                    AND bs2.season = p_season
                WHERE bs.player_id = p_player_id
                  AND bs.season = p_season
                  AND bs.season_type != 'Preseason'
                GROUP BY gpo.player_id, p.name, gpo.team_id, p.depth_chart_pos, p.position
                HAVING COUNT(DISTINCT gpo.game_id) >= 1
            ) opponents
        )
    )
    INTO v_result;

    RETURN v_result;
END;
$$;

-- Grant access
GRANT EXECUTE ON FUNCTION get_players_out_for_filter(BIGINT, TEXT) TO authenticated;
GRANT EXECUTE ON FUNCTION get_players_out_for_filter(BIGINT, TEXT) TO anon;
GRANT EXECUTE ON FUNCTION get_players_out_for_filter(BIGINT, TEXT) TO service_role;

-- ============================================================
-- Example output:
-- ============================================================
-- {
--   "player_id": 201935,
--   "team_id": 1610612746,
--   "teammates_out": [
--     {
--       "player_id": 202695,
--       "name": "Kawhi Leonard",
--       "position": "SF",
--       "games_out": 12,
--       "avg_pts": 23.5,
--       "avg_reb": 6.2,
--       "avg_ast": 3.8
--     },
--     {
--       "player_id": 203488,
--       "name": "Paul George",
--       "position": "SF",
--       "games_out": 5,
--       "avg_pts": 22.1,
--       ...
--     }
--   ],
--   "opponents_out": [
--     {
--       "player_id": 203076,
--       "name": "Anthony Davis",
--       "team_id": 1610612747,
--       "position": "PF",
--       "games_out": 2,
--       "avg_pts": 25.2,
--       ...
--     }
--   ]
-- }
-- ============================================================

