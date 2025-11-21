-- ============================================================
-- RPC: Get Defense vs Position Cheatsheet
-- ============================================================
-- 
-- Returns team defense rankings for the cheatsheet view.
-- Shows how each team defends against each position.
--
-- Usage:
--   SELECT * FROM get_defense_cheatsheet();           -- All positions
--   SELECT * FROM get_defense_cheatsheet('PG');       -- Specific position
--   SELECT * FROM get_defense_cheatsheet('ALL');      -- Average of all positions
--
-- Returns: JSON array sorted by pts_avg descending (worst defense first)
-- ============================================================

CREATE OR REPLACE FUNCTION get_defense_cheatsheet(
    p_position TEXT DEFAULT NULL,
    p_season TEXT DEFAULT '2025-26'
)
RETURNS JSONB
LANGUAGE plpgsql
AS $$
DECLARE
    result JSONB;
BEGIN
    IF p_position IS NULL OR UPPER(p_position) = 'ALL' THEN
        -- Return averaged stats across all positions
        WITH all_positions AS (
            SELECT 
                team_id,
                team_abbr,
                team_name,
                -- Average across all positions
                ROUND(AVG(pts_avg), 2) as pts_avg,
                ROUND(AVG(reb_avg), 2) as reb_avg,
                ROUND(AVG(ast_avg), 2) as ast_avg,
                ROUND(AVG(fg3m_avg), 2) as fg3m_avg,
                ROUND(AVG(stl_avg), 2) as stl_avg,
                ROUND(AVG(blk_avg), 2) as blk_avg,
                ROUND(AVG(tov_avg), 2) as tov_avg,
                ROUND(AVG(pra_avg), 2) as pra_avg,
                -- Fantasy Points: FanDuel = PTS + REB*1.2 + AST*1.5 + STL*3 + BLK*3 - TO*1
                ROUND(AVG(pts_avg + reb_avg * 1.2 + ast_avg * 1.5 + stl_avg * 3 + blk_avg * 3 - tov_avg), 2) as fd_pts,
                -- DraftKings = PTS + REB*1.25 + AST*1.5 + STL*2 + BLK*2 - TO*0.5 + FG3M*0.5
                ROUND(AVG(pts_avg + reb_avg * 1.25 + ast_avg * 1.5 + stl_avg * 2 + blk_avg * 2 - tov_avg * 0.5 + fg3m_avg * 0.5), 2) as dk_pts,
                SUM(games) as total_games
            FROM nba_team_defense_by_position
            WHERE season = p_season
            GROUP BY team_id, team_abbr, team_name
        ),
        ranked AS (
            SELECT 
                *,
                -- Rank by each stat (lower allowed = rank 1 = better defense)
                RANK() OVER (ORDER BY pts_avg ASC)::INT as pts_rank,
                RANK() OVER (ORDER BY reb_avg ASC)::INT as reb_rank,
                RANK() OVER (ORDER BY ast_avg ASC)::INT as ast_rank,
                RANK() OVER (ORDER BY fg3m_avg ASC)::INT as fg3m_rank,
                RANK() OVER (ORDER BY stl_avg ASC)::INT as stl_rank,
                RANK() OVER (ORDER BY blk_avg ASC)::INT as blk_rank,
                RANK() OVER (ORDER BY tov_avg ASC)::INT as tov_rank,
                RANK() OVER (ORDER BY pra_avg ASC)::INT as pra_rank,
                RANK() OVER (ORDER BY fd_pts ASC)::INT as fd_rank,
                RANK() OVER (ORDER BY dk_pts ASC)::INT as dk_rank
            FROM all_positions
        )
        SELECT jsonb_build_object(
            'position', 'ALL',
            'season', p_season,
            'teams', (
                SELECT jsonb_agg(
                    jsonb_build_object(
                        'team_id', team_id,
                        'team_abbr', team_abbr,
                        'team_name', team_name,
                        'games', total_games,
                        'pts', pts_avg, 'pts_rank', pts_rank,
                        'reb', reb_avg, 'reb_rank', reb_rank,
                        'ast', ast_avg, 'ast_rank', ast_rank,
                        'fg3m', fg3m_avg, 'fg3m_rank', fg3m_rank,
                        'stl', stl_avg, 'stl_rank', stl_rank,
                        'blk', blk_avg, 'blk_rank', blk_rank,
                        'tov', tov_avg, 'tov_rank', tov_rank,
                        'pra', pra_avg, 'pra_rank', pra_rank,
                        'fd_pts', fd_pts, 'fd_rank', fd_rank,
                        'dk_pts', dk_pts, 'dk_rank', dk_rank
                    )
                    ORDER BY pts_avg DESC  -- Worst defense first (allows most)
                )
                FROM ranked
            )
        )
        INTO result;
    ELSE
        -- Return stats for specific position
        WITH position_stats AS (
            SELECT 
                team_id,
                team_abbr,
                team_name,
                games,
                pts_avg,
                reb_avg,
                ast_avg,
                fg3m_avg,
                stl_avg,
                blk_avg,
                tov_avg,
                pra_avg,
                pr_avg,
                pa_avg,
                ra_avg,
                bs_avg,
                -- Fantasy Points
                ROUND(pts_avg + reb_avg * 1.2 + ast_avg * 1.5 + stl_avg * 3 + blk_avg * 3 - tov_avg, 2) as fd_pts,
                ROUND(pts_avg + reb_avg * 1.25 + ast_avg * 1.5 + stl_avg * 2 + blk_avg * 2 - tov_avg * 0.5 + fg3m_avg * 0.5, 2) as dk_pts,
                -- L5 trends
                l5_pts_avg,
                l5_reb_avg,
                l5_ast_avg,
                l5_pra_avg,
                -- Existing ranks
                pts_rank,
                reb_rank,
                ast_rank,
                fg3m_rank,
                stl_rank,
                blk_rank,
                tov_rank,
                pra_rank,
                pr_rank,
                pa_rank,
                ra_rank,
                bs_rank
            FROM nba_team_defense_by_position
            WHERE season = p_season
              AND position = UPPER(p_position)
        ),
        with_fantasy_ranks AS (
            SELECT 
                *,
                RANK() OVER (ORDER BY fd_pts ASC)::INT as fd_rank,
                RANK() OVER (ORDER BY dk_pts ASC)::INT as dk_rank
            FROM position_stats
        )
        SELECT jsonb_build_object(
            'position', UPPER(p_position),
            'season', p_season,
            'teams', (
                SELECT jsonb_agg(
                    jsonb_build_object(
                        'team_id', team_id,
                        'team_abbr', team_abbr,
                        'team_name', team_name,
                        'games', games,
                        -- Core stats
                        'pts', pts_avg, 'pts_rank', pts_rank,
                        'reb', reb_avg, 'reb_rank', reb_rank,
                        'ast', ast_avg, 'ast_rank', ast_rank,
                        'fg3m', fg3m_avg, 'fg3m_rank', fg3m_rank,
                        'stl', stl_avg, 'stl_rank', stl_rank,
                        'blk', blk_avg, 'blk_rank', blk_rank,
                        'tov', tov_avg, 'tov_rank', tov_rank,
                        -- Combos
                        'pra', pra_avg, 'pra_rank', pra_rank,
                        'pr', pr_avg, 'pr_rank', pr_rank,
                        'pa', pa_avg, 'pa_rank', pa_rank,
                        'ra', ra_avg, 'ra_rank', ra_rank,
                        'bs', bs_avg, 'bs_rank', bs_rank,
                        -- Fantasy
                        'fd_pts', fd_pts, 'fd_rank', fd_rank,
                        'dk_pts', dk_pts, 'dk_rank', dk_rank,
                        -- Trends
                        'l5_pts', l5_pts_avg,
                        'l5_reb', l5_reb_avg,
                        'l5_ast', l5_ast_avg,
                        'l5_pra', l5_pra_avg
                    )
                    ORDER BY pts_avg DESC  -- Worst defense first
                )
                FROM with_fantasy_ranks
            )
        )
        INTO result;
    END IF;
    
    RETURN result;
END;
$$;

-- Grant permissions
GRANT EXECUTE ON FUNCTION get_defense_cheatsheet TO anon, authenticated, service_role;

-- ============================================================
-- Examples
-- ============================================================
-- SELECT get_defense_cheatsheet();          -- All positions averaged
-- SELECT get_defense_cheatsheet('PG');      -- Point Guards only
-- SELECT get_defense_cheatsheet('C');       -- Centers only
-- 
-- Returns:
-- {
--   "position": "PG",
--   "season": "2025-26",
--   "teams": [
--     {
--       "team_abbr": "WAS",
--       "pts": 25.41, "pts_rank": 30,   -- Worst defense
--       "reb": 9.73, "reb_rank": 28,
--       "ast": 5.95, "ast_rank": 25,
--       "fd_pts": 53.53, "fd_rank": 30,
--       ...
--     },
--     ...
--   ]
-- }



