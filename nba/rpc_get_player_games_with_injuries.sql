-- ============================================================
-- RPC: Get Player Games with Full Injury Context
-- ============================================================
-- Returns all games for a player with:
-- 1. Full box score stats
-- 2. ALL teammates who were out (with their averages)
-- 3. ALL opponent players who were out (with their averages)
--
-- Allows frontend to filter: "Show games where Player X was out"
--
-- Usage:
--   -- All games for James Harden
--   SELECT * FROM get_player_games_with_injuries(201935, '2025-26');
--
--   -- Games where a specific teammate was out
--   SELECT * FROM get_player_games_with_injuries(201935, '2025-26', 202695);
-- ============================================================

DROP FUNCTION IF EXISTS get_player_games_with_injuries(BIGINT, TEXT, BIGINT);

CREATE OR REPLACE FUNCTION get_player_games_with_injuries(
    p_player_id BIGINT,
    p_season TEXT DEFAULT '2025-26',
    p_filter_player_id BIGINT DEFAULT NULL  -- Optional: filter to games where this player was out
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

    -- Build the result
    SELECT jsonb_build_object(
        'player_id', p_player_id,
        'team_id', v_team_id,
        'season', p_season,
        'filter_player_id', p_filter_player_id,
        'total_games', COUNT(*),
        'games', jsonb_agg(game_data ORDER BY game_date DESC)
    )
    INTO v_result
    FROM (
        SELECT 
            bs.game_id,
            bs.game_date,
            bs.team_id,
            bs.opponent_team_id,
            bs.home_away,
            -- Core stats
            bs.pts,
            bs.reb,
            bs.ast,
            bs.fg3m,
            bs.stl,
            bs.blk,
            bs.tov,
            bs.fgm,
            bs.fga,
            bs.minutes,
            -- Combo stats
            (bs.pts + bs.reb + bs.ast) AS pra,
            (bs.pts + bs.reb) AS pr,
            (bs.pts + bs.ast) AS pa,
            (bs.reb + bs.ast) AS ra,
            (bs.blk + bs.stl) AS bs_combo,
            -- Game result
            CASE 
                WHEN g.home_team_id = bs.team_id THEN
                    CASE WHEN g.home_team_score > g.away_team_score THEN 'W' ELSE 'L' END
                ELSE
                    CASE WHEN g.away_team_score > g.home_team_score THEN 'W' ELSE 'L' END
            END AS result,
            -- Teammates out for this game
            (
                SELECT jsonb_agg(jsonb_build_object(
                    'player_id', gpo.player_id,
                    'name', p.name,
                    'position', COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT),
                    'reason', gpo.reason,
                    'avg_pts', (SELECT ROUND(AVG(pts), 1) FROM nba_player_box_scores WHERE player_id = gpo.player_id AND season = p_season),
                    'avg_reb', (SELECT ROUND(AVG(reb), 1) FROM nba_player_box_scores WHERE player_id = gpo.player_id AND season = p_season),
                    'avg_ast', (SELECT ROUND(AVG(ast), 1) FROM nba_player_box_scores WHERE player_id = gpo.player_id AND season = p_season)
                ))
                FROM game_players_out gpo
                JOIN nba_players_hr p ON p.nba_player_id = gpo.player_id
                WHERE gpo.game_id = bs.game_id
                  AND gpo.team_id = bs.team_id
            ) AS teammates_out,
            -- Opponent players out for this game
            (
                SELECT jsonb_agg(jsonb_build_object(
                    'player_id', gpo.player_id,
                    'name', p.name,
                    'position', COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT),
                    'reason', gpo.reason,
                    'avg_pts', (SELECT ROUND(AVG(pts), 1) FROM nba_player_box_scores WHERE player_id = gpo.player_id AND season = p_season),
                    'avg_reb', (SELECT ROUND(AVG(reb), 1) FROM nba_player_box_scores WHERE player_id = gpo.player_id AND season = p_season),
                    'avg_ast', (SELECT ROUND(AVG(ast), 1) FROM nba_player_box_scores WHERE player_id = gpo.player_id AND season = p_season)
                ))
                FROM game_players_out gpo
                JOIN nba_players_hr p ON p.nba_player_id = gpo.player_id
                WHERE gpo.game_id = bs.game_id
                  AND gpo.team_id = bs.opponent_team_id
            ) AS opponents_out,
            -- Build game_data object
            jsonb_build_object(
                'game_id', bs.game_id,
                'game_date', bs.game_date,
                'opponent_team_id', bs.opponent_team_id,
                'home_away', bs.home_away,
                'result', CASE 
                    WHEN g.home_team_id = bs.team_id THEN
                        CASE WHEN g.home_team_score > g.away_team_score THEN 'W' ELSE 'L' END
                    ELSE
                        CASE WHEN g.away_team_score > g.home_team_score THEN 'W' ELSE 'L' END
                END,
                'pts', bs.pts,
                'reb', bs.reb,
                'ast', bs.ast,
                'fg3m', bs.fg3m,
                'stl', bs.stl,
                'blk', bs.blk,
                'tov', bs.tov,
                'fgm', bs.fgm,
                'fga', bs.fga,
                'minutes', bs.minutes,
                'pra', bs.pts + bs.reb + bs.ast,
                'pr', bs.pts + bs.reb,
                'pa', bs.pts + bs.ast,
                'ra', bs.reb + bs.ast,
                'bs', bs.blk + bs.stl,
                'teammates_out', (
                    SELECT COALESCE(jsonb_agg(jsonb_build_object(
                        'player_id', gpo.player_id,
                        'name', p.name,
                        'position', COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT),
                        'reason', gpo.reason
                    )), '[]'::jsonb)
                    FROM game_players_out gpo
                    JOIN nba_players_hr p ON p.nba_player_id = gpo.player_id
                    WHERE gpo.game_id = bs.game_id
                      AND gpo.team_id = bs.team_id
                ),
                'opponents_out', (
                    SELECT COALESCE(jsonb_agg(jsonb_build_object(
                        'player_id', gpo.player_id,
                        'name', p.name,
                        'position', COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT),
                        'reason', gpo.reason
                    )), '[]'::jsonb)
                    FROM game_players_out gpo
                    JOIN nba_players_hr p ON p.nba_player_id = gpo.player_id
                    WHERE gpo.game_id = bs.game_id
                      AND gpo.team_id = bs.opponent_team_id
                )
            ) AS game_data
        FROM nba_player_box_scores bs
        LEFT JOIN nba_games_hr g ON g.game_id = bs.game_id
        WHERE bs.player_id = p_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          -- Optional filter: only games where specific player was out
          AND (
              p_filter_player_id IS NULL 
              OR EXISTS (
                  SELECT 1 FROM game_players_out gpo 
                  WHERE gpo.game_id = bs.game_id 
                    AND gpo.player_id = p_filter_player_id
              )
          )
    ) subq;

    RETURN v_result;
