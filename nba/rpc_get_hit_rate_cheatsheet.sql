-- ============================================================
-- RPC: Get Hit Rate Cheatsheet
-- ============================================================
-- 
-- Returns high-confidence betting opportunities with:
-- - Hit rate filtering (default 80%+)
-- - Odds range filtering (default -300 to +200)
-- - DvP matchup rankings
-- - Edge calculations (avg - line)
-- - Confidence grades (A+, A, B, C)
-- - Trend indicators
--
-- Usage:
--   SELECT * FROM get_hit_rate_cheatsheet();
--   SELECT * FROM get_hit_rate_cheatsheet('last_10_pct', 0.80, -300, 200);
--   SELECT * FROM get_hit_rate_cheatsheet(p_markets := ARRAY['player_points', 'player_rebounds']);
--
-- Odds Range Examples:
--   -300 to +200 = Sweet spot (default)
--   -200 to +150 = Tighter range
--   -500 to +500 = Very wide range
-- ============================================================

DROP FUNCTION IF EXISTS get_hit_rate_cheatsheet(TEXT, NUMERIC, INTEGER, TEXT[], TEXT[]);
DROP FUNCTION IF EXISTS get_hit_rate_cheatsheet(TEXT, NUMERIC, INTEGER, INTEGER, TEXT[], TEXT[]);

