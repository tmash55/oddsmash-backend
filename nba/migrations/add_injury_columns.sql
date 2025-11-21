-- ============================================================
-- Add injury columns to nba_players_hr table
-- ============================================================
-- 
-- These columns store injury status from the official NBA injury report.
-- Updated by the injury report ingestor.
-- ============================================================

-- Add injury_status column
ALTER TABLE nba_players_hr 
ADD COLUMN IF NOT EXISTS injury_status TEXT;

-- Add injury_notes column  
ALTER TABLE nba_players_hr
ADD COLUMN IF NOT EXISTS injury_notes TEXT;

-- Add last injury update timestamp
ALTER TABLE nba_players_hr
ADD COLUMN IF NOT EXISTS injury_updated_at TIMESTAMPTZ;

-- Comments
COMMENT ON COLUMN nba_players_hr.injury_status IS 
'Current injury status: Out, Questionable, Doubtful, Probable, Available';

COMMENT ON COLUMN nba_players_hr.injury_notes IS 
'Injury description from NBA report (e.g., "Injury/Illness - Left Ankle; Sprain")';

COMMENT ON COLUMN nba_players_hr.injury_updated_at IS 
'When the injury status was last updated from the NBA report';

-- Index for filtering by injury status
CREATE INDEX IF NOT EXISTS idx_players_injury_status 
ON nba_players_hr(injury_status) 
WHERE injury_status IS NOT NULL;







