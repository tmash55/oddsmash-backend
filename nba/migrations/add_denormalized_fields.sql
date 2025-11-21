-- Migration: Add denormalized fields to nba_hit_rate_profiles
-- Date: 2026-01-19
-- Purpose: Reduce JOIN overhead in RPC function by storing frequently-accessed data directly

-- ===================================================
-- 1. Add new columns for denormalization
-- ===================================================

ALTER TABLE nba_hit_rate_profiles
ADD COLUMN IF NOT EXISTS player_name TEXT,
ADD COLUMN IF NOT EXISTS player_depth_chart_pos TEXT,
ADD COLUMN IF NOT EXISTS primary_color TEXT,
ADD COLUMN IF NOT EXISTS secondary_color TEXT,
ADD COLUMN IF NOT EXISTS home_team_name TEXT,
ADD COLUMN IF NOT EXISTS away_team_name TEXT,
ADD COLUMN IF NOT EXISTS game_status TEXT,
ADD COLUMN IF NOT EXISTS dvp_rank INTEGER,
ADD COLUMN IF NOT EXISTS dvp_label TEXT,
ADD COLUMN IF NOT EXISTS has_live_odds BOOLEAN DEFAULT true;

-- ===================================================
-- 2. Add optimized indexes
-- ===================================================

-- Primary query index (most common query pattern)
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_hitrate_fast_query 
ON nba_hit_rate_profiles(game_date, has_live_odds, last_10_pct DESC NULLS LAST)
WHERE has_live_odds = true;

-- Odds selection ID lookup (for alternate lines feature)
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_hitrate_odds 
ON nba_hit_rate_profiles(game_date, odds_selection_id)
WHERE odds_selection_id IS NOT NULL;

-- Game date + market (for filtering by market)
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_hitrate_date_market
ON nba_hit_rate_profiles(game_date, market);

-- Player ID lookup (for player-specific queries)
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_hitrate_player_date
ON nba_hit_rate_profiles(player_id, game_date);

-- ===================================================
-- 3. Add column comments for documentation
-- ===================================================

COMMENT ON COLUMN nba_hit_rate_profiles.player_name IS 'Denormalized: Player full name from nba_players_hr';
COMMENT ON COLUMN nba_hit_rate_profiles.player_depth_chart_pos IS 'Denormalized: Depth chart position (PG, SG, SF, PF, C)';
COMMENT ON COLUMN nba_hit_rate_profiles.primary_color IS 'Denormalized: Team primary color hex from nba_teams';
COMMENT ON COLUMN nba_hit_rate_profiles.secondary_color IS 'Denormalized: Team secondary color hex from nba_teams';
COMMENT ON COLUMN nba_hit_rate_profiles.home_team_name IS 'Denormalized: Home team name from nba_games_hr';
COMMENT ON COLUMN nba_hit_rate_profiles.away_team_name IS 'Denormalized: Away team name from nba_games_hr';
COMMENT ON COLUMN nba_hit_rate_profiles.game_status IS 'Denormalized: Game status (Scheduled, In Progress, Final)';
COMMENT ON COLUMN nba_hit_rate_profiles.dvp_rank IS 'Defense vs Position rank (1=tough, 30=easy). From nba_team_defense_by_position table.';
COMMENT ON COLUMN nba_hit_rate_profiles.dvp_label IS 'DVP quality label: tough (1-10), neutral (11-20), favorable (21-30)';
COMMENT ON COLUMN nba_hit_rate_profiles.has_live_odds IS 'True if current odds from Redis, false if using fallback';

-- ===================================================
-- 4. Updated RPC Function (No JOINs needed!)
-- ===================================================

