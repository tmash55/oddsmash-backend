-- Migration: Add odds source tracking columns to nba_hit_rate_profiles
-- Date: 2026-01-19
-- Purpose: Allow frontend to distinguish between fresh odds and fallback lines

-- Add source_book column to track which sportsbook provided the line
ALTER TABLE nba_hit_rate_profiles
ADD COLUMN IF NOT EXISTS source_book TEXT;

-- Add has_live_odds column to indicate if we have current odds from Redis
ALTER TABLE nba_hit_rate_profiles
ADD COLUMN IF NOT EXISTS has_live_odds BOOLEAN DEFAULT true;

-- Add index for filtering by has_live_odds
CREATE INDEX IF NOT EXISTS idx_nba_hit_rate_has_live_odds 
ON nba_hit_rate_profiles(has_live_odds);

-- Add index for filtering by source_book
CREATE INDEX IF NOT EXISTS idx_nba_hit_rate_source_book 
ON nba_hit_rate_profiles(source_book);

-- Add comments for documentation
COMMENT ON COLUMN nba_hit_rate_profiles.source_book IS 
'Sportsbook or source used for line selection. Values: fanduel, draftkings, hard-rock, fanatics, bet365, last_known, primary_fallback';

COMMENT ON COLUMN nba_hit_rate_profiles.has_live_odds IS 
'True if line came from current Redis odds data, False if using last_known fallback line';

-- Example queries:

-- Get profiles with stale odds (using fallback lines)
-- SELECT * FROM nba_hit_rate_profiles WHERE has_live_odds = false;

-- Get profiles by source book
-- SELECT source_book, COUNT(*) FROM nba_hit_rate_profiles GROUP BY source_book ORDER BY COUNT(*) DESC;

-- Get profiles with fresh FanDuel odds
-- SELECT * FROM nba_hit_rate_profiles WHERE source_book = 'fanduel' AND has_live_odds = true;
