-- ============================================================
-- RPC: Get Defense vs Position (DVP) Rankings
-- ============================================================
-- 
-- Returns comprehensive defense vs position stats with rankings
-- for the DVP cheatsheet/heatmap view.
--
-- Usage:
--   SELECT * FROM get_dvp_rankings('PG', '2025-26');
--   SELECT * FROM get_dvp_rankings('C');
--
-- Includes min/max values for heatmap color scaling
-- ============================================================

DROP FUNCTION IF EXISTS get_dvp_rankings(TEXT, TEXT);

CREATE OR REPLACE FUNCTION get_dvp_rankings(
  p_position TEXT DEFAULT 'PG',
  p_season TEXT DEFAULT '2025-26'
)
RETURNS TABLE (
  team_id BIGINT,
  team_name TEXT,
  team_abbr TEXT,
  def_position TEXT,
  season TEXT,
  games INT,
  
  -- Basic stats
  pts_avg NUMERIC,
  reb_avg NUMERIC,
  ast_avg NUMERIC,
  fg3m_avg NUMERIC,
  stl_avg NUMERIC,
  blk_avg NUMERIC,
  tov_avg NUMERIC,
  
  -- Basic ranks
  pts_rank INT,
  reb_rank INT,
  ast_rank INT,
  fg3m_rank INT,
  stl_rank INT,
  blk_rank INT,
  tov_rank INT,
  
  -- Shooting volume stats
  fgm_avg NUMERIC,
  fga_avg NUMERIC,
  fg3a_avg NUMERIC,
  ftm_avg NUMERIC,
  fta_avg NUMERIC,
  
  -- Shooting volume ranks
  fgm_rank INT,
  fga_rank INT,
  fg3a_rank INT,
  ftm_rank INT,
  fta_rank INT,
  
  -- Shooting efficiency stats
  fg_pct NUMERIC,
  fg3_pct NUMERIC,
  ft_pct NUMERIC,
  
  -- Shooting efficiency ranks
  fg_pct_rank INT,
  fg3_pct_rank INT,
  ft_pct_rank INT,
  
  -- Rebounding breakdown
  oreb_avg NUMERIC,
  dreb_avg NUMERIC,
  oreb_rank INT,
  dreb_rank INT,
  
  -- Other stats
  minutes_avg NUMERIC,
  minutes_rank INT,
  
  -- Combo stats
  pra_avg NUMERIC,
  pr_avg NUMERIC,
  pa_avg NUMERIC,
  ra_avg NUMERIC,
  bs_avg NUMERIC,
  pra_rank INT,
  pr_rank INT,
  pa_rank INT,
  ra_rank INT,
  bs_rank INT,
  dd2_pct NUMERIC,
  dd2_pct_rank INT,
  
  -- L5 trending stats
  l5_pts_avg NUMERIC,
  l5_reb_avg NUMERIC,
  l5_ast_avg NUMERIC,
  l5_fg3m_avg NUMERIC,
  l5_stl_avg NUMERIC,
  l5_blk_avg NUMERIC,
  l5_tov_avg NUMERIC,
  l5_pra_avg NUMERIC,
  l5_pr_avg NUMERIC,
  l5_pa_avg NUMERIC,
  l5_ra_avg NUMERIC,
  l5_bs_avg NUMERIC,
  
  -- L5 trending ranks
  l5_pts_rank INT,
  l5_reb_rank INT,
  l5_ast_rank INT,
  l5_fg3m_rank INT,
  l5_stl_rank INT,
  l5_blk_rank INT,
  l5_tov_rank INT,
  l5_pra_rank INT,
  l5_pr_rank INT,
  l5_pa_rank INT,
  l5_ra_rank INT,
  l5_bs_rank INT,
  
  -- L10 trending stats
  l10_pts_avg NUMERIC,
  l10_reb_avg NUMERIC,
  l10_ast_avg NUMERIC,
  l10_fg3m_avg NUMERIC,
  l10_stl_avg NUMERIC,
  l10_blk_avg NUMERIC,
  l10_tov_avg NUMERIC,
  l10_pra_avg NUMERIC,
  l10_pr_avg NUMERIC,
  l10_pa_avg NUMERIC,
  l10_ra_avg NUMERIC,
  l10_bs_avg NUMERIC,
  
  -- L10 trending ranks
  l10_pts_rank INT,
  l10_reb_rank INT,
  l10_ast_rank INT,
  l10_fg3m_rank INT,
  l10_stl_rank INT,
  l10_blk_rank INT,
  l10_tov_rank INT,
  l10_pra_rank INT,
  l10_pr_rank INT,
  l10_pa_rank INT,
  l10_ra_rank INT,
  l10_bs_rank INT,
  
  -- L15 trending stats
  l15_pts_avg NUMERIC,
  l15_reb_avg NUMERIC,
  l15_ast_avg NUMERIC,
  l15_fg3m_avg NUMERIC,
  l15_stl_avg NUMERIC,
  l15_blk_avg NUMERIC,
  l15_tov_avg NUMERIC,
  l15_pra_avg NUMERIC,
  l15_pr_avg NUMERIC,
  l15_pa_avg NUMERIC,
  l15_ra_avg NUMERIC,
  l15_bs_avg NUMERIC,
  
  -- L15 trending ranks
  l15_pts_rank INT,
  l15_reb_rank INT,
  l15_ast_rank INT,
  l15_fg3m_rank INT,
  l15_stl_rank INT,
  l15_blk_rank INT,
  l15_tov_rank INT,
  l15_pra_rank INT,
  l15_pr_rank INT,
  l15_pa_rank INT,
  l15_ra_rank INT,
  l15_bs_rank INT,
  
  -- L20 trending stats
  l20_pts_avg NUMERIC,
  l20_reb_avg NUMERIC,
  l20_ast_avg NUMERIC,
  l20_fg3m_avg NUMERIC,
  l20_stl_avg NUMERIC,
  l20_blk_avg NUMERIC,
  l20_tov_avg NUMERIC,
  l20_pra_avg NUMERIC,
  l20_pr_avg NUMERIC,
  l20_pa_avg NUMERIC,
  l20_ra_avg NUMERIC,
  l20_bs_avg NUMERIC,
  
  -- L20 trending ranks
  l20_pts_rank INT,
  l20_reb_rank INT,
  l20_ast_rank INT,
  l20_fg3m_rank INT,
  l20_stl_rank INT,
  l20_blk_rank INT,
  l20_tov_rank INT,
  l20_pra_rank INT,
  l20_pr_rank INT,
  l20_pa_rank INT,
  l20_ra_rank INT,
  l20_bs_rank INT,
  
  -- Min/max for heatmap scaling (basic stats)
  min_pts NUMERIC,
  max_pts NUMERIC,
  min_reb NUMERIC,
  max_reb NUMERIC,
  min_ast NUMERIC,
  max_ast NUMERIC,
  min_fg3m NUMERIC,
  max_fg3m NUMERIC,
  min_stl NUMERIC,
  max_stl NUMERIC,
  min_blk NUMERIC,
  max_blk NUMERIC,
  min_tov NUMERIC,
  max_tov NUMERIC,
  min_pra NUMERIC,
  max_pra NUMERIC,
  
  -- Min/max for combo stats
  min_pr NUMERIC,
  max_pr NUMERIC,
  min_pa NUMERIC,
  max_pa NUMERIC,
  min_ra NUMERIC,
  max_ra NUMERIC,
  min_bs NUMERIC,
  max_bs NUMERIC,
  
  -- Min/max for shooting stats
  min_fga NUMERIC,
  max_fga NUMERIC,
  min_fg_pct NUMERIC,
  max_fg_pct NUMERIC,
  min_fg3_pct NUMERIC,
  max_fg3_pct NUMERIC,
  min_fta NUMERIC,
  max_fta NUMERIC,
  min_minutes NUMERIC,
  max_minutes NUMERIC
)
LANGUAGE plpgsql
AS $$
BEGIN
  RETURN QUERY
  WITH 
  -- Get max games across all positions for each team (team's total games)
  team_games AS (
    SELECT 
      tg.team_id,
      MAX(tg.games)::INT AS total_games
    FROM nba_team_defense_by_position tg
    WHERE tg.season = p_season
    GROUP BY tg.team_id
  ),
  minmax AS (
    SELECT
      MIN(d.pts_avg) AS mm_min_pts, MAX(d.pts_avg) AS mm_max_pts,
      MIN(d.reb_avg) AS mm_min_reb, MAX(d.reb_avg) AS mm_max_reb,
      MIN(d.ast_avg) AS mm_min_ast, MAX(d.ast_avg) AS mm_max_ast,
      MIN(d.fg3m_avg) AS mm_min_fg3m, MAX(d.fg3m_avg) AS mm_max_fg3m,
      MIN(d.stl_avg) AS mm_min_stl, MAX(d.stl_avg) AS mm_max_stl,
      MIN(d.blk_avg) AS mm_min_blk, MAX(d.blk_avg) AS mm_max_blk,
      MIN(d.tov_avg) AS mm_min_tov, MAX(d.tov_avg) AS mm_max_tov,
      MIN(d.pra_avg) AS mm_min_pra, MAX(d.pra_avg) AS mm_max_pra,
      MIN(d.pr_avg) AS mm_min_pr, MAX(d.pr_avg) AS mm_max_pr,
      MIN(d.pa_avg) AS mm_min_pa, MAX(d.pa_avg) AS mm_max_pa,
      MIN(d.ra_avg) AS mm_min_ra, MAX(d.ra_avg) AS mm_max_ra,
      MIN(d.bs_avg) AS mm_min_bs, MAX(d.bs_avg) AS mm_max_bs,
      MIN(d.fga_avg) AS mm_min_fga, MAX(d.fga_avg) AS mm_max_fga,
      MIN(d.fg_pct) AS mm_min_fg_pct, MAX(d.fg_pct) AS mm_max_fg_pct,
      MIN(d.fg3_pct) AS mm_min_fg3_pct, MAX(d.fg3_pct) AS mm_max_fg3_pct,
      MIN(d.fta_avg) AS mm_min_fta, MAX(d.fta_avg) AS mm_max_fta,
      MIN(d.minutes_avg) AS mm_min_minutes, MAX(d.minutes_avg) AS mm_max_minutes
    FROM nba_team_defense_by_position d
    WHERE d.position = p_position
      AND d.season = p_season
  )
  SELECT 
    d.team_id,
    d.team_name,
    d.team_abbr,
    d.position AS def_position,
    d.season,
    tg.total_games,  -- Use team's total games instead of position-specific
    
    -- Basic stats
    d.pts_avg,
    d.reb_avg,
    d.ast_avg,
    d.fg3m_avg,
    d.stl_avg,
    d.blk_avg,
    d.tov_avg,
    
    -- Basic ranks
    d.pts_rank,
    d.reb_rank,
    d.ast_rank,
    d.fg3m_rank,
    d.stl_rank,
    d.blk_rank,
    d.tov_rank,
    
    -- Shooting volume stats
    d.fgm_avg,
    d.fga_avg,
    d.fg3a_avg,
    d.ftm_avg,
    d.fta_avg,
    
    -- Shooting volume ranks
    d.fgm_rank,
    d.fga_rank,
    d.fg3a_rank,
    d.ftm_rank,
    d.fta_rank,
    
    -- Shooting efficiency stats
    d.fg_pct,
    d.fg3_pct,
    d.ft_pct,
    
    -- Shooting efficiency ranks
    d.fg_pct_rank,
    d.fg3_pct_rank,
    d.ft_pct_rank,
    
    -- Rebounding breakdown
    d.oreb_avg,
    d.dreb_avg,
    d.oreb_rank,
    d.dreb_rank,
    
    -- Other stats
    d.minutes_avg,
    d.minutes_rank,
    
    -- Combo stats
    d.pra_avg,
    d.pr_avg,
    d.pa_avg,
    d.ra_avg,
    d.bs_avg,
    d.pra_rank,
    d.pr_rank,
    d.pa_rank,
    d.ra_rank,
    d.bs_rank,
    d.dd2_pct,
    d.dd2_pct_rank,
    
    -- L5 trending stats
    d.l5_pts_avg,
    d.l5_reb_avg,
    d.l5_ast_avg,
    d.l5_fg3m_avg,
    d.l5_stl_avg,
    d.l5_blk_avg,
    d.l5_tov_avg,
    d.l5_pra_avg,
    d.l5_pr_avg,
    d.l5_pa_avg,
    d.l5_ra_avg,
    d.l5_bs_avg,
    
    -- L5 trending ranks
    d.l5_pts_rank,
    d.l5_reb_rank,
    d.l5_ast_rank,
    d.l5_fg3m_rank,
    d.l5_stl_rank,
    d.l5_blk_rank,
    d.l5_tov_rank,
    d.l5_pra_rank,
    d.l5_pr_rank,
    d.l5_pa_rank,
    d.l5_ra_rank,
    d.l5_bs_rank,
    
    -- L10 trending stats
    d.l10_pts_avg,
    d.l10_reb_avg,
    d.l10_ast_avg,
    d.l10_fg3m_avg,
    d.l10_stl_avg,
    d.l10_blk_avg,
    d.l10_tov_avg,
    d.l10_pra_avg,
    d.l10_pr_avg,
    d.l10_pa_avg,
    d.l10_ra_avg,
    d.l10_bs_avg,
    
    -- L10 trending ranks
    d.l10_pts_rank,
    d.l10_reb_rank,
    d.l10_ast_rank,
    d.l10_fg3m_rank,
    d.l10_stl_rank,
    d.l10_blk_rank,
    d.l10_tov_rank,
    d.l10_pra_rank,
    d.l10_pr_rank,
    d.l10_pa_rank,
    d.l10_ra_rank,
    d.l10_bs_rank,
    
    -- L15 trending stats
    d.l15_pts_avg,
    d.l15_reb_avg,
    d.l15_ast_avg,
    d.l15_fg3m_avg,
    d.l15_stl_avg,
    d.l15_blk_avg,
    d.l15_tov_avg,
    d.l15_pra_avg,
    d.l15_pr_avg,
    d.l15_pa_avg,
    d.l15_ra_avg,
    d.l15_bs_avg,
    
    -- L15 trending ranks
    d.l15_pts_rank,
    d.l15_reb_rank,
    d.l15_ast_rank,
    d.l15_fg3m_rank,
    d.l15_stl_rank,
    d.l15_blk_rank,
    d.l15_tov_rank,
    d.l15_pra_rank,
    d.l15_pr_rank,
    d.l15_pa_rank,
    d.l15_ra_rank,
    d.l15_bs_rank,
    
    -- L20 trending stats
    d.l20_pts_avg,
    d.l20_reb_avg,
    d.l20_ast_avg,
    d.l20_fg3m_avg,
    d.l20_stl_avg,
    d.l20_blk_avg,
    d.l20_tov_avg,
    d.l20_pra_avg,
    d.l20_pr_avg,
    d.l20_pa_avg,
    d.l20_ra_avg,
    d.l20_bs_avg,
    
    -- L20 trending ranks
    d.l20_pts_rank,
    d.l20_reb_rank,
    d.l20_ast_rank,
    d.l20_fg3m_rank,
    d.l20_stl_rank,
    d.l20_blk_rank,
    d.l20_tov_rank,
    d.l20_pra_rank,
    d.l20_pr_rank,
    d.l20_pa_rank,
    d.l20_ra_rank,
    d.l20_bs_rank,
    
    -- Min/max for heatmap scaling (basic)
    m.mm_min_pts,
    m.mm_max_pts,
    m.mm_min_reb,
    m.mm_max_reb,
    m.mm_min_ast,
    m.mm_max_ast,
    m.mm_min_fg3m,
    m.mm_max_fg3m,
    m.mm_min_stl,
    m.mm_max_stl,
    m.mm_min_blk,
    m.mm_max_blk,
    m.mm_min_tov,
    m.mm_max_tov,
    m.mm_min_pra,
    m.mm_max_pra,
    
    -- Min/max for combo stats
    m.mm_min_pr,
    m.mm_max_pr,
    m.mm_min_pa,
    m.mm_max_pa,
    m.mm_min_ra,
    m.mm_max_ra,
    m.mm_min_bs,
    m.mm_max_bs,
    
    -- Min/max for shooting stats
    m.mm_min_fga,
    m.mm_max_fga,
    m.mm_min_fg_pct,
    m.mm_max_fg_pct,
    m.mm_min_fg3_pct,
    m.mm_max_fg3_pct,
    m.mm_min_fta,
    m.mm_max_fta,
    m.mm_min_minutes,
    m.mm_max_minutes
    
  FROM nba_team_defense_by_position d
  JOIN team_games tg ON tg.team_id = d.team_id
  CROSS JOIN minmax m
  WHERE d.position = p_position
    AND d.season = p_season
  ORDER BY d.pts_rank DESC;  -- Worst defense first (allows most points)
END;
$$;

-- Grant permissions
GRANT EXECUTE ON FUNCTION get_dvp_rankings(TEXT, TEXT) TO anon, authenticated, service_role;

-- ============================================================
-- Example usage:
-- ============================================================
-- SELECT * FROM get_dvp_rankings('PG');
-- SELECT * FROM get_dvp_rankings('C', '2025-26');
--
-- Frontend can use min/max values for heatmap coloring:
--   const normalized = (value - min) / (max - min);
--   const color = interpolateColor(normalized); // 0=green (good), 1=red (bad)
-- ============================================================

