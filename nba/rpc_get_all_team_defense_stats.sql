-- ============================================================
-- RPC: Get All Team Defense Stats by Position
-- ============================================================
-- 
-- Returns defensive stats for ALL teams against ALL positions.
-- Perfect for "Position vs Defense" rankings pages.
--
-- Usage:
--   SELECT * FROM get_all_team_defense_stats();
--   SELECT * FROM get_all_team_defense_stats('2025-26');
-- ============================================================

CREATE OR REPLACE FUNCTION get_all_team_defense_stats(
    p_season TEXT DEFAULT '2025-26'
)
RETURNS JSONB
LANGUAGE plpgsql
AS $$
DECLARE
    result JSONB;
BEGIN
    -- Step 1: Get all player box scores with position
    WITH player_games AS (
        SELECT 
            t.team_id,
            t.abbreviation as team_abbr,
            t.name as team_name,
            bs.game_id,
            bs.game_date,
            -- Use depth_chart_pos if available, else map position
            CASE 
                WHEN p.depth_chart_pos IS NOT NULL THEN p.depth_chart_pos::text
                WHEN p.position::text IN ('PG', 'SG', 'SF', 'PF', 'C') THEN p.position::text
                WHEN p.position::text = 'G' THEN 'G'
                WHEN p.position::text = 'F' THEN 'F'
                WHEN p.position::text = 'GF' THEN 'GF'
                WHEN p.position::text = 'FC' THEN 'FC'
                ELSE 'OTHER'
            END as position,
            bs.pts,
            bs.reb,
            bs.ast,
            bs.fg3m,
            bs.blk,
            bs.stl
        FROM nba_player_box_scores bs
        JOIN nba_players_hr p ON bs.player_id = p.nba_player_id
        JOIN nba_teams t ON bs.opponent_team_id = t.team_id
        WHERE bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes IS NOT NULL
          AND bs.minutes > 0
    ),
    -- Step 2: Sum all players at each position PER GAME
    game_position_totals AS (
        SELECT 
            team_id,
            team_abbr,
            team_name,
            game_id,
            game_date,
            position,
            SUM(pts) as total_pts,
            SUM(reb) as total_reb,
            SUM(ast) as total_ast,
            SUM(fg3m) as total_fg3m,
            SUM(pts + reb + ast) as total_pra
        FROM player_games
        WHERE position IN ('PG', 'SG', 'SF', 'PF', 'C')
        GROUP BY team_id, team_abbr, team_name, game_id, game_date, position
    ),
    -- Step 3: Average across games
    aggregated AS (
        SELECT 
            team_id,
            team_abbr,
            team_name,
            position,
            COUNT(DISTINCT game_id)::INTEGER as games,
            ROUND(AVG(total_pts), 1) as pts_avg,
            ROUND(AVG(total_reb), 1) as reb_avg,
            ROUND(AVG(total_ast), 1) as ast_avg,
            ROUND(AVG(total_fg3m), 1) as fg3m_avg,
            ROUND(AVG(total_pra), 1) as pra_avg
        FROM game_position_totals
        GROUP BY team_id, team_abbr, team_name, position
        HAVING COUNT(DISTINCT game_id) >= 3  -- Minimum sample size
    ),
    ranked AS (
        SELECT 
            *,
            RANK() OVER (PARTITION BY position ORDER BY pts_avg DESC) as pts_rank,
            RANK() OVER (PARTITION BY position ORDER BY reb_avg DESC) as reb_rank,
            RANK() OVER (PARTITION BY position ORDER BY ast_avg DESC) as ast_rank,
            RANK() OVER (PARTITION BY position ORDER BY pra_avg DESC) as pra_rank
        FROM aggregated
    ),
    by_position AS (
        SELECT 
            position,
            jsonb_agg(
                jsonb_build_object(
                    'team_id', team_id,
                    'team_abbr', team_abbr,
                    'team_name', team_name,
                    'games', games,
                    'pts_avg', pts_avg,
                    'pts_rank', pts_rank,
                    'reb_avg', reb_avg,
                    'reb_rank', reb_rank,
                    'ast_avg', ast_avg,
                    'ast_rank', ast_rank,
                    'pra_avg', pra_avg,
                    'pra_rank', pra_rank
                )
                ORDER BY pts_avg DESC
            ) as teams
        FROM ranked
        GROUP BY position
    )
    SELECT jsonb_build_object(
        'season', p_season,
        'generated_at', NOW(),
        'positions', (
            SELECT jsonb_object_agg(position, teams)
            FROM by_position
        )
    )
    INTO result;
    
    RETURN result;
END;
$$;

-- ============================================================
-- RPC: Get Single Team Defense Stats (all positions)
-- ============================================================
-- 
-- Returns how a specific team defends against ALL positions.
--
-- Usage:
--   SELECT * FROM get_team_defense_stats('LAL');
--   SELECT * FROM get_team_defense_stats('BOS', '2025-26');
-- ============================================================

