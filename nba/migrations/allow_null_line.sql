-- ============================================================
-- Allow NULL in line column for preview profiles
-- ============================================================
-- Preview profiles (players without odds) won't have a line value.
-- This allows us to store them alongside profiles with odds.
-- ============================================================

-- Allow NULL for line column
ALTER TABLE nba_hit_rate_profiles 
ALTER COLUMN line DROP NOT NULL;

-- Add comment to explain
COMMENT ON COLUMN nba_hit_rate_profiles.line IS 
'Betting line value. NULL for preview profiles (players without odds yet).';






