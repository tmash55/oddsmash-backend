-- Add odds selection ID to nba_hit_rate_profiles
-- This is the unique identifier from OddsBlaze/Redis that links to alternate lines

ALTER TABLE nba_hit_rate_profiles
ADD COLUMN odds_selection_id text;

-- Add comment
COMMENT ON COLUMN nba_hit_rate_profiles.odds_selection_id IS 'Selection ID (SID) from odds API - used to fetch alternate lines from Redis (props:nba:rows:alt:{sid})';

-- Index for fast lookups when frontend requests alternate lines
CREATE INDEX idx_hit_rate_odds_sid ON nba_hit_rate_profiles (odds_selection_id) WHERE odds_selection_id IS NOT NULL;









