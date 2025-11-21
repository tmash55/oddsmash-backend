-- ============================================================
-- RPC: Get Hit Rate Profiles for Today and Tomorrow
-- ============================================================
-- Simplified version - matchup data fetched separately via get_matchup_ranks_batch
-- ============================================================

CREATE OR REPLACE FUNCTION get_hit_rate_profiles(
    p_dates TEXT[] DEFAULT NULL,
    p_market TEXT DEFAULT NULL,
    p_min_hit_rate NUMERIC DEFAULT NULL,
    p_search TEXT DEFAULT NULL,
    p_limit INTEGER DEFAULT 10000,
    p_offset INTEGER DEFAULT 0
)
RETURNS TABLE (
    -- Hit rate profile fields
    id UUID,
    player_id INTEGER,
    team_id INTEGER,
    market TEXT,
    line NUMERIC,
    opponent_team_id INTEGER,
    game_id INTEGER,
    game_date DATE,
    last_5_pct NUMERIC,
    last_10_pct NUMERIC,
    last_20_pct NUMERIC,
    season_pct NUMERIC,
    h2h_pct NUMERIC,
    hit_streak INTEGER,
    last_5_avg NUMERIC,
    last_10_avg NUMERIC,
    last_20_avg NUMERIC,
    season_avg NUMERIC,
    spread NUMERIC,
    total NUMERIC,
    spread_clv NUMERIC,
    total_clv NUMERIC,
    injury_status TEXT,
    injury_notes TEXT,
    team_name TEXT,
    team_abbr TEXT,
    opponent_team_name TEXT,
    opponent_team_abbr TEXT,
    player_position TEXT,
    jersey_number INTEGER,
    game_logs JSONB,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    home_away TEXT,
    national_broadcast TEXT,
    is_primetime BOOLEAN,
    odds_selection_id TEXT,
    event_id TEXT,
    is_back_to_back BOOLEAN,
    total_profiles BIGINT,
    -- Player fields
    player_name TEXT,
    player_full_position TEXT,
    player_depth_chart_pos TEXT,
    player_jersey_number INTEGER,
    -- Game fields
    home_team_name TEXT,
    away_team_name TEXT,
    game_status TEXT,
    -- Team colors
    primary_color TEXT,
    secondary_color TEXT,
    accent_color TEXT
)
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_target_dates TEXT[];
    v_total_count BIGINT;
