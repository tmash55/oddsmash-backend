-- ============================================================
-- RPC: Get Alternate Line Opportunities
-- ============================================================
-- 
-- For a given player/market, calculates hit rates at different lines
-- based on their game logs. Shows "safer" betting options.
--
-- Usage:
--   SELECT * FROM get_alt_line_opportunities(203507, 'player_points', 25.5);
--
-- Returns lines from (current_line - 5) to (current_line + 2) with hit rates
-- ============================================================

DROP FUNCTION IF EXISTS get_alt_line_opportunities(INTEGER, TEXT, NUMERIC);

CREATE OR REPLACE FUNCTION get_alt_line_opportunities(
    p_player_id INTEGER,
    p_market TEXT,
    p_current_line NUMERIC
)
RETURNS TABLE (
    player_id INTEGER,
    player_name TEXT,
    market TEXT,
    line NUMERIC,
    hit_rate_l5 NUMERIC,
    hit_rate_l10 NUMERIC,
    hit_rate_l20 NUMERIC,
    hit_rate_season NUMERIC,
    games_over_l10 INTEGER,
    games_total_l10 INTEGER,
    avg_stat_l10 NUMERIC,
    edge NUMERIC,
    is_current_line BOOLEAN,
    line_type TEXT  -- 'safer', 'current', 'riskier'
)
LANGUAGE plpgsql
AS $$
DECLARE
    v_stat_column TEXT;
    v_game_logs JSONB;
    v_game_count INTEGER;
BEGIN
    -- Map market to stat column
    v_stat_column := CASE p_market
        WHEN 'player_points' THEN 'pts'
        WHEN 'player_rebounds' THEN 'reb'
        WHEN 'player_assists' THEN 'ast'
        WHEN 'player_threes_made' THEN 'fg3m'
        WHEN 'player_steals' THEN 'stl'
        WHEN 'player_blocks' THEN 'blk'
        WHEN 'player_turnovers' THEN 'tov'
        WHEN 'player_points_rebounds_assists' THEN 'pra'
        WHEN 'player_points_rebounds' THEN 'pr'
        WHEN 'player_points_assists' THEN 'pa'
        WHEN 'player_rebounds_assists' THEN 'ra'
        WHEN 'player_blocks_steals' THEN 'bs'
        ELSE 'pts'
    END;

    -- Get the game logs from hit rate profiles
    SELECT hr.game_logs INTO v_game_logs
    FROM nba_hit_rate_profiles hr
    WHERE hr.player_id = p_player_id
      AND hr.market = p_market
    ORDER BY hr.updated_at DESC
    LIMIT 1;

    IF v_game_logs IS NULL THEN
        RETURN;
    END IF;

    RETURN QUERY
    WITH lines AS (
        -- Generate lines from (current - 5) to (current + 2) in 0.5 increments
        SELECT generate_series(
            (p_current_line - 5)::NUMERIC,
            (p_current_line + 2)::NUMERIC,
            0.5
        ) AS test_line
    ),
    game_data AS (
        -- Extract game stats from JSON
        SELECT 
            (game->>'market_stat')::NUMERIC AS stat_value,
            ROW_NUMBER() OVER (ORDER BY (game->>'date') DESC) AS game_num
        FROM jsonb_array_elements(v_game_logs) AS game
        WHERE (game->>'market_stat') IS NOT NULL
    ),
    hit_calculations AS (
        SELECT 
            l.test_line,
            -- L5 hit rate
            ROUND(
                SUM(CASE WHEN gd.stat_value > l.test_line AND gd.game_num <= 5 THEN 1 ELSE 0 END)::NUMERIC / 
                NULLIF(COUNT(CASE WHEN gd.game_num <= 5 THEN 1 END), 0),
                2
            ) AS hit_rate_l5,
            -- L10 hit rate
            ROUND(
                SUM(CASE WHEN gd.stat_value > l.test_line AND gd.game_num <= 10 THEN 1 ELSE 0 END)::NUMERIC / 
                NULLIF(COUNT(CASE WHEN gd.game_num <= 10 THEN 1 END), 0),
                2
            ) AS hit_rate_l10,
            -- L20 hit rate
            ROUND(
                SUM(CASE WHEN gd.stat_value > l.test_line AND gd.game_num <= 20 THEN 1 ELSE 0 END)::NUMERIC / 
                NULLIF(COUNT(CASE WHEN gd.game_num <= 20 THEN 1 END), 0),
                2
            ) AS hit_rate_l20,
            -- Season hit rate
            ROUND(
                SUM(CASE WHEN gd.stat_value > l.test_line THEN 1 ELSE 0 END)::NUMERIC / 
                NULLIF(COUNT(*), 0),
                2
            ) AS hit_rate_season,
            -- Games over L10
            SUM(CASE WHEN gd.stat_value > l.test_line AND gd.game_num <= 10 THEN 1 ELSE 0 END)::INTEGER AS games_over_l10,
            COUNT(CASE WHEN gd.game_num <= 10 THEN 1 END)::INTEGER AS games_total_l10,
            -- Average stat L10
            ROUND(AVG(CASE WHEN gd.game_num <= 10 THEN gd.stat_value END), 1) AS avg_stat_l10
        FROM lines l
        CROSS JOIN game_data gd
        GROUP BY l.test_line
    )
    SELECT 
        p_player_id AS player_id,
        p.name AS player_name,
        p_market AS market,
        hc.test_line AS line,
        hc.hit_rate_l5,
        hc.hit_rate_l10,
        hc.hit_rate_l20,
        hc.hit_rate_season,
        hc.games_over_l10,
        hc.games_total_l10,
        hc.avg_stat_l10,
        ROUND(hc.avg_stat_l10 - hc.test_line, 1) AS edge,
        (hc.test_line = p_current_line) AS is_current_line,
        CASE 
            WHEN hc.test_line < p_current_line THEN 'safer'
            WHEN hc.test_line = p_current_line THEN 'current'
            ELSE 'riskier'
        END AS line_type
    FROM hit_calculations hc
    LEFT JOIN nba_players_hr p ON p.nba_player_id = p_player_id
    WHERE hc.hit_rate_l10 IS NOT NULL
    ORDER BY hc.test_line ASC;
END;
$$;

-- Grant permissions
GRANT EXECUTE ON FUNCTION get_alt_line_opportunities(INTEGER, TEXT, NUMERIC) TO anon, authenticated, service_role;

-- ============================================================
-- Example Usage
-- ============================================================
-- 
-- For LeBron at 25.5 points:
--   SELECT * FROM get_alt_line_opportunities(2544, 'player_points', 25.5);
--
-- Returns:
-- | line  | hit_rate_l10 | edge | line_type |
-- |-------|--------------|------|-----------|
-- | 20.5  | 1.00         | +8.2 | safer     |
-- | 21.0  | 1.00         | +7.7 | safer     |
-- | 22.5  | 0.90         | +6.2 | safer     |
-- | 24.5  | 0.80         | +4.2 | safer     |
-- | 25.5  | 0.70         | +3.2 | current   | <-- Current line
-- | 26.5  | 0.60         | +2.2 | riskier   |
-- | 27.5  | 0.50         | +1.2 | riskier   |
--
-- Frontend can highlight "safer" lines with better hit rates!
-- ============================================================



