-- ============================================================
-- RPC: Get Team Defense Stats by Position
-- ============================================================
-- 
-- Returns how a team defends against a specific position.
-- Calculates stats allowed from nba_player_box_scores.
--
-- Usage:
--   SELECT * FROM get_team_defense_by_position('LAL', 'PG');
--   SELECT * FROM get_team_defense_by_position('BOS', 'C', '2025-26', 20);
--
-- Parameters:
--   p_team_abbr: Team abbreviation (e.g., 'LAL', 'BOS')
--   p_position: Position to analyze ('PG', 'SG', 'SF', 'PF', 'C')
--   p_season: Season (default: '2025-26')
--   p_limit: Max games to analyze (default: 50)
-- ============================================================

CREATE OR REPLACE FUNCTION get_team_defense_by_position(
    p_team_abbr TEXT,
    p_position TEXT,
    p_season TEXT DEFAULT '2025-26',
    p_limit INTEGER DEFAULT 50
)
RETURNS JSONB
LANGUAGE plpgsql
AS $$
DECLARE
    v_team_id INTEGER;
    result JSONB;
BEGIN
    -- Get team_id from abbreviation
    SELECT team_id INTO v_team_id
    FROM nba_teams
    WHERE abbreviation = UPPER(p_team_abbr);
    
    IF v_team_id IS NULL THEN
        RETURN jsonb_build_object('error', 'Team not found: ' || p_team_abbr);
    END IF;

    -- Calculate stats allowed to position
    WITH position_matchups AS (
        SELECT 
            bs.player_id,
            bs.game_id,
            bs.game_date,
            bs.pts,
            bs.reb,
            bs.ast,
            bs.fg3m,
            bs.blk,
            bs.stl,
            bs.tov,
            bs.fgm,
            bs.fga,
            bs.minutes,
            p.name as player_name,
            p.depth_chart_pos,
            t.abbreviation as player_team
        FROM nba_player_box_scores bs
        JOIN nba_players_hr p ON bs.player_id = p.nba_player_id
        LEFT JOIN nba_teams t ON p.team_id = t.team_id
        WHERE bs.opponent_team_id = v_team_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes IS NOT NULL
          AND bs.minutes > 10  -- Meaningful playing time
          AND (
              p.depth_chart_pos = UPPER(p_position)
              OR (p.depth_chart_pos IS NULL AND p.position = UPPER(p_position))
          )
        ORDER BY bs.game_date DESC
        LIMIT p_limit
    ),
    aggregated AS (
        SELECT
            COUNT(*)::INTEGER as games_analyzed,
            COUNT(DISTINCT game_id)::INTEGER as unique_games,
            COUNT(DISTINCT player_id)::INTEGER as unique_players,
            ROUND(AVG(pts), 1) as pts_allowed_avg,
            ROUND(AVG(reb), 1) as reb_allowed_avg,
            ROUND(AVG(ast), 1) as ast_allowed_avg,
            ROUND(AVG(fg3m), 1) as fg3m_allowed_avg,
            ROUND(AVG(pts + reb + ast), 1) as pra_allowed_avg,
            ROUND(AVG(blk), 1) as blk_allowed_avg,
            ROUND(AVG(stl), 1) as stl_allowed_avg,
            MIN(pts) as pts_min,
            MAX(pts) as pts_max,
            ROUND(STDDEV(pts), 1) as pts_stddev
        FROM position_matchups
    ),
    recent_games AS (
        SELECT jsonb_agg(
            jsonb_build_object(
                'player_name', player_name,
                'player_team', player_team,
                'date', game_date,
                'pts', pts,
                'reb', reb,
                'ast', ast,
                'fg3m', fg3m,
                'minutes', minutes
            )
            ORDER BY game_date DESC
        ) as games
        FROM (
            SELECT * FROM position_matchups LIMIT 10
        ) recent
    )
    SELECT jsonb_build_object(
        'team', p_team_abbr,
        'position', UPPER(p_position),
        'season', p_season,
        'stats', (SELECT row_to_json(aggregated.*)::jsonb FROM aggregated),
        'recent_games', COALESCE((SELECT games FROM recent_games), '[]'::jsonb)
    )
    INTO result;
    
    RETURN result;
END;
$$;

-- ============================================================
-- RPC: Get All Teams Defense Rankings by Position
-- ============================================================
-- 
-- Returns rankings for ALL teams defending a specific position.
-- Useful for "Position vs Defense" leaderboards.
--
-- Usage:
--   SELECT * FROM get_all_teams_defense_by_position('PG');
-- ============================================================

CREATE OR REPLACE FUNCTION get_all_teams_defense_by_position(
    p_position TEXT,
    p_season TEXT DEFAULT '2025-26'
)
RETURNS JSONB
LANGUAGE plpgsql
AS $$
DECLARE
    result JSONB;
BEGIN
    WITH team_defense AS (
        SELECT 
            t.team_id,
            t.abbreviation as team_abbr,
            t.name as team_name,
            COUNT(*)::INTEGER as games_analyzed,
            ROUND(AVG(bs.pts), 1) as pts_allowed_avg,
            ROUND(AVG(bs.reb), 1) as reb_allowed_avg,
            ROUND(AVG(bs.ast), 1) as ast_allowed_avg,
            ROUND(AVG(bs.fg3m), 1) as fg3m_allowed_avg,
            ROUND(AVG(bs.pts + bs.reb + bs.ast), 1) as pra_allowed_avg
        FROM nba_player_box_scores bs
        JOIN nba_players_hr p ON bs.player_id = p.nba_player_id
        JOIN nba_teams t ON bs.opponent_team_id = t.team_id
        WHERE bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes IS NOT NULL
          AND bs.minutes > 10
          AND (
              p.depth_chart_pos = UPPER(p_position)
              OR (p.depth_chart_pos IS NULL AND p.position = UPPER(p_position))
          )
        GROUP BY t.team_id, t.abbreviation, t.name
        HAVING COUNT(*) >= 5  -- Minimum sample size
    ),
    ranked AS (
        -- Rank 1 = best defense (allows least), Rank 30 = worst defense (allows most)
        SELECT 
            *,
            RANK() OVER (ORDER BY pts_allowed_avg ASC) as pts_rank,
            RANK() OVER (ORDER BY reb_allowed_avg ASC) as reb_rank,
            RANK() OVER (ORDER BY ast_allowed_avg ASC) as ast_rank,
            RANK() OVER (ORDER BY pra_allowed_avg ASC) as pra_rank
        FROM team_defense
    )
    SELECT jsonb_build_object(
        'position', UPPER(p_position),
        'season', p_season,
        'teams', (
            SELECT jsonb_agg(
                jsonb_build_object(
                    'team_abbr', team_abbr,
                    'team_name', team_name,
                    'games', games_analyzed,
                    'pts_avg', pts_allowed_avg,
                    'pts_rank', pts_rank,
                    'reb_avg', reb_allowed_avg,
                    'reb_rank', reb_rank,
                    'ast_avg', ast_allowed_avg,
                    'ast_rank', ast_rank,
                    'pra_avg', pra_allowed_avg,
                    'pra_rank', pra_rank
                )
                ORDER BY pts_allowed_avg DESC
            )
            FROM ranked
        )
    )
    INTO result;
    
    RETURN result;
END;
$$;

-- ============================================================
-- Grant permissions
-- ============================================================
GRANT EXECUTE ON FUNCTION get_team_defense_by_position TO anon, authenticated;
GRANT EXECUTE ON FUNCTION get_all_teams_defense_by_position TO anon, authenticated;





