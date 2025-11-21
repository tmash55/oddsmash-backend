-- Add odds player ID columns to nba_players_hr table
-- Run this migration before using sync_odds_player_ids.py

-- Add columns
ALTER TABLE nba_players_hr
ADD COLUMN IF NOT EXISTS odds_player_id text UNIQUE,
ADD COLUMN IF NOT EXISTS odds_team_id text,
ADD COLUMN IF NOT EXISTS odds_team_name text,
ADD COLUMN IF NOT EXISTS odds_team_abbr text;

-- Add index for faster lookups
CREATE INDEX IF NOT EXISTS idx_nba_players_hr_odds_player_id 
ON nba_players_hr(odds_player_id)
WHERE odds_player_id IS NOT NULL;

-- Add comment
COMMENT ON COLUMN nba_players_hr.odds_player_id IS 'Player ID from OddsBlaze API (UUID)';
COMMENT ON COLUMN nba_players_hr.odds_team_id IS 'Team ID from OddsBlaze API (UUID)';
COMMENT ON COLUMN nba_players_hr.odds_team_name IS 'Team name from OddsBlaze API (e.g., "Indiana Pacers")';
COMMENT ON COLUMN nba_players_hr.odds_team_abbr IS 'Team abbreviation from OddsBlaze API (e.g., "IND")';