CREATE OR REPLACE FUNCTION get_nba_hit_rate_profiles_v2(
    p_dates TEXT[] DEFAULT NULL,
    p_market TEXT DEFAULT NULL,
    p_min_hit_rate NUMERIC DEFAULT NULL,
    p_search TEXT DEFAULT NULL,
    p_player_id INTEGER DEFAULT NULL,
    p_limit INTEGER DEFAULT 500,
    p_offset INTEGER DEFAULT 0
)
RETURNS TABLE (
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
    hit_streak INTEGER,
    last_5_avg NUMERIC,
    last_10_avg NUMERIC,
    last_20_avg NUMERIC,
    season_avg NUMERIC,
    spread NUMERIC,
    total NUMERIC,
    injury_status TEXT,
    injury_notes TEXT,
    team_name TEXT,
    team_abbr TEXT,
    opponent_team_name TEXT,
    opponent_team_abbr TEXT,
    player_position TEXT,
    jersey_number INTEGER,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    home_away TEXT,
    national_broadcast TEXT,
    is_primetime BOOLEAN,
    odds_selection_id TEXT,
    event_id TEXT,
    is_back_to_back BOOLEAN,
    total_profiles BIGINT,
    h2h_pct NUMERIC,
    h2h_avg NUMERIC,
    h2h_games INTEGER,
    -- NEW: Denormalized fields (no JOINs needed!)
    player_name TEXT,
    player_depth_chart_pos TEXT,
    home_team_name TEXT,
    away_team_name TEXT,
    game_status TEXT,
    primary_color TEXT,
    secondary_color TEXT,
    has_live_odds BOOLEAN,
    dvp_rank INTEGER,
    dvp_label TEXT
)
LANGUAGE plpgsql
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
      AND (p_min_hit_rate IS NULL OR hr.last_10_pct >= p_min_hit_rate)
      AND (p_player_id IS NULL OR hr.player_id = p_player_id)
      AND (p_search IS NULL OR hr.player_name ILIKE '%' || p_search || '%');

    -- Return data - NO JOINs needed!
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
        hr.hit_streak,
        hr.last_5_avg,
        hr.last_10_avg,
        hr.last_20_avg,
        hr.season_avg,
        hr.spread,
        hr.total,
        hr.injury_status,
        hr.injury_notes,
        hr.team_name,
        hr.team_abbr,
        hr.opponent_team_name,
        hr.opponent_team_abbr,
        hr.position AS player_position,
        hr.jersey_number,
        hr.created_at,
        hr.updated_at,
        hr.home_away,
        hr.national_broadcast,
        hr.is_primetime,
        hr.odds_selection_id,
        hr.event_id,
        hr.is_back_to_back,
        v_total_count AS total_profiles,
        hr.h2h_pct,
        hr.h2h_avg,
        hr.h2h_games,
        -- Denormalized fields - direct from table!
        hr.player_name,
        hr.player_depth_chart_pos,
        hr.home_team_name,
        hr.away_team_name,
        hr.game_status,
        hr.primary_color,
        hr.secondary_color,
        hr.has_live_odds,
        hr.dvp_rank,
        hr.dvp_label
    FROM nba_hit_rate_profiles hr
    WHERE hr.game_date::TEXT = ANY(v_target_dates)
      AND (p_market IS NULL OR hr.market = p_market)
      AND (p_min_hit_rate IS NULL OR hr.last_10_pct >= p_min_hit_rate)
      AND (p_player_id IS NULL OR hr.player_id = p_player_id)
      AND (p_search IS NULL OR hr.player_name ILIKE '%' || p_search || '%')
    ORDER BY hr.game_date ASC, hr.last_10_pct DESC NULLS LAST
    LIMIT p_limit
    OFFSET p_offset;
END;
$$;

-- Grant permissions
GRANT EXECUTE ON FUNCTION get_nba_hit_rate_profiles_v2 TO anon, authenticated;

-- ===================================================
-- 5. Performance comparison
-- ===================================================
-- 
-- OLD RPC (with JOINs):
-- - nba_hit_rate_profiles (main table)
-- - LEFT JOIN nba_players_hr (for player_name, depth_chart_pos)
-- - LEFT JOIN nba_games_hr (for home_team_name, away_team_name, game_status)
-- - LEFT JOIN nba_teams (for primary_color, secondary_color)
-- 
-- NEW RPC (no JOINs):
-- - nba_hit_rate_profiles only
-- - All data already denormalized!
-- 
-- Expected improvement: 50-70% faster queries
-- Trade-off: Slightly larger table size (~10-20% more storage)
-- 
-- ===================================================
