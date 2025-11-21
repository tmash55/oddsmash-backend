-- ============================================================
-- RPC: Get Teammate Out Impact Cheat Sheet
-- ============================================================
-- 
-- Returns players with betting odds where a teammate is:
-- - Currently injured (Out, Questionable, Doubtful)
-- - Has historical "teammate out" data showing performance splits
-- 
-- Shows: hit rate against current line when teammate is out,
-- stat differentials, minutes boost, etc.
--
-- Usage:
--   -- All opportunities for today
--   SELECT * FROM get_teammate_out_impact();
--
--   -- Filter by specific date
--   SELECT * FROM get_teammate_out_impact(p_dates := ARRAY['2025-12-16']);
--
--   -- Filter by market
--   SELECT * FROM get_teammate_out_impact(p_markets := ARRAY['player_points']);
--
--   -- Filter by minimum sample size
--   SELECT * FROM get_teammate_out_impact(p_min_games := 3);
-- ============================================================

DROP FUNCTION IF EXISTS get_teammate_out_impact(TEXT[], TEXT[], INTEGER, NUMERIC, TEXT);

CREATE OR REPLACE FUNCTION get_teammate_out_impact(
    p_dates TEXT[] DEFAULT NULL,          -- Game dates to include (defaults to today/tomorrow)
    p_markets TEXT[] DEFAULT NULL,        -- Markets to filter (defaults to all)
    p_min_games INTEGER DEFAULT 2,        -- Minimum games with teammate out
    p_min_hit_rate NUMERIC DEFAULT 0.60,  -- Minimum hit rate when teammate out
    p_season TEXT DEFAULT '2025-26'
)
RETURNS TABLE (
    -- Player info
    player_id BIGINT,
    player_name TEXT,
    team_abbr TEXT,
    team_id BIGINT,
    player_position TEXT,
    
    -- Game info
    game_date DATE,
    game_id BIGINT,
    opponent_abbr TEXT,
    opponent_id BIGINT,
    home_away TEXT,
    
    -- Current bet info
    market TEXT,
    line NUMERIC,
    over_odds TEXT,
    over_odds_decimal NUMERIC,
    
    -- Injured teammate info
    teammate_id BIGINT,
    teammate_name TEXT,
    teammate_position TEXT,
    teammate_injury_status TEXT,
    teammate_injury_notes TEXT,
    teammate_season_avg_pts NUMERIC,
    teammate_season_avg_reb NUMERIC,
    teammate_season_avg_ast NUMERIC,
    
    -- Performance when teammate out
    games_with_teammate_out INTEGER,
    hit_rate_teammate_out NUMERIC,
    hits_teammate_out INTEGER,
    
    -- Stat splits
    avg_stat_teammate_out NUMERIC,
    avg_stat_overall NUMERIC,
    stat_boost NUMERIC,
    stat_boost_pct NUMERIC,
    
    -- Minutes boost
    avg_minutes_teammate_out NUMERIC,
    avg_minutes_overall NUMERIC,
    minutes_boost NUMERIC,
    
    -- Team colors for UI
    primary_color TEXT,
    secondary_color TEXT,
    
    -- Confidence indicator
    opportunity_grade TEXT
)
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_target_dates DATE[];
BEGIN
    -- Default to today and tomorrow if no dates specified
    IF p_dates IS NULL OR array_length(p_dates, 1) IS NULL THEN
        v_target_dates := ARRAY[CURRENT_DATE, CURRENT_DATE + 1];
    ELSE
        v_target_dates := ARRAY(SELECT d::DATE FROM unnest(p_dates) AS d);
    END IF;

    RETURN QUERY
    WITH 
    -- Get players with odds for target dates
    players_with_odds AS (
        SELECT DISTINCT
            hr.player_id,
            hr.player_name,
            hr.team_id,
            hr.game_date,
            hr.game_id,
            hr.opponent_id,
            hr.market,
            hr.line,
            hr.over_odds,
            hr.over_odds_decimal
        FROM nba_hit_rate_profiles hr
        WHERE hr.game_date = ANY(v_target_dates)
          AND (p_markets IS NULL OR hr.market = ANY(p_markets))
          AND hr.line IS NOT NULL
    ),
    
    -- Get injured teammates for each player
    injured_teammates AS (
        SELECT 
            pwo.player_id,
            pwo.team_id,
            tm.nba_player_id AS teammate_id,
            tm.name AS teammate_name,
            COALESCE(tm.depth_chart_pos::TEXT, tm.position::TEXT) AS teammate_position,
            tm.injury_status,
            tm.injury_notes
        FROM players_with_odds pwo
        JOIN nba_players_hr tm 
            ON tm.team_id = pwo.team_id 
            AND tm.nba_player_id != pwo.player_id
            AND tm.injury_status IN ('out', 'Out', 'questionable', 'Questionable', 'doubtful', 'Doubtful')
    ),
    
    -- Calculate performance when each teammate was out
    teammate_out_stats AS (
        SELECT 
            it.player_id,
            it.teammate_id,
            pwo.market,
            pwo.line,
            COUNT(DISTINCT bs.game_id) AS games_out,
            -- Calculate hit rate for this market/line
            COUNT(*) FILTER (WHERE 
                CASE pwo.market
                    WHEN 'player_points' THEN bs.pts
                    WHEN 'player_rebounds' THEN bs.reb
                    WHEN 'player_assists' THEN bs.ast
                    WHEN 'player_threes_made' THEN bs.fg3m
                    WHEN 'player_steals' THEN bs.stl
                    WHEN 'player_blocks' THEN bs.blk
                    WHEN 'player_turnovers' THEN bs.tov
                    WHEN 'player_points_rebounds_assists' THEN bs.pts + bs.reb + bs.ast
                    WHEN 'player_points_rebounds' THEN bs.pts + bs.reb
                    WHEN 'player_points_assists' THEN bs.pts + bs.ast
                    WHEN 'player_rebounds_assists' THEN bs.reb + bs.ast
                    WHEN 'player_blocks_steals' THEN bs.blk + bs.stl
                END > pwo.line
            ) AS hits,
            -- Avg stat when teammate out
            ROUND(AVG(
                CASE pwo.market
                    WHEN 'player_points' THEN bs.pts
                    WHEN 'player_rebounds' THEN bs.reb
                    WHEN 'player_assists' THEN bs.ast
                    WHEN 'player_threes_made' THEN bs.fg3m
                    WHEN 'player_steals' THEN bs.stl
                    WHEN 'player_blocks' THEN bs.blk
                    WHEN 'player_turnovers' THEN bs.tov
                    WHEN 'player_points_rebounds_assists' THEN bs.pts + bs.reb + bs.ast
                    WHEN 'player_points_rebounds' THEN bs.pts + bs.reb
                    WHEN 'player_points_assists' THEN bs.pts + bs.ast
                    WHEN 'player_rebounds_assists' THEN bs.reb + bs.ast
                    WHEN 'player_blocks_steals' THEN bs.blk + bs.stl
                END
            ), 1) AS avg_stat_out,
            -- Avg minutes when teammate out
            ROUND(AVG(bs.minutes), 1) AS avg_minutes_out
        FROM injured_teammates it
        JOIN players_with_odds pwo 
            ON pwo.player_id = it.player_id 
            AND pwo.team_id = it.team_id
        JOIN game_players_out gpo 
            ON gpo.player_id = it.teammate_id 
            AND gpo.team_id = it.team_id
        JOIN nba_player_box_scores bs 
            ON bs.game_id = gpo.game_id 
            AND bs.player_id = it.player_id
        WHERE bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 0
        GROUP BY it.player_id, it.teammate_id, pwo.market, pwo.line
        HAVING COUNT(DISTINCT bs.game_id) >= p_min_games
    ),
    
    -- Get overall season stats for comparison
    overall_stats AS (
        SELECT 
            bs.player_id,
            ROUND(AVG(bs.pts), 1) AS avg_pts,
            ROUND(AVG(bs.reb), 1) AS avg_reb,
            ROUND(AVG(bs.ast), 1) AS avg_ast,
            ROUND(AVG(bs.fg3m), 1) AS avg_fg3m,
            ROUND(AVG(bs.stl), 1) AS avg_stl,
            ROUND(AVG(bs.blk), 1) AS avg_blk,
            ROUND(AVG(bs.tov), 1) AS avg_tov,
            ROUND(AVG(bs.pts + bs.reb + bs.ast), 1) AS avg_pra,
            ROUND(AVG(bs.pts + bs.reb), 1) AS avg_pr,
            ROUND(AVG(bs.pts + bs.ast), 1) AS avg_pa,
            ROUND(AVG(bs.reb + bs.ast), 1) AS avg_ra,
            ROUND(AVG(bs.blk + bs.stl), 1) AS avg_bs,
            ROUND(AVG(bs.minutes), 1) AS avg_minutes
        FROM nba_player_box_scores bs
        WHERE bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 0
        GROUP BY bs.player_id
    ),
    
    -- Get teammate season averages
    teammate_avgs AS (
        SELECT 
            bs.player_id,
            ROUND(AVG(bs.pts), 1) AS avg_pts,
            ROUND(AVG(bs.reb), 1) AS avg_reb,
            ROUND(AVG(bs.ast), 1) AS avg_ast
        FROM nba_player_box_scores bs
        WHERE bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 0
        GROUP BY bs.player_id
    )
    
    -- Final result
    SELECT 
        pwo.player_id::BIGINT,
        pwo.player_name::TEXT,
        t.abbreviation::TEXT AS team_abbr,
        pwo.team_id::BIGINT,
        COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT)::TEXT AS player_position,
        
        pwo.game_date,
        pwo.game_id::BIGINT,
        opp.abbreviation::TEXT AS opponent_abbr,
        pwo.opponent_id::BIGINT,
        CASE 
            WHEN g.home_team_id = pwo.team_id THEN 'home'
            ELSE 'away'
        END::TEXT AS home_away,
        
        pwo.market::TEXT,
        pwo.line,
        pwo.over_odds::TEXT,
        pwo.over_odds_decimal,
        
        it.teammate_id::BIGINT,
        it.teammate_name::TEXT,
        it.teammate_position::TEXT,
        it.injury_status::TEXT,
        it.injury_notes::TEXT,
        ta.avg_pts AS teammate_season_avg_pts,
        ta.avg_reb AS teammate_season_avg_reb,
        ta.avg_ast AS teammate_season_avg_ast,
        
        tos.games_out::INTEGER AS games_with_teammate_out,
        ROUND(tos.hits::NUMERIC / NULLIF(tos.games_out, 0), 3) AS hit_rate_teammate_out,
        tos.hits::INTEGER AS hits_teammate_out,
        
        tos.avg_stat_out AS avg_stat_teammate_out,
        CASE pwo.market
            WHEN 'player_points' THEN os.avg_pts
            WHEN 'player_rebounds' THEN os.avg_reb
            WHEN 'player_assists' THEN os.avg_ast
            WHEN 'player_threes_made' THEN os.avg_fg3m
            WHEN 'player_steals' THEN os.avg_stl
            WHEN 'player_blocks' THEN os.avg_blk
            WHEN 'player_turnovers' THEN os.avg_tov
            WHEN 'player_points_rebounds_assists' THEN os.avg_pra
            WHEN 'player_points_rebounds' THEN os.avg_pr
            WHEN 'player_points_assists' THEN os.avg_pa
            WHEN 'player_rebounds_assists' THEN os.avg_ra
            WHEN 'player_blocks_steals' THEN os.avg_bs
        END AS avg_stat_overall,
        ROUND(tos.avg_stat_out - CASE pwo.market
            WHEN 'player_points' THEN os.avg_pts
            WHEN 'player_rebounds' THEN os.avg_reb
            WHEN 'player_assists' THEN os.avg_ast
            WHEN 'player_threes_made' THEN os.avg_fg3m
            WHEN 'player_steals' THEN os.avg_stl
            WHEN 'player_blocks' THEN os.avg_blk
            WHEN 'player_turnovers' THEN os.avg_tov
            WHEN 'player_points_rebounds_assists' THEN os.avg_pra
            WHEN 'player_points_rebounds' THEN os.avg_pr
            WHEN 'player_points_assists' THEN os.avg_pa
            WHEN 'player_rebounds_assists' THEN os.avg_ra
            WHEN 'player_blocks_steals' THEN os.avg_bs
        END, 1) AS stat_boost,
        ROUND(
            (tos.avg_stat_out - CASE pwo.market
                WHEN 'player_points' THEN os.avg_pts
                WHEN 'player_rebounds' THEN os.avg_reb
                WHEN 'player_assists' THEN os.avg_ast
                WHEN 'player_threes_made' THEN os.avg_fg3m
                WHEN 'player_steals' THEN os.avg_stl
                WHEN 'player_blocks' THEN os.avg_blk
                WHEN 'player_turnovers' THEN os.avg_tov
                WHEN 'player_points_rebounds_assists' THEN os.avg_pra
                WHEN 'player_points_rebounds' THEN os.avg_pr
                WHEN 'player_points_assists' THEN os.avg_pa
                WHEN 'player_rebounds_assists' THEN os.avg_ra
                WHEN 'player_blocks_steals' THEN os.avg_bs
            END) / NULLIF(CASE pwo.market
                WHEN 'player_points' THEN os.avg_pts
                WHEN 'player_rebounds' THEN os.avg_reb
                WHEN 'player_assists' THEN os.avg_ast
                WHEN 'player_threes_made' THEN os.avg_fg3m
                WHEN 'player_steals' THEN os.avg_stl
                WHEN 'player_blocks' THEN os.avg_blk
                WHEN 'player_turnovers' THEN os.avg_tov
                WHEN 'player_points_rebounds_assists' THEN os.avg_pra
                WHEN 'player_points_rebounds' THEN os.avg_pr
                WHEN 'player_points_assists' THEN os.avg_pa
                WHEN 'player_rebounds_assists' THEN os.avg_ra
                WHEN 'player_blocks_steals' THEN os.avg_bs
            END, 0) * 100
        , 1) AS stat_boost_pct,
        
        tos.avg_minutes_out AS avg_minutes_teammate_out,
        os.avg_minutes AS avg_minutes_overall,
        ROUND(tos.avg_minutes_out - os.avg_minutes, 1) AS minutes_boost,
        
        t.primary_color::TEXT,
        t.secondary_color::TEXT,
        
        -- Grade the opportunity
        CASE 
            WHEN tos.games_out >= 5 
                 AND ROUND(tos.hits::NUMERIC / NULLIF(tos.games_out, 0), 3) >= 0.80 
                 AND tos.avg_stat_out > CASE pwo.market
                    WHEN 'player_points' THEN os.avg_pts
                    WHEN 'player_rebounds' THEN os.avg_reb
                    WHEN 'player_assists' THEN os.avg_ast
                    WHEN 'player_threes_made' THEN os.avg_fg3m
                    WHEN 'player_steals' THEN os.avg_stl
                    WHEN 'player_blocks' THEN os.avg_blk
                    WHEN 'player_turnovers' THEN os.avg_tov
                    WHEN 'player_points_rebounds_assists' THEN os.avg_pra
                    WHEN 'player_points_rebounds' THEN os.avg_pr
                    WHEN 'player_points_assists' THEN os.avg_pa
                    WHEN 'player_rebounds_assists' THEN os.avg_ra
                    WHEN 'player_blocks_steals' THEN os.avg_bs
                END THEN 'A'
            WHEN tos.games_out >= 3 
                 AND ROUND(tos.hits::NUMERIC / NULLIF(tos.games_out, 0), 3) >= 0.70 THEN 'B'
            WHEN ROUND(tos.hits::NUMERIC / NULLIF(tos.games_out, 0), 3) >= 0.60 THEN 'C'
            ELSE 'D'
        END::TEXT AS opportunity_grade
        
    FROM players_with_odds pwo
    JOIN injured_teammates it 
        ON it.player_id = pwo.player_id 
        AND it.team_id = pwo.team_id
    JOIN teammate_out_stats tos 
        ON tos.player_id = pwo.player_id 
        AND tos.teammate_id = it.teammate_id
        AND tos.market = pwo.market
    JOIN overall_stats os ON os.player_id = pwo.player_id
    LEFT JOIN teammate_avgs ta ON ta.player_id = it.teammate_id
    JOIN nba_players_hr p ON p.nba_player_id = pwo.player_id
    JOIN nba_teams t ON t.team_id = pwo.team_id
    JOIN nba_teams opp ON opp.team_id = pwo.opponent_id
    LEFT JOIN nba_games_hr g ON g.game_id = pwo.game_id
    WHERE ROUND(tos.hits::NUMERIC / NULLIF(tos.games_out, 0), 3) >= p_min_hit_rate
    ORDER BY 
        -- Prioritize: better grade, higher hit rate, more games
        CASE 
            WHEN tos.games_out >= 5 
                 AND ROUND(tos.hits::NUMERIC / NULLIF(tos.games_out, 0), 3) >= 0.80 THEN 1
            WHEN tos.games_out >= 3 
                 AND ROUND(tos.hits::NUMERIC / NULLIF(tos.games_out, 0), 3) >= 0.70 THEN 2
            ELSE 3
        END,
        ROUND(tos.hits::NUMERIC / NULLIF(tos.games_out, 0), 3) DESC,
        tos.games_out DESC,
        pwo.game_date;
