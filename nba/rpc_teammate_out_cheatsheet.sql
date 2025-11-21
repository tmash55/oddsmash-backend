-- ============================================================
-- TEAMMATE OUT CHEATSHEET - 3 RPC FUNCTIONS
-- ============================================================
-- 
-- Function 1: get_teammate_out_cheatsheet() - Initial page load
-- Function 2: get_available_teammates() - Dropdown population
-- Function 3: get_teammate_out_stats() - Recalculate on selection change
--
-- ============================================================


-- ============================================================
-- FUNCTION 1: Initial Cheatsheet Load
-- ============================================================
-- Returns players with odds where a high-impact teammate is injured.
-- Default: Shows the highest-minute injured teammate for each player.
-- Sorted by teammate impact (avg minutes).
--
-- Usage:
--   SELECT * FROM get_teammate_out_cheatsheet();
--   SELECT * FROM get_teammate_out_cheatsheet(p_markets := ARRAY['player_points']);
-- ============================================================

DROP FUNCTION IF EXISTS get_teammate_out_cheatsheet(TEXT[], TEXT[], INTEGER, NUMERIC, TEXT);

CREATE OR REPLACE FUNCTION get_teammate_out_cheatsheet(
    p_dates TEXT[] DEFAULT NULL,
    p_markets TEXT[] DEFAULT NULL,
    p_min_games INTEGER DEFAULT 2,
    p_min_teammate_minutes NUMERIC DEFAULT 15.0,  -- Only show teammates who avg 15+ min
    p_season TEXT DEFAULT '2025-26'
)
RETURNS TABLE (
    -- Player info
    player_id BIGINT,
    player_name TEXT,
    team_abbr TEXT,
    team_id BIGINT,
    player_position TEXT,
    primary_color TEXT,
    secondary_color TEXT,
    
    -- Game info
    game_date DATE,
    game_id BIGINT,
    opponent_abbr TEXT,
    opponent_id BIGINT,
    home_away TEXT,
    
    -- Bet info
    market TEXT,
    line NUMERIC,
    over_odds TEXT,
    over_odds_decimal NUMERIC,
    odds_selection_id TEXT,
    event_id TEXT,
    
    -- Default injured teammate (highest impact)
    default_teammate_id BIGINT,
    default_teammate_name TEXT,
    default_teammate_position TEXT,
    default_teammate_injury_status TEXT,
    default_teammate_injury_notes TEXT,
    default_teammate_avg_minutes NUMERIC,
    default_teammate_avg_pts NUMERIC,
    default_teammate_avg_reb NUMERIC,
    default_teammate_avg_ast NUMERIC,
    
    -- Stats when default teammate is out
    games_with_teammate_out INTEGER,
    hits INTEGER,
    hit_rate NUMERIC,
    avg_stat_when_out NUMERIC,
    avg_stat_overall NUMERIC,
    stat_boost NUMERIC,
    stat_boost_pct NUMERIC,
    avg_minutes_when_out NUMERIC,
    avg_minutes_overall NUMERIC,
    minutes_boost NUMERIC,
    
    -- Additional stat boosts when teammate is out
    usage_when_out NUMERIC,
    usage_overall NUMERIC,
    usage_boost NUMERIC,
    fga_when_out NUMERIC,
    fga_overall NUMERIC,
    fga_boost NUMERIC,
    fg3a_when_out NUMERIC,
    fg3a_overall NUMERIC,
    fg3a_boost NUMERIC,
    
    -- Rebound stats when teammate is out
    oreb_when_out NUMERIC,
    oreb_overall NUMERIC,
    oreb_boost NUMERIC,
    dreb_when_out NUMERIC,
    dreb_overall NUMERIC,
    dreb_boost NUMERIC,
    reb_when_out NUMERIC,
    reb_overall NUMERIC,
    reb_boost NUMERIC,
    
    -- Playmaking stats when teammate is out
    passes_when_out NUMERIC,
    passes_overall NUMERIC,
    passes_boost NUMERIC,
    potential_ast_when_out NUMERIC,
    potential_ast_overall NUMERIC,
    potential_ast_boost NUMERIC,
    
    -- How many other injured teammates are available
    other_injured_teammates_count INTEGER,
    
    -- Opportunity grade and score
    opportunity_grade TEXT,
    confidence_score NUMERIC
)
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_target_dates DATE[];
BEGIN
    -- Default to today and tomorrow
    IF p_dates IS NULL OR array_length(p_dates, 1) IS NULL THEN
        v_target_dates := ARRAY[CURRENT_DATE, CURRENT_DATE + 1];
    ELSE
        v_target_dates := ARRAY(SELECT d::DATE FROM unnest(p_dates) AS d);
    END IF;

    RETURN QUERY
    WITH 
    -- Players with odds for target dates
    players_with_odds AS (
        SELECT DISTINCT
            hr.player_id,
            p.name AS player_name,  -- Join to get player name
            hr.team_id,
            hr.game_date,
            hr.game_id,
            hr.opponent_team_id AS opponent_id,  -- Fixed: correct column name
            hr.market,
            hr.line,
            hr.over_price AS over_odds,
            hr.over_price_decimal AS over_odds_decimal,
            hr.odds_selection_id,
            hr.event_id
        FROM nba_hit_rate_profiles hr
        JOIN nba_players_hr p ON p.nba_player_id = hr.player_id
        WHERE hr.game_date = ANY(v_target_dates)
          AND (p_markets IS NULL OR hr.market = ANY(p_markets))
          AND hr.line IS NOT NULL
    ),
    
    -- Get injured teammates with their season averages
    injured_teammates_with_stats AS (
        SELECT 
            pwo.player_id,
            pwo.team_id,
            pwo.market,
            tm.nba_player_id AS teammate_id,
            tm.name AS teammate_name,
            COALESCE(tm.depth_chart_pos::TEXT, tm.position::TEXT) AS teammate_position,
            tm.injury_status,
            tm.injury_notes,
            -- Teammate's season averages
            COALESCE(tavg.avg_minutes, 0) AS teammate_avg_minutes,
            COALESCE(tavg.avg_pts, 0) AS teammate_avg_pts,
            COALESCE(tavg.avg_reb, 0) AS teammate_avg_reb,
            COALESCE(tavg.avg_ast, 0) AS teammate_avg_ast
        FROM players_with_odds pwo
        JOIN nba_players_hr tm 
            ON tm.team_id = pwo.team_id 
            AND tm.nba_player_id != pwo.player_id
            AND LOWER(tm.injury_status::TEXT) IN ('out', 'questionable', 'doubtful')
        LEFT JOIN (
            SELECT 
                bs.player_id,
                ROUND(AVG(bs.minutes), 1) AS avg_minutes,
                ROUND(AVG(bs.pts), 1) AS avg_pts,
                ROUND(AVG(bs.reb), 1) AS avg_reb,
                ROUND(AVG(bs.ast), 1) AS avg_ast
            FROM nba_player_box_scores bs
            WHERE bs.season = p_season AND bs.season_type != 'Preseason' AND bs.minutes > 0
            GROUP BY bs.player_id
        ) tavg ON tavg.player_id = tm.nba_player_id
        WHERE COALESCE(tavg.avg_minutes, 0) >= p_min_teammate_minutes
    ),
    
    -- Calculate performance when each teammate was out
    teammate_out_performance AS (
        SELECT 
            it.player_id,
            it.teammate_id,
            pwo.market,
            pwo.line,
            COUNT(DISTINCT bs.game_id) AS games_out,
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
            ROUND(AVG(bs.minutes), 1) AS avg_minutes_out,
            -- Additional stats when teammate is out
            ROUND(AVG(bs.usage_pct), 1) AS avg_usage_out,
            ROUND(AVG(bs.fga), 1) AS avg_fga_out,
            ROUND(AVG(bs.fg3a), 1) AS avg_fg3a_out,
            -- Rebound stats when teammate is out
            ROUND(AVG(bs.oreb), 1) AS avg_oreb_out,
            ROUND(AVG(bs.dreb), 1) AS avg_dreb_out,
            ROUND(AVG(bs.reb), 1) AS avg_reb_out,
            -- Playmaking stats when teammate is out
            ROUND(AVG(bs.passes), 1) AS avg_passes_out,
            ROUND(AVG(bs.potential_assists), 1) AS avg_potential_ast_out
        FROM injured_teammates_with_stats it
        JOIN players_with_odds pwo 
            ON pwo.player_id = it.player_id 
            AND pwo.market = it.market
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
    
    -- Overall season stats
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
            ROUND(AVG(bs.minutes), 1) AS avg_minutes,
            -- Additional stats
            ROUND(AVG(bs.usage_pct), 1) AS avg_usage,
            ROUND(AVG(bs.fga), 1) AS avg_fga,
            ROUND(AVG(bs.fg3a), 1) AS avg_fg3a,
            -- Rebound stats (avg_reb already defined above for market calculations)
            ROUND(AVG(bs.oreb), 1) AS avg_oreb,
            ROUND(AVG(bs.dreb), 1) AS avg_dreb,
            -- Playmaking stats
            ROUND(AVG(bs.passes), 1) AS avg_passes,
            ROUND(AVG(bs.potential_assists), 1) AS avg_potential_ast
        FROM nba_player_box_scores bs
        WHERE bs.season = p_season AND bs.season_type != 'Preseason' AND bs.minutes > 0
        GROUP BY bs.player_id
    ),
    
    -- Rank teammates by minutes (highest = most impactful)
    ranked_teammates AS (
        SELECT 
            it.*,
            top.games_out,
            top.hits,
            top.avg_stat_out,
            top.avg_minutes_out,
            top.avg_usage_out,
            top.avg_fga_out,
            top.avg_fg3a_out,
            top.avg_oreb_out,
            top.avg_dreb_out,
            top.avg_reb_out,
            top.avg_passes_out,
            top.avg_potential_ast_out,
            ROW_NUMBER() OVER (
                PARTITION BY it.player_id, it.market 
                ORDER BY it.teammate_avg_minutes DESC
            ) AS impact_rank
        FROM injured_teammates_with_stats it
        JOIN teammate_out_performance top 
            ON top.player_id = it.player_id 
            AND top.teammate_id = it.teammate_id
            AND top.market = it.market
    ),
    
    -- Count other injured teammates
    other_teammates_count AS (
        SELECT 
            rt2.player_id,
            rt2.market,
            COUNT(*) - 1 AS other_count
        FROM ranked_teammates rt2
        GROUP BY rt2.player_id, rt2.market
    ),
    
    -- Calculate confidence scores first
    with_scores AS (
        SELECT 
            pwo.*,
            rt.teammate_id,
            rt.teammate_name,
            rt.teammate_position,
            rt.injury_status,
            rt.injury_notes,
            rt.teammate_avg_minutes,
            rt.teammate_avg_pts,
            rt.teammate_avg_reb,
            rt.teammate_avg_ast,
            rt.games_out,
            rt.hits,
            rt.avg_stat_out,
            rt.avg_minutes_out,
            rt.avg_usage_out,
            rt.avg_fga_out,
            rt.avg_fg3a_out,
            rt.avg_oreb_out,
            rt.avg_dreb_out,
            rt.avg_reb_out,
            rt.avg_passes_out,
            rt.avg_potential_ast_out,
            os.avg_pts AS os_avg_pts, os.avg_reb AS os_avg_reb, os.avg_ast AS os_avg_ast, 
            os.avg_fg3m AS os_avg_fg3m, os.avg_stl AS os_avg_stl, os.avg_blk AS os_avg_blk, os.avg_tov AS os_avg_tov,
            os.avg_pra AS os_avg_pra, os.avg_pr AS os_avg_pr, os.avg_pa AS os_avg_pa, os.avg_ra AS os_avg_ra, 
            os.avg_bs AS os_avg_bs, os.avg_minutes AS os_avg_minutes,
            os.avg_usage AS os_avg_usage, os.avg_fga AS os_avg_fga, os.avg_fg3a AS os_avg_fg3a,
            os.avg_oreb AS os_avg_oreb, os.avg_dreb AS os_avg_dreb,
            os.avg_passes AS os_avg_passes, os.avg_potential_ast AS os_avg_potential_ast,
            p.depth_chart_pos AS p_depth_chart_pos,
            p.position AS p_position,
            t.abbreviation AS t_abbr,
            t.primary_color AS t_primary,
            t.secondary_color AS t_secondary,
            opp.abbreviation AS opp_abbr,
            g.home_team_id,
            COALESCE(otc.other_count, 0) AS other_count,
            -- Calculate confidence score
            ROUND(
                (COALESCE(rt.hits::NUMERIC / NULLIF(rt.games_out, 0), 0) * 35) +
                (LEAST(rt.games_out, 10)::NUMERIC / 10 * 25) +
                (CASE 
                    WHEN (rt.avg_stat_out - CASE pwo.market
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
                    END) > 0 THEN LEAST(20, (rt.avg_stat_out - CASE pwo.market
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
                    END) * 4)
                    ELSE 0
                END) +
                (LEAST(rt.teammate_avg_minutes, 35)::NUMERIC / 35 * 20)
            , 1) AS confidence_score_val
        FROM players_with_odds pwo
        JOIN ranked_teammates rt 
            ON rt.player_id = pwo.player_id 
            AND rt.market = pwo.market
            AND rt.impact_rank = 1
        JOIN overall_stats os ON os.player_id = pwo.player_id
        JOIN nba_players_hr p ON p.nba_player_id = pwo.player_id
        JOIN nba_teams t ON t.team_id = pwo.team_id
        JOIN nba_teams opp ON opp.team_id = pwo.opponent_id
        LEFT JOIN nba_games_hr g ON g.game_id = pwo.game_id
        LEFT JOIN other_teammates_count otc 
            ON otc.player_id = pwo.player_id 
            AND otc.market = pwo.market
    )
    
    -- Final output with grade derived from score
    SELECT 
        ws.player_id::BIGINT,
        ws.player_name::TEXT,
        ws.t_abbr::TEXT,
        ws.team_id::BIGINT,
        COALESCE(ws.p_depth_chart_pos::TEXT, ws.p_position::TEXT)::TEXT,
        ws.t_primary::TEXT,
        ws.t_secondary::TEXT,
        
        ws.game_date,
        ws.game_id::BIGINT,
        ws.opp_abbr::TEXT,
        ws.opponent_id::BIGINT,
        CASE WHEN ws.home_team_id = ws.team_id THEN 'home' ELSE 'away' END::TEXT,
        
        ws.market::TEXT,
        ws.line,
        ws.over_odds::TEXT,
        ws.over_odds_decimal,
        ws.odds_selection_id::TEXT,
        ws.event_id::TEXT,
        
        ws.teammate_id::BIGINT,
        ws.teammate_name::TEXT,
        ws.teammate_position::TEXT,
        ws.injury_status::TEXT,
        ws.injury_notes::TEXT,
        ws.teammate_avg_minutes,
        ws.teammate_avg_pts,
        ws.teammate_avg_reb,
        ws.teammate_avg_ast,
        
        ws.games_out::INTEGER,
        ws.hits::INTEGER,
        ROUND(ws.hits::NUMERIC / NULLIF(ws.games_out, 0), 3),
        ws.avg_stat_out,
        CASE ws.market
            WHEN 'player_points' THEN ws.os_avg_pts
            WHEN 'player_rebounds' THEN ws.os_avg_reb
            WHEN 'player_assists' THEN ws.os_avg_ast
            WHEN 'player_threes_made' THEN ws.os_avg_fg3m
            WHEN 'player_steals' THEN ws.os_avg_stl
            WHEN 'player_blocks' THEN ws.os_avg_blk
            WHEN 'player_turnovers' THEN ws.os_avg_tov
            WHEN 'player_points_rebounds_assists' THEN ws.os_avg_pra
            WHEN 'player_points_rebounds' THEN ws.os_avg_pr
            WHEN 'player_points_assists' THEN ws.os_avg_pa
            WHEN 'player_rebounds_assists' THEN ws.os_avg_ra
            WHEN 'player_blocks_steals' THEN ws.os_avg_bs
        END,
        ROUND(ws.avg_stat_out - CASE ws.market
            WHEN 'player_points' THEN ws.os_avg_pts
            WHEN 'player_rebounds' THEN ws.os_avg_reb
            WHEN 'player_assists' THEN ws.os_avg_ast
            WHEN 'player_threes_made' THEN ws.os_avg_fg3m
            WHEN 'player_steals' THEN ws.os_avg_stl
            WHEN 'player_blocks' THEN ws.os_avg_blk
            WHEN 'player_turnovers' THEN ws.os_avg_tov
            WHEN 'player_points_rebounds_assists' THEN ws.os_avg_pra
            WHEN 'player_points_rebounds' THEN ws.os_avg_pr
            WHEN 'player_points_assists' THEN ws.os_avg_pa
            WHEN 'player_rebounds_assists' THEN ws.os_avg_ra
            WHEN 'player_blocks_steals' THEN ws.os_avg_bs
        END, 1),
        ROUND(
            (ws.avg_stat_out - CASE ws.market
                WHEN 'player_points' THEN ws.os_avg_pts
                WHEN 'player_rebounds' THEN ws.os_avg_reb
                WHEN 'player_assists' THEN ws.os_avg_ast
                WHEN 'player_threes_made' THEN ws.os_avg_fg3m
                WHEN 'player_steals' THEN ws.os_avg_stl
                WHEN 'player_blocks' THEN ws.os_avg_blk
                WHEN 'player_turnovers' THEN ws.os_avg_tov
                WHEN 'player_points_rebounds_assists' THEN ws.os_avg_pra
                WHEN 'player_points_rebounds' THEN ws.os_avg_pr
                WHEN 'player_points_assists' THEN ws.os_avg_pa
                WHEN 'player_rebounds_assists' THEN ws.os_avg_ra
                WHEN 'player_blocks_steals' THEN ws.os_avg_bs
            END) / NULLIF(CASE ws.market
                WHEN 'player_points' THEN ws.os_avg_pts
                WHEN 'player_rebounds' THEN ws.os_avg_reb
                WHEN 'player_assists' THEN ws.os_avg_ast
                WHEN 'player_threes_made' THEN ws.os_avg_fg3m
                WHEN 'player_steals' THEN ws.os_avg_stl
                WHEN 'player_blocks' THEN ws.os_avg_blk
                WHEN 'player_turnovers' THEN ws.os_avg_tov
                WHEN 'player_points_rebounds_assists' THEN ws.os_avg_pra
                WHEN 'player_points_rebounds' THEN ws.os_avg_pr
                WHEN 'player_points_assists' THEN ws.os_avg_pa
                WHEN 'player_rebounds_assists' THEN ws.os_avg_ra
                WHEN 'player_blocks_steals' THEN ws.os_avg_bs
            END, 0) * 100
        , 1),
        ws.avg_minutes_out,
        ws.os_avg_minutes,
        ROUND(ws.avg_minutes_out - ws.os_avg_minutes, 1),
        
        -- Additional stat boosts
        ws.avg_usage_out,
        ws.os_avg_usage,
        ROUND(ws.avg_usage_out - ws.os_avg_usage, 1),
        ws.avg_fga_out,
        ws.os_avg_fga,
        ROUND(ws.avg_fga_out - ws.os_avg_fga, 1),
        ws.avg_fg3a_out,
        ws.os_avg_fg3a,
        ROUND(ws.avg_fg3a_out - ws.os_avg_fg3a, 1),
        
        -- Rebound stats
        ws.avg_oreb_out,
        ws.os_avg_oreb,
        ROUND(ws.avg_oreb_out - ws.os_avg_oreb, 1),
        ws.avg_dreb_out,
        ws.os_avg_dreb,
        ROUND(ws.avg_dreb_out - ws.os_avg_dreb, 1),
        ws.avg_reb_out,
        ws.os_avg_reb,
        ROUND(ws.avg_reb_out - ws.os_avg_reb, 1),
        
        -- Playmaking stats
        ws.avg_passes_out,
        ws.os_avg_passes,
        ROUND(ws.avg_passes_out - ws.os_avg_passes, 1),
        ws.avg_potential_ast_out,
        ws.os_avg_potential_ast,
        ROUND(ws.avg_potential_ast_out - ws.os_avg_potential_ast, 1),
        
        ws.other_count::INTEGER,
        
        -- Grade derived from confidence score (matches hit rate cheatsheet)
        CASE 
            WHEN ws.confidence_score_val >= 85 THEN 'A+'
            WHEN ws.confidence_score_val >= 75 THEN 'A'
            WHEN ws.confidence_score_val >= 65 THEN 'B+'
            WHEN ws.confidence_score_val >= 55 THEN 'B'
            ELSE 'C'
        END::TEXT,
        
        ws.confidence_score_val
        
    FROM with_scores ws
    ORDER BY ws.confidence_score_val DESC, ws.hits::NUMERIC / NULLIF(ws.games_out, 0) DESC;