CREATE OR REPLACE FUNCTION get_team_defense_stats(
    p_team_abbr TEXT,
    p_season TEXT DEFAULT '2025-26'
)
RETURNS JSONB
LANGUAGE plpgsql
AS $$
DECLARE
    v_team_id INTEGER;
    result JSONB;
BEGIN
    -- Get team_id
    SELECT team_id INTO v_team_id
    FROM nba_teams
    WHERE abbreviation = UPPER(p_team_abbr);
    
    IF v_team_id IS NULL THEN
        RETURN jsonb_build_object('error', 'Team not found: ' || p_team_abbr);
    END IF;

    -- Step 1: Get all player box scores with position
    WITH player_games AS (
        SELECT 
            bs.game_id,
            bs.game_date,
            CASE 
                WHEN p.depth_chart_pos IS NOT NULL THEN p.depth_chart_pos::text
                WHEN p.position::text IN ('PG', 'SG', 'SF', 'PF', 'C') THEN p.position::text
                ELSE 'OTHER'
            END as position,
            bs.pts,
            bs.reb,
            bs.ast,
            bs.fg3m,
            p.name as player_name,
            t.abbreviation as player_team
        FROM nba_player_box_scores bs
        JOIN nba_players_hr p ON bs.player_id = p.nba_player_id
        LEFT JOIN nba_teams t ON p.team_id = t.team_id
        WHERE bs.opponent_team_id = v_team_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes IS NOT NULL
          AND bs.minutes > 0
    ),
    -- Step 2: Sum all players at each position PER GAME
    game_position_totals AS (
        SELECT 
            game_id,
            game_date,
            position,
            SUM(pts) as total_pts,
            SUM(reb) as total_reb,
            SUM(ast) as total_ast,
            SUM(fg3m) as total_fg3m,
            SUM(pts + reb + ast) as total_pra
        FROM player_games
        WHERE position IN ('PG', 'SG', 'SF', 'PF', 'C')
        GROUP BY game_id, game_date, position
    ),
    -- Step 3: Average across games
    aggregated AS (
        SELECT 
            position,
            COUNT(DISTINCT game_id)::INTEGER as games,
            ROUND(AVG(total_pts), 1) as pts_avg,
            ROUND(AVG(total_reb), 1) as reb_avg,
            ROUND(AVG(total_ast), 1) as ast_avg,
            ROUND(AVG(total_fg3m), 1) as fg3m_avg,
            ROUND(AVG(total_pra), 1) as pra_avg,
            MIN(total_pts)::INTEGER as pts_min,
            MAX(total_pts)::INTEGER as pts_max
        FROM game_position_totals
        GROUP BY position
    ),
    -- Recent games per position (summed per game)
    recent_by_position AS (
        SELECT 
            position,
            jsonb_agg(
                jsonb_build_object(
                    'date', game_date,
                    'total_pts', total_pts,
                    'total_reb', total_reb,
                    'total_ast', total_ast
                )
                ORDER BY game_date DESC
            ) as recent_games
        FROM (
            SELECT *, ROW_NUMBER() OVER (PARTITION BY position ORDER BY game_date DESC) as rn
            FROM game_position_totals
        ) ranked
        WHERE rn <= 5  -- Last 5 games per position
        GROUP BY position
    )
    SELECT jsonb_build_object(
        'team_abbr', UPPER(p_team_abbr),
        'team_id', v_team_id,
        'season', p_season,
        'positions', (
            SELECT jsonb_object_agg(
                a.position,
                jsonb_build_object(
                    'games', a.games,
                    'unique_games', a.unique_games,
                    'pts_avg', a.pts_avg,
                    'reb_avg', a.reb_avg,
                    'ast_avg', a.ast_avg,
                    'fg3m_avg', a.fg3m_avg,
                    'pra_avg', a.pra_avg,
                    'pts_min', a.pts_min,
                    'pts_max', a.pts_max,
                    'recent_games', COALESCE(r.recent_games, '[]'::jsonb)
                )
            )
            FROM aggregated a
            LEFT JOIN recent_by_position r ON a.position = r.position
        )
    )
    INTO result;
    
    RETURN result;
END;
$$;

-- Grant permissions
GRANT EXECUTE ON FUNCTION get_all_team_defense_stats TO anon, authenticated;
GRANT EXECUTE ON FUNCTION get_team_defense_stats TO anon, authenticated;

-- Comments
COMMENT ON FUNCTION get_all_team_defense_stats(TEXT) IS 
'Get defensive stats for ALL teams against ALL positions. Returns rankings for each position.';

COMMENT ON FUNCTION get_team_defense_stats(TEXT, TEXT) IS 
'Get how a specific team defends against all positions. Includes recent games per position.';

