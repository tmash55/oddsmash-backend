-- ============================================================================
-- RPC Function: get_shot_zone_matchup
-- ============================================================================
-- Returns player shooting zones with opponent defensive rankings
-- 
-- Usage:
--   SELECT get_shot_zone_matchup(1628983, 1610612759);  -- Player vs Spurs
--   SELECT get_shot_zone_matchup(1628983, 1610612759, '2025-26');
--
-- Returns JSON with:
--   - player info
--   - opponent info  
--   - zones array with player shooting + opponent defense + matchup rating
--   - summary stats
-- ============================================================================

CREATE OR REPLACE FUNCTION get_shot_zone_matchup(
    p_player_id BIGINT,
    p_opponent_team_id BIGINT,
    p_season VARCHAR DEFAULT '2025-26'
)
RETURNS JSON AS $$
DECLARE
    v_player_name TEXT;
    v_player_team_id BIGINT;
    v_player_team_name TEXT;
    v_player_team_abbr TEXT;
    v_opponent_team_name TEXT;
    v_opponent_team_abbr TEXT;
    v_result JSONB;
    v_zones JSONB[] := '{}';
    v_total_points INT := 0;
    v_favorable_zones INT := 0;
    v_tough_zones INT := 0;
    v_favorable_pct_of_points NUMERIC := 0;
    v_neutral_pct_of_points NUMERIC := 0;
    v_tough_pct_of_points NUMERIC := 0;
    r RECORD;
BEGIN
    -- Get player info
    SELECT p.name, p.team_id, t.name, t.abbreviation
    INTO v_player_name, v_player_team_id, v_player_team_name, v_player_team_abbr
    FROM nba_players_hr p
    LEFT JOIN nba_teams t ON t.team_id = p.team_id
    WHERE p.nba_player_id = p_player_id;
    
    IF v_player_name IS NULL THEN
        RETURN json_build_object('error', 'Player not found');
    END IF;
    
    -- Get opponent team info
    SELECT name, abbreviation
    INTO v_opponent_team_name, v_opponent_team_abbr
    FROM nba_teams
    WHERE team_id = p_opponent_team_id;
    
    IF v_opponent_team_name IS NULL THEN
        RETURN json_build_object('error', 'Opponent team not found');
    END IF;
    
    -- Get total points for calculating percentages
    SELECT COALESCE(SUM(points), 0)
    INTO v_total_points
    FROM nba_player_shot_zones
    WHERE player_id = p_player_id AND season = p_season;

    -- Fetch player zones with opponent defense
    FOR r IN (
        SELECT
            psz.zone,
            psz.fgm,
            psz.fga,
            psz.fg_pct AS player_fg_pct,
            psz.points,
            psz.pct_of_total,
            tdsz.opp_fg_pct,
            tdsz.rank AS opponent_def_rank
        FROM nba_player_shot_zones psz
        LEFT JOIN nba_team_defense_shot_zones tdsz
            ON tdsz.team_id = p_opponent_team_id
            AND tdsz.season = psz.season
            AND tdsz.zone = psz.zone
        WHERE psz.player_id = p_player_id
          AND psz.season = p_season
          AND psz.fga > 0  -- Only zones where player has attempted shots
        ORDER BY psz.pct_of_total DESC  -- Sort by importance to player
    ) LOOP
        DECLARE
            v_matchup_rating TEXT;
            v_matchup_color TEXT;
            v_display_name TEXT;
        BEGIN
            -- Determine matchup rating based on opponent's defensive rank
            -- Rank 1-10 = best defense = tough for shooter
            -- Rank 21-30 = worst defense = favorable for shooter
            IF r.opponent_def_rank IS NULL THEN
                v_matchup_rating := 'N/A';
                v_matchup_color := 'gray';
            ELSIF r.opponent_def_rank <= 10 THEN
                v_matchup_rating := 'tough';
                v_matchup_color := 'red';
                v_tough_zones := v_tough_zones + 1;
                v_tough_pct_of_points := v_tough_pct_of_points + COALESCE(r.pct_of_total, 0);
            ELSIF r.opponent_def_rank >= 21 THEN
                v_matchup_rating := 'favorable';
                v_matchup_color := 'green';
                v_favorable_zones := v_favorable_zones + 1;
                v_favorable_pct_of_points := v_favorable_pct_of_points + COALESCE(r.pct_of_total, 0);
            ELSE
                v_matchup_rating := 'neutral';
                v_matchup_color := 'yellow';
                v_neutral_pct_of_points := v_neutral_pct_of_points + COALESCE(r.pct_of_total, 0);
            END IF;
            
            -- Friendly display names
            v_display_name := CASE
                WHEN r.zone = 'In The Paint (Non-RA)' THEN 'In The Paint'
                WHEN r.zone = 'Above the Break 3' THEN 'Above Break 3'
                ELSE r.zone
            END;

            v_zones := array_append(v_zones, jsonb_build_object(
                'zone', r.zone,
                'display_name', v_display_name,
                'player_fgm', r.fgm,
                'player_fga', r.fga,
                'player_fg_pct', r.player_fg_pct,
                'player_points', r.points,
                'player_pct_of_total', r.pct_of_total,
                'opponent_def_rank', r.opponent_def_rank,
                'opponent_opp_fg_pct', r.opp_fg_pct,
                'matchup_rating', v_matchup_rating,
                'matchup_color', v_matchup_color
            ));
        END;
    END LOOP;

    -- Build final result
    v_result := jsonb_build_object(
        'player', jsonb_build_object(
            'id', p_player_id,
            'name', v_player_name,
            'team_id', v_player_team_id,
            'team_name', v_player_team_name,
            'team_abbr', v_player_team_abbr,
            'total_points', v_total_points,
            'season', p_season
        ),
        'opponent', jsonb_build_object(
            'team_id', p_opponent_team_id,
            'team_name', v_opponent_team_name,
            'team_abbr', v_opponent_team_abbr
        ),
        'zones', v_zones,
        'summary', jsonb_build_object(
            'total_zones_shown', array_length(v_zones, 1),
            'favorable_zones', v_favorable_zones,
            'neutral_zones', array_length(v_zones, 1) - v_favorable_zones - v_tough_zones,
            'tough_zones', v_tough_zones,
            'favorable_pct_of_points', ROUND(v_favorable_pct_of_points, 1),
            'neutral_pct_of_points', ROUND(v_neutral_pct_of_points, 1),
            'tough_pct_of_points', ROUND(v_tough_pct_of_points, 1)
        ),
        'methodology', jsonb_build_object(
            'data_source', 'Official NBA.com API',
            'defense_ranking', 'Teams ranked 1-30 by opponent FG% allowed per zone. Rank 1 = best defense (lowest FG% allowed).',
            'matchup_ratings', 'Rank 1-10 = Tough (red), Rank 11-20 = Neutral (yellow), Rank 21-30 = Favorable (green)'
        )
    );

    RETURN v_result;
END;
$$ LANGUAGE plpgsql;

-- ============================================================================
-- Grant permissions
-- ============================================================================
GRANT EXECUTE ON FUNCTION get_shot_zone_matchup(BIGINT, BIGINT, VARCHAR) TO authenticated;
GRANT EXECUTE ON FUNCTION get_shot_zone_matchup(BIGINT, BIGINT, VARCHAR) TO anon;

