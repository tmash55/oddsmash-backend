-- ============================================================
-- Add Missing Rank Columns to nba_team_defense_by_position
-- ============================================================
-- Adds rank columns for all markets so RPC functions work fully
-- ============================================================

-- Threes
ALTER TABLE nba_team_defense_by_position 
ADD COLUMN IF NOT EXISTS fg3m_rank INTEGER;

-- Steals
ALTER TABLE nba_team_defense_by_position 
ADD COLUMN IF NOT EXISTS stl_rank INTEGER;

-- Blocks
ALTER TABLE nba_team_defense_by_position 
ADD COLUMN IF NOT EXISTS blk_rank INTEGER;

-- Turnovers (forced)
ALTER TABLE nba_team_defense_by_position 
ADD COLUMN IF NOT EXISTS tov_rank INTEGER;

-- Points + Rebounds
ALTER TABLE nba_team_defense_by_position 
ADD COLUMN IF NOT EXISTS pr_rank INTEGER;

-- Points + Assists
ALTER TABLE nba_team_defense_by_position 
ADD COLUMN IF NOT EXISTS pa_rank INTEGER;

-- Rebounds + Assists
ALTER TABLE nba_team_defense_by_position 
ADD COLUMN IF NOT EXISTS ra_rank INTEGER;

-- Blocks + Steals
ALTER TABLE nba_team_defense_by_position 
ADD COLUMN IF NOT EXISTS bs_rank INTEGER;

-- ============================================================
-- Add indexes for ranking queries
-- ============================================================

CREATE INDEX IF NOT EXISTS idx_team_defense_fg3m_rank 
    ON nba_team_defense_by_position(position, fg3m_rank);

CREATE INDEX IF NOT EXISTS idx_team_defense_stl_rank 
    ON nba_team_defense_by_position(position, stl_rank);

CREATE INDEX IF NOT EXISTS idx_team_defense_blk_rank 
    ON nba_team_defense_by_position(position, blk_rank);

-- ============================================================
-- Comments
-- ============================================================

COMMENT ON COLUMN nba_team_defense_by_position.fg3m_rank IS 
'Rank 1 = allows most 3PM, 30 = allows least';

COMMENT ON COLUMN nba_team_defense_by_position.stl_rank IS 
'Rank 1 = allows most steals, 30 = allows least';

COMMENT ON COLUMN nba_team_defense_by_position.blk_rank IS 
'Rank 1 = allows most blocks, 30 = allows least';

COMMENT ON COLUMN nba_team_defense_by_position.tov_rank IS 
'Rank 1 = forces most turnovers, 30 = forces least';