END;
$$;

GRANT EXECUTE ON FUNCTION get_teammate_out_cheatsheet TO anon, authenticated, service_role;

COMMENT ON FUNCTION get_teammate_out_cheatsheet IS 
'Initial load for teammate out cheatsheet. Shows players with odds where a high-impact 
teammate is injured. Default teammate is the one with highest avg minutes.
other_injured_teammates_count shows how many more injured teammates are available to select.';


-- ============================================================
-- FUNCTION 2: Get Available Teammates for Dropdown
-- ============================================================
-- Returns all teammates who have been out during this player's games.
-- Used to populate the dropdown when user clicks to add/change teammates.
-- Includes season averages so user can see impact.
--
-- Usage:
--   SELECT * FROM get_available_teammates(1234, 'player_points');
-- ============================================================

DROP FUNCTION IF EXISTS get_available_teammates(BIGINT, TEXT, TEXT);

CREATE OR REPLACE FUNCTION get_available_teammates(
    p_player_id BIGINT,
    p_market TEXT,
    p_season TEXT DEFAULT '2025-26'
)
RETURNS TABLE (
    teammate_id BIGINT,
    teammate_name TEXT,
    teammate_position TEXT,
    current_injury_status TEXT,
    current_injury_notes TEXT,
    games_out INTEGER,
    avg_minutes NUMERIC,
    avg_pts NUMERIC,
    avg_reb NUMERIC,
    avg_ast NUMERIC,
    is_currently_injured BOOLEAN
)
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_team_id BIGINT;
BEGIN
    -- Get player's team
    SELECT team_id INTO v_team_id
    FROM nba_players_hr
    WHERE nba_player_id = p_player_id;

    RETURN QUERY
    WITH 
    -- All teammates who have ever been out during this player's games
    teammates_out_history AS (
        SELECT 
            gpo.player_id AS teammate_id,
            COUNT(DISTINCT gpo.game_id) AS games_out
        FROM nba_player_box_scores bs
        JOIN game_players_out gpo 
            ON gpo.game_id = bs.game_id 
            AND gpo.team_id = bs.team_id
        WHERE bs.player_id = p_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 0
          AND gpo.player_id != p_player_id
        GROUP BY gpo.player_id
        HAVING COUNT(DISTINCT gpo.game_id) >= 1
    ),
    
    -- Teammate season averages
    teammate_avgs AS (
        SELECT 
            bs.player_id,
            ROUND(AVG(bs.minutes), 1) AS avg_minutes,
            ROUND(AVG(bs.pts), 1) AS avg_pts,
            ROUND(AVG(bs.reb), 1) AS avg_reb,
            ROUND(AVG(bs.ast), 1) AS avg_ast
        FROM nba_player_box_scores bs
        WHERE bs.season = p_season AND bs.season_type != 'Preseason' AND bs.minutes > 0
        GROUP BY bs.player_id
    )
    
    SELECT 
        toh.teammate_id::BIGINT,
        p.name::TEXT,
        COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT)::TEXT,
        p.injury_status::TEXT,
        p.injury_notes::TEXT,
        toh.games_out::INTEGER,
        COALESCE(ta.avg_minutes, 0),
        COALESCE(ta.avg_pts, 0),
        COALESCE(ta.avg_reb, 0),
        COALESCE(ta.avg_ast, 0),
        LOWER(p.injury_status::TEXT) IN ('out', 'questionable', 'doubtful')
    FROM teammates_out_history toh
    JOIN nba_players_hr p ON p.nba_player_id = toh.teammate_id
    LEFT JOIN teammate_avgs ta ON ta.player_id = toh.teammate_id
    WHERE p.team_id = v_team_id  -- Only current teammates
    ORDER BY 
        -- Currently injured first
        CASE WHEN LOWER(p.injury_status::TEXT) IN ('out', 'questionable', 'doubtful') THEN 0 ELSE 1 END,
        -- Then by minutes (impact)
        COALESCE(ta.avg_minutes, 0) DESC,
        toh.games_out DESC;
