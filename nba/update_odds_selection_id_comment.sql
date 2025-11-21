-- Update odds_selection_id column comment to reflect stable key usage
-- The stable key never changes when lines move, making it reliable for lookups

COMMENT ON COLUMN nba_hit_rate_profiles.odds_selection_id IS 
'Stable key for Redis hitrate lookup (props:nba:hitrate). 
Unlike SID, this key never changes when lines move.
Format: sha1 hash of "event_id|entity|market" (no line).
Use: HGET props:nba:hitrate {odds_selection_id} → current odds data';

-- Example lookup from frontend:
-- 1. Get odds_selection_id from nba_hit_rate_profiles
-- 2. HGET props:nba:hitrate {odds_selection_id}
-- 3. Get current line, best over/under prices, etc.

