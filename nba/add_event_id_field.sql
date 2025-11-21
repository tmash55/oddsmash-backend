-- Add event_id to nba_hit_rate_profiles for fetching game odds

ALTER TABLE nba_hit_rate_profiles
ADD COLUMN event_id text;

COMMENT ON COLUMN nba_hit_rate_profiles.event_id IS 'OddsBlaze event ID - use this to fetch game totals/spreads from Redis';

-- Index for fast lookup
CREATE INDEX idx_hit_rate_event_id ON nba_hit_rate_profiles (event_id) WHERE event_id IS NOT NULL;