END;
$$;

GRANT EXECUTE ON FUNCTION get_available_teammates TO anon, authenticated, service_role;

COMMENT ON FUNCTION get_available_teammates IS 
'Returns all teammates who have been out during a player''s games this season.
Used to populate the teammate selection dropdown. Sorted by: currently injured first, 
then by avg minutes (impact). Includes games_out count and season averages.';


-- ============================================================
-- FUNCTION 3: Calculate Stats for Selected Teammates
-- ============================================================
-- Dynamic calculation when user selects specific teammates.
-- Finds games where ALL selected teammates were out.
--
-- Usage:
--   -- Single teammate
--   SELECT * FROM get_teammate_out_stats(1234, ARRAY[5678], 'player_points', 14.5);
--
--   -- Multiple teammates (games where BOTH were out)
--   SELECT * FROM get_teammate_out_stats(1234, ARRAY[5678, 5679], 'player_points', 14.5);
-- ============================================================

DROP FUNCTION IF EXISTS get_teammate_out_stats(BIGINT, BIGINT[], TEXT, NUMERIC, TEXT);

CREATE OR REPLACE FUNCTION get_teammate_out_stats(
    p_player_id BIGINT,
    p_teammate_ids BIGINT[],
    p_market TEXT,
    p_line NUMERIC,
    p_season TEXT DEFAULT '2025-26'
)
RETURNS TABLE (
    games INTEGER,
    hits INTEGER,
    hit_rate NUMERIC,
    avg_stat NUMERIC,
    avg_stat_overall NUMERIC,
    stat_boost NUMERIC,
    stat_boost_pct NUMERIC,
    avg_minutes NUMERIC,
    avg_minutes_overall NUMERIC,
    minutes_boost NUMERIC,
    -- Additional stats
    usage_when_out NUMERIC,
    usage_overall NUMERIC,
    usage_boost NUMERIC,
    fga_when_out NUMERIC,
    fga_overall NUMERIC,
    fga_boost NUMERIC,
    fg3a_when_out NUMERIC,
    fg3a_overall NUMERIC,
    fg3a_boost NUMERIC,
    -- Rebound stats
    oreb_when_out NUMERIC,
    oreb_overall NUMERIC,
    oreb_boost NUMERIC,
    dreb_when_out NUMERIC,
    dreb_overall NUMERIC,
    dreb_boost NUMERIC,
    reb_when_out NUMERIC,
    reb_overall NUMERIC,
    reb_boost NUMERIC,
    -- Playmaking stats
    passes_when_out NUMERIC,
    passes_overall NUMERIC,
    passes_boost NUMERIC,
    potential_ast_when_out NUMERIC,
    potential_ast_overall NUMERIC,
    potential_ast_boost NUMERIC,
    -- Game arrays
    game_dates DATE[],
    game_stats NUMERIC[]
)
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_team_id BIGINT;
    v_teammate_count INTEGER;