END;
$$;

-- Grant permissions
GRANT EXECUTE ON FUNCTION get_teammate_out_impact(TEXT[], TEXT[], INTEGER, NUMERIC, TEXT) TO anon;
GRANT EXECUTE ON FUNCTION get_teammate_out_impact(TEXT[], TEXT[], INTEGER, NUMERIC, TEXT) TO authenticated;
GRANT EXECUTE ON FUNCTION get_teammate_out_impact(TEXT[], TEXT[], INTEGER, NUMERIC, TEXT) TO service_role;

COMMENT ON FUNCTION get_teammate_out_impact IS 
'Returns betting opportunities where a teammate is injured/questionable, 
showing historical performance splits when that teammate was out.
Includes hit rate against current line, stat boost, minutes boost.';

-- ============================================================
-- Example usage:
-- ============================================================
-- 
-- 1. All opportunities for today:
--    SELECT * FROM get_teammate_out_impact();
--
-- 2. Filter by date:
--    SELECT * FROM get_teammate_out_impact(p_dates := ARRAY['2025-12-16']);
--
-- 3. Filter by market:
--    SELECT * FROM get_teammate_out_impact(p_markets := ARRAY['player_points', 'player_rebounds']);
--
-- 4. Higher sample size requirement:
--    SELECT * FROM get_teammate_out_impact(p_min_games := 5, p_min_hit_rate := 0.75);
--
-- Example output:
-- {
--   player_name: "Keldon Johnson",
--   team_abbr: "SAS",
--   market: "player_points",
--   line: 14.5,
--   
--   teammate_name: "Victor Wembanyama",
--   teammate_injury_status: "questionable",
--   teammate_injury_notes: "Knee",
--   teammate_season_avg_pts: 24.2,
--   
--   games_with_teammate_out: 8,
--   hit_rate_teammate_out: 0.875,
--   hits_teammate_out: 7,
--   
--   avg_stat_teammate_out: 18.2,
--   avg_stat_overall: 14.1,
--   stat_boost: 4.1,
--   stat_boost_pct: 29.1,
--   
--   avg_minutes_teammate_out: 34.2,
--   avg_minutes_overall: 30.4,
--   minutes_boost: 3.8,
--   
--   opportunity_grade: "A"
-- }
-- ============================================================