BEGIN
    -- If no dates provided, use today and tomorrow in ET
    IF p_dates IS NULL OR array_length(p_dates, 1) IS NULL THEN
        v_target_dates := ARRAY[
            (NOW() AT TIME ZONE 'America/New_York')::DATE::TEXT,
            ((NOW() AT TIME ZONE 'America/New_York')::DATE + INTERVAL '1 day')::DATE::TEXT
        ];
    ELSE
        v_target_dates := p_dates;
    END IF;

    -- Get total count first
    SELECT COUNT(*)
    INTO v_total_count
    FROM nba_hit_rate_profiles hr
    WHERE hr.game_date::TEXT = ANY(v_target_dates)
      AND (p_market IS NULL OR hr.market = p_market)
      AND (p_min_hit_rate IS NULL OR hr.last_10_pct >= p_min_hit_rate);

    -- Return the data with simple joins (no matchup calculation)
    RETURN QUERY
    SELECT 
        hr.id,
        hr.player_id,
        hr.team_id,
        hr.market,
        hr.line,
        hr.opponent_team_id,
        hr.game_id,
        hr.game_date,
        hr.last_5_pct,
        hr.last_10_pct,
        hr.last_20_pct,
        hr.season_pct,
        h2h_stats.h2h_pct,
        hr.hit_streak,
        hr.last_5_avg,
        hr.last_10_avg,
        hr.last_20_avg,
        hr.season_avg,
        hr.spread,
        hr.total,
        hr.spread_clv,
        hr.total_clv,
        hr.injury_status,
        hr.injury_notes,
        hr.team_name,
        hr.team_abbr,
        hr.opponent_team_name,
        hr.opponent_team_abbr,
        hr.position AS player_position,
        hr.jersey_number,
        hr.game_logs,
        hr.created_at,
        hr.updated_at,
        hr.home_away,
        hr.national_broadcast,
        hr.is_primetime,
        hr.odds_selection_id,
        hr.event_id,
        hr.is_back_to_back,
        v_total_count AS total_profiles,
        -- Player fields
        p.name AS player_name,
        COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT) AS player_full_position,
        p.depth_chart_pos::TEXT AS player_depth_chart_pos,
        p.jersey_number AS player_jersey_number,
        -- Game fields
        g.home_team_name,
        g.away_team_name,
        g.game_status,
        -- Team colors
        t.primary_color,
        t.secondary_color,
        t.accent_color
    FROM nba_hit_rate_profiles hr
    LEFT JOIN nba_players_hr p ON p.nba_player_id = hr.player_id
    LEFT JOIN nba_games_hr g ON g.game_id = hr.game_id
    LEFT JOIN nba_teams t ON t.team_id = hr.team_id
    LEFT JOIN LATERAL (
        SELECT
            CASE
                WHEN hr.line IS NULL OR COUNT(*) = 0 THEN NULL
                ELSE ROUND(
                    (COUNT(*) FILTER (WHERE market_stat >= hr.line))::NUMERIC
                    * 100.0 / COUNT(*),
                    1
                )
            END AS h2h_pct
        FROM (
            SELECT
                CASE hr.market
                    WHEN 'player_points' THEN bs.pts
                    WHEN 'player_rebounds' THEN bs.reb
                    WHEN 'player_assists' THEN bs.ast
                    WHEN 'player_threes_made' THEN bs.fg3m
                    WHEN 'player_blocks' THEN bs.blk
                    WHEN 'player_steals' THEN bs.stl
                    WHEN 'player_turnovers' THEN bs.tov
                    WHEN 'player_points_rebounds_assists' THEN (bs.pts + bs.reb + bs.ast)
                    WHEN 'player_points_rebounds' THEN (bs.pts + bs.reb)
                    WHEN 'player_points_assists' THEN (bs.pts + bs.ast)
                    WHEN 'player_rebounds_assists' THEN (bs.reb + bs.ast)
                    WHEN 'player_blocks_steals' THEN (bs.blk + bs.stl)
                    ELSE bs.pts
                END AS market_stat
            FROM nba_player_box_scores bs
            WHERE hr.line IS NOT NULL
              AND bs.player_id = hr.player_id
              AND bs.opponent_team_id = hr.opponent_team_id
              AND bs.season = COALESCE(
                    g.season,
                    CASE
                        WHEN hr.game_date IS NULL THEN NULL
                        WHEN EXTRACT(MONTH FROM hr.game_date) >= 10 THEN
                            TO_CHAR(hr.game_date, 'YYYY') || '-' || TO_CHAR(hr.game_date + INTERVAL '1 year', 'YY')
                        ELSE
                            TO_CHAR(hr.game_date - INTERVAL '1 year', 'YYYY') || '-' || TO_CHAR(hr.game_date, 'YY')
                    END
                )
              AND bs.season_type != 'Preseason'
              AND bs.minutes IS NOT NULL
              AND bs.minutes > 0
        ) season_h2h
    ) h2h_stats ON TRUE
    WHERE hr.game_date::TEXT = ANY(v_target_dates)
      AND (p_market IS NULL OR hr.market = p_market)
      AND (p_min_hit_rate IS NULL OR hr.last_10_pct >= p_min_hit_rate)
      AND (p_search IS NULL OR p.name ILIKE '%' || p_search || '%')
    ORDER BY hr.game_date ASC, hr.last_10_pct DESC NULLS LAST
    LIMIT p_limit
    OFFSET p_offset;
END;
$$;

-- Grant execute
GRANT EXECUTE ON FUNCTION get_hit_rate_profiles TO anon, authenticated;

COMMENT ON FUNCTION get_hit_rate_profiles IS 
'Fetches hit rate profiles with player/game/team data. Matchup data should be fetched separately via get_matchup_ranks_batch for better performance.';
