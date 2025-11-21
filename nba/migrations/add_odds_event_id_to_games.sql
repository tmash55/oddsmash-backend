-- Migration: Add odds_event_id column to nba_games_hr
-- Purpose: Store OddsBlaze event_id to enable accurate mapping from Redis odds to games
-- Date: 2025-12-05

-- Add the column
ALTER TABLE nba_games_hr
ADD COLUMN IF NOT EXISTS odds_event_id TEXT;

-- Add index for fast lookups by odds_event_id
CREATE INDEX IF NOT EXISTS idx_nba_games_hr_odds_event_id 
ON nba_games_hr(odds_event_id);

-- Add a comment explaining the column
COMMENT ON COLUMN nba_games_hr.odds_event_id IS 
'OddsBlaze event_id for this game. Used to accurately map Redis odds data to the correct game.';




