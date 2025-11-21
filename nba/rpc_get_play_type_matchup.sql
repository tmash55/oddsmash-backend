-- ============================================================================
-- RPC Function: get_play_type_matchup
-- ============================================================================
-- Returns comprehensive play type analysis for a player vs an opponent team
-- 
-- Usage:
--   SELECT get_play_type_matchup(1628378, 1610612759);  -- Mitchell vs Spurs
--   SELECT get_play_type_matchup(1628378, 1610612759, '2025-26');
-- ============================================================================

CREATE OR REPLACE FUNCTION get_play_type_matchup(
    p_player_id BIGINT,
    p_opponent_team_id BIGINT,
    p_season VARCHAR DEFAULT '2025-26'
)
RETURNS JSON
LANGUAGE plpgsql
STABLE
AS $$
DECLARE
    v_result JSON;
    v_player_name TEXT;
    v_player_team_id BIGINT;
    v_player_team_name TEXT;
    v_player_team_abbr TEXT;
    v_opponent_team_name TEXT;
    v_opponent_team_abbr TEXT;
    v_games_played INT;
BEGIN
    -- Get player info
    SELECT 
        p.name,
        p.team_id,
        t.name,
        t.abbreviation
    INTO 
        v_player_name,
        v_player_team_id,
        v_player_team_name,
        v_player_team_abbr
    FROM nba_players_hr p
    LEFT JOIN nba_teams t ON t.team_id = p.team_id
    WHERE p.nba_player_id = p_player_id;
    
    -- Get opponent team info
    SELECT name, abbreviation
    INTO v_opponent_team_name, v_opponent_team_abbr
    FROM nba_teams
    WHERE team_id = p_opponent_team_id;
    
    -- Get max games played for this player
    SELECT MAX(games_played)
    INTO v_games_played
    FROM nba_player_play_types
    WHERE player_id = p_player_id AND season = p_season;
    
    -- Build the result JSON
    SELECT json_build_object(
        'player', json_build_object(
            'id', p_player_id,
            'name', v_player_name,
            'team_id', v_player_team_id,
            'team_name', v_player_team_name,
            'team_abbr', v_player_team_abbr,
            'games_played', v_games_played,
            'season', p_season
        ),
        'opponent', json_build_object(
            'team_id', p_opponent_team_id,
            'team_name', v_opponent_team_name,
            'team_abbr', v_opponent_team_abbr
        ),
        'play_types', COALESCE((
            SELECT json_agg(play_type_data ORDER BY player_ppg DESC)
            FROM (
                SELECT json_build_object(
                    -- Play type identifier
                    'play_type', pp.play_type,
                    'display_name', CASE pp.play_type
                        WHEN 'PRBallHandler' THEN 'PNR Ball Handler'
                        WHEN 'PRRollman' THEN 'PNR Roll Man'
                        WHEN 'Spotup' THEN 'Spot Up'
                        WHEN 'OffScreen' THEN 'Off Screen'
                        WHEN 'Postup' THEN 'Post Up'
                        WHEN 'FreeThrows' THEN 'Free Throws'
                        ELSE INITCAP(pp.play_type)
                    END,
                    
                    -- Player offensive stats
                    'player_ppg', ROUND(pp.points_per_game::numeric, 1),
                    'player_pct_of_total', ROUND(pp.pct_of_total::numeric, 1),
                    'player_ppp', ROUND(pp.ppp::numeric, 3),
                    'player_possessions', pp.possessions,
                    'player_total_points', pp.points,
                    'player_percentile', ROUND(pp.percentile::numeric * 100, 1),
                    'player_fg_pct', ROUND(pp.fg_pct::numeric * 100, 1),
                    
                    -- Opponent defensive stats
                    'opponent_def_rank', COALESCE(td.ppp_rank, ft.fta_rank),
                    'opponent_ppp_allowed', ROUND(td.ppp_allowed::numeric, 3),
                    'opponent_possessions', td.possessions,
                    'opponent_fg_pct_allowed', ROUND(td.fg_pct_allowed::numeric * 100, 1),
                    
                    -- Matchup analysis
                    'matchup_rating', CASE 
                        WHEN COALESCE(td.ppp_rank, ft.fta_rank) <= 10 THEN 'tough'
                        WHEN COALESCE(td.ppp_rank, ft.fta_rank) >= 21 THEN 'favorable'
                        ELSE 'neutral'
                    END,
                    'matchup_color', CASE 
                        WHEN COALESCE(td.ppp_rank, ft.fta_rank) <= 10 THEN 'red'
                        WHEN COALESCE(td.ppp_rank, ft.fta_rank) >= 21 THEN 'green'
                        ELSE 'yellow'
                    END,
                    
                    -- For Free Throws specifically
                    'is_free_throws', pp.play_type = 'FreeThrows',
                    'ft_pct', CASE 
                        WHEN pp.play_type = 'FreeThrows' 
                        THEN ROUND(pp.ppp::numeric * 100, 1)
                        ELSE NULL
                    END,
                    'opponent_fta_per_game', ROUND(ft.fta_per_game::numeric, 1)
                ) as play_type_data,
                pp.points_per_game as player_ppg
                
                FROM nba_player_play_types pp
                
                -- Join team defense for Synergy play types
                LEFT JOIN nba_team_defense_play_types td 
                    ON td.team_id = p_opponent_team_id 
                    AND td.season = p_season
                    AND td.play_type = pp.play_type
                    AND pp.play_type != 'FreeThrows'
                
                -- Join FTA defense for Free Throws
                LEFT JOIN nba_team_fta_defense ft
                    ON ft.team_id = p_opponent_team_id
                    AND ft.season = p_season
                    AND pp.play_type = 'FreeThrows'
                
                WHERE pp.player_id = p_player_id
                  AND pp.season = p_season
                  AND pp.possessions >= 10  -- Minimum possessions threshold
                  
            ) sub
        ), '[]'::json),
        
        -- Summary stats
        'summary', json_build_object(
            'total_play_types', (
                SELECT COUNT(*) 
                FROM nba_player_play_types 
                WHERE player_id = p_player_id 
                  AND season = p_season 
                  AND possessions >= 10
            ),
            'favorable_matchups', (
                SELECT COUNT(*)
                FROM nba_player_play_types pp
                LEFT JOIN nba_team_defense_play_types td 
                    ON td.team_id = p_opponent_team_id 
                    AND td.season = p_season
                    AND td.play_type = pp.play_type
                LEFT JOIN nba_team_fta_defense ft
                    ON ft.team_id = p_opponent_team_id
                    AND ft.season = p_season
                    AND pp.play_type = 'FreeThrows'
                WHERE pp.player_id = p_player_id
                  AND pp.season = p_season
                  AND pp.possessions >= 10
                  AND COALESCE(td.ppp_rank, ft.fta_rank) >= 21
            ),
            'tough_matchups', (
                SELECT COUNT(*)
                FROM nba_player_play_types pp
                LEFT JOIN nba_team_defense_play_types td 
                    ON td.team_id = p_opponent_team_id 
                    AND td.season = p_season
                    AND td.play_type = pp.play_type
                LEFT JOIN nba_team_fta_defense ft
                    ON ft.team_id = p_opponent_team_id
                    AND ft.season = p_season
                    AND pp.play_type = 'FreeThrows'
                WHERE pp.player_id = p_player_id
                  AND pp.season = p_season
                  AND pp.possessions >= 10
                  AND COALESCE(td.ppp_rank, ft.fta_rank) <= 10
            ),
            'favorable_pct_of_points', (
                SELECT ROUND(
                    SUM(CASE WHEN COALESCE(td.ppp_rank, ft.fta_rank) >= 21 
                        THEN pp.pct_of_total ELSE 0 END)::numeric, 1
                )
                FROM nba_player_play_types pp
                LEFT JOIN nba_team_defense_play_types td 
                    ON td.team_id = p_opponent_team_id 
                    AND td.season = p_season
                    AND td.play_type = pp.play_type
                LEFT JOIN nba_team_fta_defense ft
                    ON ft.team_id = p_opponent_team_id
                    AND ft.season = p_season
                    AND pp.play_type = 'FreeThrows'
                WHERE pp.player_id = p_player_id
                  AND pp.season = p_season
                  AND pp.possessions >= 10
            )
        )
    ) INTO v_result;
    
    RETURN v_result;
END;
$$;

-- Grant execute permission
GRANT EXECUTE ON FUNCTION get_play_type_matchup(BIGINT, BIGINT, VARCHAR) TO anon, authenticated, service_role;

-- Add comment
COMMENT ON FUNCTION get_play_type_matchup IS 
'Returns comprehensive play type analysis for a player vs an opponent team.
Includes player offensive stats, opponent defensive rankings, and matchup analysis.';

