-- ============================================================
-- Migration: Add SGP (Same Game Parlay) ID columns to nba_hit_rate_profiles
-- ============================================================
-- 
-- Purpose: Store SGP IDs from OddsBlaze for building same game parlays
-- The SGP ID is book-specific, so we store the SGP from the "best" book for each side
--
-- Usage after migration:
--   1. Re-run calculate_hit_rates.py to populate the new columns
--   2. Frontend can use these IDs to build SGP parlay links
--
-- ============================================================

-- Add over_sgp column (SGP ID for over bet from best book)
ALTER TABLE nba_hit_rate_profiles
ADD COLUMN IF NOT EXISTS over_sgp TEXT;

-- Add under_sgp column (SGP ID for under bet from best book)
ALTER TABLE nba_hit_rate_profiles
ADD COLUMN IF NOT EXISTS under_sgp TEXT;

-- Add comments for documentation
COMMENT ON COLUMN nba_hit_rate_profiles.over_sgp IS 'Same Game Parlay ID for over bet from the best-priced sportsbook';
COMMENT ON COLUMN nba_hit_rate_profiles.under_sgp IS 'Same Game Parlay ID for under bet from the best-priced sportsbook';

-- Optional: Create index if you plan to query by SGP ID
-- CREATE INDEX IF NOT EXISTS idx_nba_hit_rate_profiles_over_sgp ON nba_hit_rate_profiles(over_sgp) WHERE over_sgp IS NOT NULL;
-- CREATE INDEX IF NOT EXISTS idx_nba_hit_rate_profiles_under_sgp ON nba_hit_rate_profiles(under_sgp) WHERE under_sgp IS NOT NULL;

