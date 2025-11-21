-- Add game context fields to nba_hit_rate_profiles table
-- These fields provide additional context about the game conditions

-- 1. Home/Away indicator (is the player playing at home or away?)
ALTER TABLE nba_hit_rate_profiles
ADD COLUMN home_away text;

-- 2. National broadcast network (e.g., "ESPN", "TNT", "ABC", null if local)
ALTER TABLE nba_hit_rate_profiles
ADD COLUMN national_broadcast text;

-- 3. Is this a prime time game? (national broadcast scope = "natl")
ALTER TABLE nba_hit_rate_profiles
ADD COLUMN is_primetime boolean DEFAULT false;

-- Add comment to explain home_away values
COMMENT ON COLUMN nba_hit_rate_profiles.home_away IS 'H for home, A for away';

-- Add comment to explain is_primetime
COMMENT ON COLUMN nba_hit_rate_profiles.is_primetime IS 'True if game has national broadcast scope (ESPN, TNT, ABC, etc.)';

-- Create index on is_primetime for filtering prime time props
CREATE INDEX idx_hit_rate_primetime ON nba_hit_rate_profiles (is_primetime) WHERE is_primetime = true;

-- Create index on home_away for filtering home vs away performance
CREATE INDEX idx_hit_rate_home_away ON nba_hit_rate_profiles (player_id, home_away);