END;
$$;

-- Grant access
GRANT EXECUTE ON FUNCTION get_player_games_with_injuries(BIGINT, TEXT, BIGINT) TO authenticated;
GRANT EXECUTE ON FUNCTION get_player_games_with_injuries(BIGINT, TEXT, BIGINT) TO anon;
GRANT EXECUTE ON FUNCTION get_player_games_with_injuries(BIGINT, TEXT, BIGINT) TO service_role;

-- ============================================================
-- Example usage:
-- ============================================================
-- 
-- 1. Get all games for Harden with injury context:
--    SELECT get_player_games_with_injuries(201935, '2025-26');
--
-- 2. Get only games where Kawhi Leonard (202695) was out:
--    SELECT get_player_games_with_injuries(201935, '2025-26', 202695);
--
-- Returns:
-- {
--   "player_id": 201935,
--   "team_id": 1610612746,
--   "season": "2025-26",
--   "filter_player_id": null,
--   "total_games": 18,
--   "games": [
--     {
--       "game_id": "0022400123",
--       "game_date": "2024-11-15",
--       "opponent_team_id": 1610612747,
--       "home_away": "H",
--       "result": "W",
--       "pts": 28,
--       "reb": 5,
--       "ast": 12,
--       "teammates_out": [
--         {"player_id": 202695, "name": "Kawhi Leonard", "position": "SF", "reason": "Injury/Illness - Knee"}
--       ],
--       "opponents_out": [
--         {"player_id": 203076, "name": "Anthony Davis", "position": "PF", "reason": "Injury/Illness - Foot"}
--       ]
--     },
--     ...
--   ]
-- }
-- ============================================================