CREATE OR REPLACE FUNCTION get_hit_rate_cheatsheet(
    p_time_window TEXT DEFAULT 'last_10_pct',           -- 'last_5_pct', 'last_10_pct', 'last_20_pct', 'season_pct'
    p_min_hit_rate NUMERIC DEFAULT 0.80,                -- Minimum hit rate (0.80 = 80%)
    p_odds_floor INTEGER DEFAULT -300,                  -- Min odds (exclude heavy favorites like -400, -500)
    p_odds_ceiling INTEGER DEFAULT 200,                 -- Max odds (exclude long shots like +300, +400)
    p_markets TEXT[] DEFAULT NULL,                      -- Filter by specific markets (NULL = all)
    p_dates TEXT[] DEFAULT NULL                         -- Filter by dates (NULL = today + tomorrow)
)
RETURNS TABLE (
    -- Player/Game Context
    player_id INTEGER,
    player_name TEXT,
    team_abbr TEXT,
    team_name TEXT,
    opponent_abbr TEXT,
    opponent_name TEXT,
    player_position TEXT,
    game_date DATE,
    game_id INTEGER,
    home_away TEXT,
    
    -- Game Details
    home_team_abbr TEXT,
    away_team_abbr TEXT,
    home_team_name TEXT,
    away_team_name TEXT,
    game_status TEXT,
    
    -- Betting Line Info
    market TEXT,
    line NUMERIC,
    over_odds TEXT,
    over_odds_decimal NUMERIC,
    
    -- Hit Rates
    hit_rate NUMERIC,
    last_5_pct NUMERIC,
    last_10_pct NUMERIC,
    last_20_pct NUMERIC,
    season_pct NUMERIC,
    hit_streak INTEGER,
    
    -- Edge Calculations
    avg_stat NUMERIC,
    edge NUMERIC,                   -- avg - line (cushion)
    edge_pct NUMERIC,               -- (avg - line) / line * 100
    
    -- Matchup Context
    dvp_rank INTEGER,               -- Defense vs Position rank (1=tough, 30=easy)
    dvp_avg NUMERIC,                -- What this defense allows to this position
    matchup_quality TEXT,           -- 'favorable', 'neutral', 'unfavorable'
    
    -- Confidence Metrics
    confidence_grade TEXT,          -- A+, A, B, C based on combined factors
    confidence_score NUMERIC,       -- 0-100 score
    trend TEXT,                     -- 'hot', 'improving', 'stable', 'declining', 'cold'
    
    -- For Alt Lines Feature
    odds_selection_id TEXT,
    event_id TEXT,
    
    -- Extras
    is_back_to_back BOOLEAN,
    injury_status TEXT,
    primary_color TEXT,
    secondary_color TEXT
)
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_target_dates TEXT[];
BEGIN
    -- Default to today and tomorrow if no dates specified
    IF p_dates IS NULL THEN
        v_target_dates := ARRAY[
            TO_CHAR(CURRENT_DATE, 'YYYY-MM-DD'),
            TO_CHAR(CURRENT_DATE + 1, 'YYYY-MM-DD')
        ];
    ELSE
        v_target_dates := p_dates;
    END IF;

    RETURN QUERY
    WITH hit_rate_data AS (
        SELECT 
            hr.player_id,
            p.name AS player_name,
            hr.team_abbr,
            t.name AS team_name,
            hr.opponent_team_abbr AS opponent_abbr,
            opp_t.name AS opponent_name,
            COALESCE(p.depth_chart_pos::TEXT, hr.position) AS player_position,
            hr.game_date,
            hr.game_id,
            hr.home_away,
            -- Game details from nba_games_hr
            g.home_team_tricode AS home_team_abbr,
            g.away_team_tricode AS away_team_abbr,
            g.home_team_name,
            g.away_team_name,
            g.game_status,
            hr.market,
            hr.line,
            hr.over_price AS over_odds,
            hr.over_price_decimal AS over_odds_decimal,
            hr.last_5_pct,
            hr.last_10_pct,
            hr.last_20_pct,
            hr.season_pct,
            hr.hit_streak,
            -- Get the appropriate avg based on time window
            CASE p_time_window
                WHEN 'last_5_pct' THEN hr.last_5_avg
                WHEN 'last_10_pct' THEN hr.last_10_avg
                WHEN 'last_20_pct' THEN hr.last_20_avg
                WHEN 'season_pct' THEN hr.season_avg
                ELSE hr.last_10_avg
            END AS avg_stat,
            -- Get the hit rate for the specified window
            CASE p_time_window
                WHEN 'last_5_pct' THEN hr.last_5_pct
                WHEN 'last_10_pct' THEN hr.last_10_pct
                WHEN 'last_20_pct' THEN hr.last_20_pct
                WHEN 'season_pct' THEN hr.season_pct
                ELSE hr.last_10_pct
            END AS hit_rate,
            hr.odds_selection_id,
            hr.event_id,
            hr.is_back_to_back,
            hr.injury_status,
            t.primary_color,
            t.secondary_color,
            hr.opponent_team_id
        FROM nba_hit_rate_profiles hr
        LEFT JOIN nba_players_hr p ON p.nba_player_id = hr.player_id
        LEFT JOIN nba_teams t ON t.team_id = hr.team_id
        LEFT JOIN nba_teams opp_t ON opp_t.team_id = hr.opponent_team_id
        LEFT JOIN nba_games_hr g ON g.game_id = hr.game_id
        WHERE hr.game_date::TEXT = ANY(v_target_dates)
          AND (p_markets IS NULL OR hr.market = ANY(p_markets))
          -- Filter by odds range (exclude trap lines and long shots)
          -- Floor: -300 means exclude -400, -500 (decimal < 1.33)
          -- Ceiling: +200 means exclude +300, +400 (decimal > 3.00)
          AND (
              hr.over_price_decimal IS NULL 
              OR (
                  -- Min odds filter (exclude heavy favorites)
                  hr.over_price_decimal >= (1.0 + 100.0 / ABS(p_odds_floor))
                  -- Max odds filter (exclude long shots)
                  AND hr.over_price_decimal <= (1.0 + p_odds_ceiling::NUMERIC / 100.0)
              )
          )
    ),
    with_dvp AS (
        SELECT 
            hrd.*,
            -- Get DvP rank for the appropriate market
            CASE hrd.market
                WHEN 'player_points' THEN def.pts_rank
                WHEN 'player_rebounds' THEN def.reb_rank
                WHEN 'player_assists' THEN def.ast_rank
                WHEN 'player_threes_made' THEN def.fg3m_rank
                WHEN 'player_steals' THEN def.stl_rank
                WHEN 'player_blocks' THEN def.blk_rank
                WHEN 'player_turnovers' THEN def.tov_rank
                WHEN 'player_points_rebounds_assists' THEN def.pra_rank
                WHEN 'player_points_rebounds' THEN def.pr_rank
                WHEN 'player_points_assists' THEN def.pa_rank
                WHEN 'player_rebounds_assists' THEN def.ra_rank
                WHEN 'player_blocks_steals' THEN def.bs_rank
                ELSE NULL
            END AS dvp_rank,
            -- Get DvP avg for the appropriate market
            CASE hrd.market
                WHEN 'player_points' THEN def.pts_avg
                WHEN 'player_rebounds' THEN def.reb_avg
                WHEN 'player_assists' THEN def.ast_avg
                WHEN 'player_threes_made' THEN def.fg3m_avg
                WHEN 'player_steals' THEN def.stl_avg
                WHEN 'player_blocks' THEN def.blk_avg
                WHEN 'player_turnovers' THEN def.tov_avg
                WHEN 'player_points_rebounds_assists' THEN def.pra_avg
                WHEN 'player_points_rebounds' THEN def.pr_avg
                WHEN 'player_points_assists' THEN def.pa_avg
                WHEN 'player_rebounds_assists' THEN def.ra_avg
                WHEN 'player_blocks_steals' THEN def.bs_avg
                ELSE NULL
            END AS dvp_avg
        FROM hit_rate_data hrd
        LEFT JOIN nba_team_defense_by_position def 
            ON def.team_id = hrd.opponent_team_id
            AND def.position = hrd.player_position
            AND def.season = '2025-26'
    ),
    with_metrics AS (
        SELECT 
            wd.*,
            -- Edge calculation
            ROUND(wd.avg_stat - wd.line, 1) AS edge,
            ROUND((wd.avg_stat - wd.line) / NULLIF(wd.line, 0) * 100, 1) AS edge_pct,
            -- Matchup quality
            CASE 
                WHEN wd.dvp_rank <= 10 THEN 'unfavorable'
                WHEN wd.dvp_rank <= 20 THEN 'neutral'
                ELSE 'favorable'
            END AS matchup_quality,
            -- Trend calculation
            CASE
                WHEN wd.hit_streak >= 5 THEN 'hot'
                WHEN wd.last_5_pct > wd.last_10_pct AND wd.last_10_pct > wd.last_20_pct THEN 'improving'
                WHEN wd.last_5_pct < wd.last_10_pct AND wd.last_10_pct < wd.last_20_pct THEN 'declining'
                WHEN wd.last_5_pct < 0.5 THEN 'cold'
                ELSE 'stable'
            END AS trend,
            -- Confidence score (0-100)
            (
                -- Hit rate component (40 points max)
                -- Handle both decimal (0.80) and percentage (80) formats
                (CASE WHEN wd.hit_rate > 1 THEN wd.hit_rate / 100.0 ELSE wd.hit_rate END * 40) +
                -- Edge component (20 points max)
                LEAST(GREATEST((wd.avg_stat - wd.line) * 4, 0), 20) +
                -- DvP component (20 points max) - higher rank = more points
                COALESCE((wd.dvp_rank - 1) / 29.0 * 20, 10) +
                -- Streak component (10 points max)
                LEAST(COALESCE(wd.hit_streak, 0) * 2, 10) +
                -- Odds value component (10 points max) - better odds = more points
                CASE 
                    WHEN wd.over_odds_decimal >= 2.0 THEN 10
                    WHEN wd.over_odds_decimal >= 1.9 THEN 8
                    WHEN wd.over_odds_decimal >= 1.8 THEN 6
                    WHEN wd.over_odds_decimal >= 1.7 THEN 4
                    ELSE 2
                END
            ) AS confidence_score
        FROM with_dvp wd
        -- Handle both decimal (0.80) and percentage (80) formats for filtering
        WHERE (CASE WHEN wd.hit_rate > 1 THEN wd.hit_rate / 100.0 ELSE wd.hit_rate END) >= p_min_hit_rate
    )
    SELECT 
        wm.player_id,
        wm.player_name,
        wm.team_abbr,
        wm.team_name,
        wm.opponent_abbr,
        wm.opponent_name,
        wm.player_position,
        wm.game_date,
        wm.game_id,
        wm.home_away,
        -- Game details
        wm.home_team_abbr,
        wm.away_team_abbr,
        wm.home_team_name,
        wm.away_team_name,
        wm.game_status,
        wm.market,
        wm.line,
        wm.over_odds,
        wm.over_odds_decimal,
        -- Normalize hit rates to decimal (0.80) format
        CASE WHEN wm.hit_rate > 1 THEN wm.hit_rate / 100.0 ELSE wm.hit_rate END AS hit_rate,
        CASE WHEN wm.last_5_pct > 1 THEN wm.last_5_pct / 100.0 ELSE wm.last_5_pct END AS last_5_pct,
        CASE WHEN wm.last_10_pct > 1 THEN wm.last_10_pct / 100.0 ELSE wm.last_10_pct END AS last_10_pct,
        CASE WHEN wm.last_20_pct > 1 THEN wm.last_20_pct / 100.0 ELSE wm.last_20_pct END AS last_20_pct,
        CASE WHEN wm.season_pct > 1 THEN wm.season_pct / 100.0 ELSE wm.season_pct END AS season_pct,
        wm.hit_streak,
        wm.avg_stat,
        wm.edge,
        wm.edge_pct,
        wm.dvp_rank,
        wm.dvp_avg,
        wm.matchup_quality,
        -- Confidence grade
        CASE 
            WHEN wm.confidence_score >= 85 THEN 'A+'
            WHEN wm.confidence_score >= 75 THEN 'A'
            WHEN wm.confidence_score >= 65 THEN 'B+'
            WHEN wm.confidence_score >= 55 THEN 'B'
            ELSE 'C'
        END AS confidence_grade,
        ROUND(wm.confidence_score, 1) AS confidence_score,
        wm.trend,
        wm.odds_selection_id,
        wm.event_id,
        wm.is_back_to_back,
        wm.injury_status,
        wm.primary_color,
        wm.secondary_color
    FROM with_metrics wm
    ORDER BY wm.confidence_score DESC, wm.hit_rate DESC;