BEGIN
    -- Get player's team and count of teammates to check
    SELECT team_id INTO v_team_id
    FROM nba_players_hr
    WHERE nba_player_id = p_player_id;
    
    v_teammate_count := array_length(p_teammate_ids, 1);

    RETURN QUERY
    WITH 
    -- Find games where ALL selected teammates were out
    games_with_all_teammates_out AS (
        SELECT bs.game_id, bs.game_date
        FROM nba_player_box_scores bs
        WHERE bs.player_id = p_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 0
          AND (
              SELECT COUNT(DISTINCT gpo.player_id)
              FROM game_players_out gpo
              WHERE gpo.game_id = bs.game_id
                AND gpo.team_id = v_team_id
                AND gpo.player_id = ANY(p_teammate_ids)
          ) = v_teammate_count
    ),
    
    -- Get box score stats for those games (FOR THE SPECIFIC PLAYER ONLY)
    game_stats AS (
        SELECT 
            bs.game_id,
            bs.game_date,
            bs.minutes,
            bs.usage_pct,
            bs.fga,
            bs.fg3a,
            bs.oreb,
            bs.dreb,
            bs.reb,
            bs.passes,
            bs.potential_assists,
            (CASE p_market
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
            END)::NUMERIC AS stat_value
        FROM nba_player_box_scores bs
        JOIN games_with_all_teammates_out g ON g.game_id = bs.game_id
        WHERE bs.player_id = p_player_id
    ),
    
    -- Overall season stats for comparison
    overall AS (
        SELECT 
            ROUND(AVG(CASE p_market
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
            END), 1) AS avg_stat,
            ROUND(AVG(bs.minutes), 1) AS avg_minutes,
            ROUND(AVG(bs.usage_pct), 1) AS avg_usage,
            ROUND(AVG(bs.fga), 1) AS avg_fga,
            ROUND(AVG(bs.fg3a), 1) AS avg_fg3a,
            ROUND(AVG(bs.oreb), 1) AS avg_oreb,
            ROUND(AVG(bs.dreb), 1) AS avg_dreb,
            ROUND(AVG(bs.reb), 1) AS avg_reb,
            ROUND(AVG(bs.passes), 1) AS avg_passes,
            ROUND(AVG(bs.potential_assists), 1) AS avg_potential_ast
        FROM nba_player_box_scores bs
        WHERE bs.player_id = p_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 0
    )
    
    SELECT 
        COUNT(*)::INTEGER AS games,
        COUNT(*) FILTER (WHERE gs.stat_value > p_line)::INTEGER AS hits,
        ROUND(COUNT(*) FILTER (WHERE gs.stat_value > p_line)::NUMERIC / NULLIF(COUNT(*), 0), 3) AS hit_rate,
        ROUND(AVG(gs.stat_value), 1) AS avg_stat,
        o.avg_stat AS avg_stat_overall,
        ROUND(AVG(gs.stat_value) - o.avg_stat, 1) AS stat_boost,
        ROUND((AVG(gs.stat_value) - o.avg_stat) / NULLIF(o.avg_stat, 0) * 100, 1) AS stat_boost_pct,
        ROUND(AVG(gs.minutes), 1) AS avg_minutes,
        o.avg_minutes AS avg_minutes_overall,
        ROUND(AVG(gs.minutes) - o.avg_minutes, 1) AS minutes_boost,
        -- Additional stats
        ROUND(AVG(gs.usage_pct), 1) AS usage_when_out,
        o.avg_usage AS usage_overall,
        ROUND(AVG(gs.usage_pct) - o.avg_usage, 1) AS usage_boost,
        ROUND(AVG(gs.fga), 1) AS fga_when_out,
        o.avg_fga AS fga_overall,
        ROUND(AVG(gs.fga) - o.avg_fga, 1) AS fga_boost,
        ROUND(AVG(gs.fg3a), 1) AS fg3a_when_out,
        o.avg_fg3a AS fg3a_overall,
        ROUND(AVG(gs.fg3a) - o.avg_fg3a, 1) AS fg3a_boost,
        -- Rebound stats
        ROUND(AVG(gs.oreb), 1) AS oreb_when_out,
        o.avg_oreb AS oreb_overall,
        ROUND(AVG(gs.oreb) - o.avg_oreb, 1) AS oreb_boost,
        ROUND(AVG(gs.dreb), 1) AS dreb_when_out,
        o.avg_dreb AS dreb_overall,
        ROUND(AVG(gs.dreb) - o.avg_dreb, 1) AS dreb_boost,
        ROUND(AVG(gs.reb), 1) AS reb_when_out,
        o.avg_reb AS reb_overall,
        ROUND(AVG(gs.reb) - o.avg_reb, 1) AS reb_boost,
        -- Playmaking stats
        ROUND(AVG(gs.passes), 1) AS passes_when_out,
        o.avg_passes AS passes_overall,
        ROUND(AVG(gs.passes) - o.avg_passes, 1) AS passes_boost,
        ROUND(AVG(gs.potential_assists), 1) AS potential_ast_when_out,
        o.avg_potential_ast AS potential_ast_overall,
        ROUND(AVG(gs.potential_assists) - o.avg_potential_ast, 1) AS potential_ast_boost,
        -- Game arrays
        ARRAY_AGG(gs.game_date ORDER BY gs.game_date DESC) AS game_dates,
        ARRAY_AGG(gs.stat_value ORDER BY gs.game_date DESC) AS game_stats
    FROM game_stats gs
    CROSS JOIN overall o
    GROUP BY o.avg_stat, o.avg_minutes, o.avg_usage, o.avg_fga, o.avg_fg3a, o.avg_oreb, o.avg_dreb, o.avg_reb, o.avg_passes, o.avg_potential_ast;
