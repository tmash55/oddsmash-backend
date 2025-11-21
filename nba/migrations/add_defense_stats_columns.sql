-- ============================================================
-- Migration: Add extended stats columns to nba_team_defense_by_position
-- ============================================================
-- Adds:
-- 1. L10, L15, L20 trending stats
-- 2. Missing rank columns for all stats
-- 3. Shooting volume and efficiency columns
-- ============================================================

-- L10 trending stats
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_pts_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_reb_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_ast_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_fg3m_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_stl_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_blk_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_tov_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_pra_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_pr_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_pa_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_ra_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l10_bs_avg NUMERIC(5,1);

-- L15 trending stats
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_pts_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_reb_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_ast_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_fg3m_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_stl_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_blk_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_tov_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_pra_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_pr_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_pa_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_ra_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l15_bs_avg NUMERIC(5,1);

-- L20 trending stats
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_pts_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_reb_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_ast_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_fg3m_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_stl_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_blk_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_tov_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_pra_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_pr_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_pa_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_ra_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l20_bs_avg NUMERIC(5,1);

-- L5 missing stats (stl, blk, tov, combos)
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_stl_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_blk_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_tov_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_pr_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_pa_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_ra_avg NUMERIC(5,1);
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS l5_bs_avg NUMERIC(5,1);

-- Shooting volume rank columns
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS fgm_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS fga_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS fg3a_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS ftm_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS fta_rank INT;

-- Shooting efficiency rank columns
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS fg_pct_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS fg3_pct_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS ft_pct_rank INT;

-- Rebounding breakdown rank columns
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS oreb_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS dreb_rank INT;

-- Other rank columns
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS minutes_rank INT;
ALTER TABLE nba_team_defense_by_position ADD COLUMN IF NOT EXISTS dd2_pct_rank INT;

-- ============================================================
-- Summary of new columns added:
-- ============================================================
-- TRENDING (L10, L15, L20 for all key stats):
--   l10/l15/l20_pts_avg, l10/l15/l20_reb_avg, l10/l15/l20_ast_avg,
--   l10/l15/l20_fg3m_avg, l10/l15/l20_stl_avg, l10/l15/l20_blk_avg,
--   l10/l15/l20_tov_avg, l10/l15/l20_pra_avg, l10/l15/l20_pr_avg,
--   l10/l15/l20_pa_avg, l10/l15/l20_ra_avg, l10/l15/l20_bs_avg
--
-- RANKS (for ALL stats):
--   fgm_rank, fga_rank, fg3a_rank, ftm_rank, fta_rank
--   fg_pct_rank, fg3_pct_rank, ft_pct_rank
--   oreb_rank, dreb_rank
--   minutes_rank, dd2_pct_rank
-- ============================================================

