-- ============================================================
-- Migration: Add L5, L10, L15, L20 RANK columns
-- ============================================================
-- Adds ranking columns for all trending stats windows
-- Rank 1 = allows least = best defense = hardest matchup
-- Rank 30 = allows most = worst defense = easiest matchup
-- ============================================================

-- L5 rank columns (for key stats)
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_pts_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_reb_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_ast_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_fg3m_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_stl_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_blk_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_tov_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_pra_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_pr_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_pa_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_ra_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_bs_rank INT;

-- L10 rank columns
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_pts_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_reb_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_ast_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_fg3m_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_stl_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_blk_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_tov_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_pra_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_pr_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_pa_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_ra_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_bs_rank INT;

-- L15 rank columns
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_pts_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_reb_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_ast_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_fg3m_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_stl_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_blk_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_tov_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_pra_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_pr_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_pa_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_ra_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_bs_rank INT;

-- L20 rank columns
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_pts_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_reb_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_ast_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_fg3m_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_stl_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_blk_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_tov_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_pra_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_pr_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_pa_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_ra_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_bs_rank INT;

-- ============================================================
-- Summary: 48 new rank columns (12 stats × 4 windows)
-- ============================================================
-- For each window (L5, L10, L15, L20):
--   pts_rank, reb_rank, ast_rank, fg3m_rank,
--   stl_rank, blk_rank, tov_rank, pra_rank,
--   pr_rank, pa_rank, ra_rank, bs_rank
-- ============================================================