END;
$$;

GRANT EXECUTE ON FUNCTION get_teammate_out_stats TO anon, authenticated, service_role;

COMMENT ON FUNCTION get_teammate_out_stats IS 
'Calculate performance stats when specific teammates are out.
Pass an array of teammate_ids - returns stats for games where ALL were out.
Useful for "when both X and Y are out" scenarios.
Returns game-by-game breakdown in game_dates and game_stats arrays.';


-- ============================================================
-- FUNCTION 4: Get Player's Available Markets/Lines
-- ============================================================
-- Returns all betting lines available for a player on a specific date.
-- Used to populate the market dropdown when user wants to change market
-- for a specific row.
--
-- Usage:
--   SELECT * FROM get_player_available_lines(1234, '2025-12-16');
-- ============================================================

DROP FUNCTION IF EXISTS get_player_available_lines(BIGINT, DATE);

CREATE OR REPLACE FUNCTION get_player_available_lines(
    p_player_id BIGINT,
    p_game_date DATE DEFAULT NULL
)
RETURNS TABLE (
    market TEXT,
    market_display TEXT,
    line NUMERIC,
    over_odds TEXT,
    over_odds_decimal NUMERIC,
    under_odds TEXT,
    under_odds_decimal NUMERIC
)
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
BEGIN
    -- Default to today/tomorrow if no date specified
    IF p_game_date IS NULL THEN
        p_game_date := CURRENT_DATE;
    END IF;

    RETURN QUERY
    SELECT 
        hr.market::TEXT,
        CASE hr.market
            WHEN 'player_points' THEN 'Points'
            WHEN 'player_rebounds' THEN 'Rebounds'
            WHEN 'player_assists' THEN 'Assists'
            WHEN 'player_threes_made' THEN 'Threes'
            WHEN 'player_steals' THEN 'Steals'
            WHEN 'player_blocks' THEN 'Blocks'
            WHEN 'player_turnovers' THEN 'Turnovers'
            WHEN 'player_points_rebounds_assists' THEN 'PTS+REB+AST'
            WHEN 'player_points_rebounds' THEN 'PTS+REB'
            WHEN 'player_points_assists' THEN 'PTS+AST'
            WHEN 'player_rebounds_assists' THEN 'REB+AST'
            WHEN 'player_blocks_steals' THEN 'BLK+STL'
            ELSE hr.market
        END::TEXT AS market_display,
        hr.line,
        hr.over_price::TEXT,
        hr.over_price_decimal,
        hr.under_price::TEXT,
        hr.under_price_decimal
    FROM nba_hit_rate_profiles hr
    WHERE hr.player_id = p_player_id
      AND hr.game_date >= p_game_date
      AND hr.game_date <= p_game_date + 1
      AND hr.line IS NOT NULL
    ORDER BY 
        CASE hr.market
            WHEN 'player_points' THEN 1
            WHEN 'player_rebounds' THEN 2
            WHEN 'player_assists' THEN 3
            WHEN 'player_threes_made' THEN 4
            WHEN 'player_points_rebounds_assists' THEN 5
            WHEN 'player_points_rebounds' THEN 6
            WHEN 'player_points_assists' THEN 7
            WHEN 'player_rebounds_assists' THEN 8
            WHEN 'player_steals' THEN 9
            WHEN 'player_blocks' THEN 10
            WHEN 'player_blocks_steals' THEN 11
            WHEN 'player_turnovers' THEN 12
            ELSE 99
        END;