END;
$$;

-- Grant permissions
GRANT EXECUTE ON FUNCTION get_hit_rate_cheatsheet(TEXT, NUMERIC, INTEGER, INTEGER, TEXT[], TEXT[]) TO anon, authenticated, service_role;

-- ============================================================
-- Example Usage
-- ============================================================
-- 
-- Default: 80%+ L10 hit rate, odds between -300 and +200:
--   SELECT * FROM get_hit_rate_cheatsheet();
--
-- 90%+ L5 hit rate:
--   SELECT * FROM get_hit_rate_cheatsheet('last_5_pct', 0.90);
--
-- Custom odds range (-200 to +150):
--   SELECT * FROM get_hit_rate_cheatsheet('last_10_pct', 0.80, -200, 150);
--
-- Only points and rebounds:
--   SELECT * FROM get_hit_rate_cheatsheet(
--       p_markets := ARRAY['player_points', 'player_rebounds']
--   );
--
-- Wide odds range for alt lines (-500 to +500):
--   SELECT * FROM get_hit_rate_cheatsheet(
--       p_odds_floor := -500,
--       p_odds_ceiling := 500
--   );
--
-- Tight "value" range (-150 to +120):
--   SELECT * FROM get_hit_rate_cheatsheet(
--       p_odds_floor := -150,
--       p_odds_ceiling := 120
--   );
--
-- ============================================================
-- Odds Range Explained:
-- ============================================================
--   p_odds_floor = -300  → Excludes: -400, -500, -1000 (trap lines)
--   p_odds_ceiling = 200 → Excludes: +250, +300, +500 (long shots)
--
--   Sweet spot ranges:
--   • Conservative: -200 to +150 (main lines only)
--   • Standard:     -300 to +200 (default)
--   • Wide:         -400 to +300 (includes some alts)
--   • All:          -1000 to +1000 (everything)
--
-- ============================================================
-- Response includes:
-- ============================================================
-- {
--   "player_name": "LeBron James",
--   "market": "player_points", 
--   "line": 25.5,
--   "over_odds": "-115",
--   "hit_rate": 0.90,        -- 90% L10
--   "edge": 3.2,             -- Avg 28.7, cushion of +3.2
--   "dvp_rank": 28,          -- Facing 28th ranked defense (easy)
--   "matchup_quality": "favorable",
--   "confidence_grade": "A+",
--   "confidence_score": 87.5,
--   "trend": "hot"           -- 5+ game streak
-- }
-- ============================================================

