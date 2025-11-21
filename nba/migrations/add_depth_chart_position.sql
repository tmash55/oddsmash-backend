-- Add depth_chart_pos column to nba_players_hr table
-- This stores the player's depth chart position from Sleeper API

ALTER TABLE nba_players_hr
ADD COLUMN IF NOT EXISTS depth_chart_pos TEXT;

COMMENT ON COLUMN nba_players_hr.depth_chart_pos IS 'Depth chart position from Sleeper API (PG, SG, SF, PF, C)';

-- Create index for position lookups
CREATE INDEX IF NOT EXISTS idx_players_depth_chart_pos ON nba_players_hr (depth_chart_pos) WHERE depth_chart_pos IS NOT NULL;