END;
$$;

GRANT EXECUTE ON FUNCTION get_player_available_lines TO anon, authenticated, service_role;

COMMENT ON FUNCTION get_player_available_lines IS 
'Returns all betting lines for a player on a specific date.
Used to populate market dropdown when user changes market for a specific row.
Includes friendly display names for markets.';


-- ============================================================
-- Example usage flow:
-- ============================================================
--
-- 1. INITIAL PAGE LOAD:
--    SELECT * FROM get_teammate_out_cheatsheet(p_markets := ARRAY['player_points']);
--    → Returns table with Points market, default injured teammates
--
-- 2. USER CLICKS MARKET DROPDOWN ON A SPECIFIC ROW:
--    SELECT * FROM get_player_available_lines(1234, '2025-12-16');
--    → Returns all available markets with lines:
--    [
--      { "market": "player_points", "market_display": "Points", "line": 14.5, "over_odds": "-110" },
--      { "market": "player_rebounds", "market_display": "Rebounds", "line": 4.5, "over_odds": "-115" },
--      { "market": "player_assists", "market_display": "Assists", "line": 2.5, "over_odds": "-120" }
--    ]
--
-- 3. USER SELECTS "REBOUNDS" FOR THIS ROW:
--    SELECT * FROM get_teammate_out_stats(1234, ARRAY[5678], 'player_rebounds', 4.5);
--    → { "games": 8, "hit_rate": 0.625, "avg_stat": 5.1, "stat_boost": 0.8 }
--
-- 4. USER CLICKS "ADD TEAMMATE" DROPDOWN:
--    SELECT * FROM get_available_teammates(1234, 'player_rebounds');
--    → Returns teammates with their stats
--
-- 5. USER SELECTS MULTIPLE TEAMMATES:
--    SELECT * FROM get_teammate_out_stats(1234, ARRAY[5678, 5679], 'player_rebounds', 4.5);
--    → { "games": 3, "hit_rate": 1.0, "avg_stat": 6.2, "stat_boost": 1.9 }
--
-- ============================================================

