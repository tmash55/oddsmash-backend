-- ============================================================
-- RPC: Get Team Defense Details by Position
-- ============================================================
-- Returns comprehensive defensive stats for a team against a specific position.
-- Use this for drill-down/modal views when user wants full context.
--
-- Usage:
--   SELECT * FROM get_team_defense_details(1610612747, 'PG');  -- Lakers vs PGs
--   SELECT * FROM get_team_defense_details(1610612747, 'PG', '2025-26');
-- ============================================================

DROP FUNCTION IF EXISTS get_team_defense_details(BIGINT, TEXT, TEXT);

CREATE OR REPLACE FUNCTION get_team_defense_details(
    p_team_id BIGINT,
    p_position TEXT,
    p_season TEXT DEFAULT '2025-26'
)
RETURNS TABLE (
    -- Team Info
    team_id BIGINT,
    team_abbr TEXT,
    team_name TEXT,
    def_position TEXT,
    season TEXT,
    games INTEGER,
    
    -- Scoring
    pts_avg NUMERIC,
    pts_rank INTEGER,
    pts_min INTEGER,
    pts_max INTEGER,
    
    -- Shooting
    fgm_avg NUMERIC,
    fga_avg NUMERIC,
    fg_pct NUMERIC,
    fg3m_avg NUMERIC,
    fg3a_avg NUMERIC,
    fg3_pct NUMERIC,
    fg3m_rank INTEGER,
    ftm_avg NUMERIC,
    fta_avg NUMERIC,
    ft_pct NUMERIC,
    
    -- Rebounds
    oreb_avg NUMERIC,
    dreb_avg NUMERIC,
    reb_avg NUMERIC,
    reb_rank INTEGER,
    reb_min INTEGER,
    reb_max INTEGER,
    
    -- Playmaking
    ast_avg NUMERIC,
    ast_rank INTEGER,
    ast_min INTEGER,
    ast_max INTEGER,
    
    -- Defense & Misc
    stl_avg NUMERIC,
    stl_rank INTEGER,
    blk_avg NUMERIC,
    blk_rank INTEGER,
    tov_avg NUMERIC,
    tov_rank INTEGER,
    
    -- Combo Stats
    pra_avg NUMERIC,
    pra_rank INTEGER,
    pr_avg NUMERIC,
    pr_rank INTEGER,
    pa_avg NUMERIC,
    pa_rank INTEGER,
    ra_avg NUMERIC,
    ra_rank INTEGER,
    bs_avg NUMERIC,
    bs_rank INTEGER,
    
    -- Double-Doubles
    dd2_total INTEGER,
    dd2_pct NUMERIC,
    
    -- Last 5 Games (Trend)
    l5_pts_avg NUMERIC,
    l5_reb_avg NUMERIC,
    l5_ast_avg NUMERIC,
    l5_pra_avg NUMERIC,
    l5_fg3m_avg NUMERIC,
    
    -- Minutes
    minutes_avg NUMERIC,
    
    -- Metadata
    updated_at TIMESTAMPTZ
)
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
BEGIN
    RETURN QUERY
    SELECT 
        d.team_id::BIGINT,
        d.team_abbr,
        d.team_name,
        d.position AS def_position,
        d.season,
        d.games,
        
        -- Scoring
        d.pts_avg,
        d.pts_rank,
        d.pts_min,
        d.pts_max,
        
        -- Shooting
        d.fgm_avg,
        d.fga_avg,
        d.fg_pct,
        d.fg3m_avg,
        d.fg3a_avg,
        d.fg3_pct,
        d.fg3m_rank,
        d.ftm_avg,
        d.fta_avg,
        d.ft_pct,
        
        -- Rebounds
        d.oreb_avg,
        d.dreb_avg,
        d.reb_avg,
        d.reb_rank,
        d.reb_min,
        d.reb_max,
        
        -- Playmaking
        d.ast_avg,
        d.ast_rank,
        d.ast_min,
        d.ast_max,
        
        -- Defense & Misc
        d.stl_avg,
        d.stl_rank,
        d.blk_avg,
        d.blk_rank,
        d.tov_avg,
        d.tov_rank,
        
        -- Combo Stats
        d.pra_avg,
        d.pra_rank,
        d.pr_avg,
        d.pr_rank,
        d.pa_avg,
        d.pa_rank,
        d.ra_avg,
        d.ra_rank,
        d.bs_avg,
        d.bs_rank,
        
        -- Double-Doubles
        d.dd2_total,
        d.dd2_pct,
        
        -- Last 5 Games
        d.l5_pts_avg,
        d.l5_reb_avg,
        d.l5_ast_avg,
        d.l5_pra_avg,
        d.l5_fg3m_avg,
        
        -- Minutes
        d.minutes_avg,
        
        -- Metadata
        d.updated_at
    FROM nba_team_defense_by_position d
    WHERE d.team_id = p_team_id
      AND d.position = UPPER(p_position)
      AND d.season = p_season;
END;
$$;

-- ============================================================
-- RPC: Get Team Defense Details for ALL Positions
-- ============================================================
-- Returns defense stats for a team against ALL positions at once.
-- Useful for team profile pages.
--
-- Usage:
--   SELECT * FROM get_team_defense_all_positions(1610612747);  -- Lakers vs all positions
-- ============================================================

DROP FUNCTION IF EXISTS get_team_defense_all_positions(BIGINT, TEXT);

CREATE OR REPLACE FUNCTION get_team_defense_all_positions(
    p_team_id BIGINT,
    p_season TEXT DEFAULT '2025-26'
)
RETURNS TABLE (
    -- Team Info
    team_id BIGINT,
    team_abbr TEXT,
    team_name TEXT,
    position TEXT,
    games INTEGER,
    
    -- Core Stats with Ranks
    pts_avg NUMERIC,
    pts_rank INTEGER,
    reb_avg NUMERIC,
    reb_rank INTEGER,
    ast_avg NUMERIC,
    ast_rank INTEGER,
    fg3m_avg NUMERIC,
    fg3m_rank INTEGER,
    stl_avg NUMERIC,
    stl_rank INTEGER,
    blk_avg NUMERIC,
    blk_rank INTEGER,
    
    -- Shooting Efficiency
    fg_pct NUMERIC,
    fg3_pct NUMERIC,
    ft_pct NUMERIC,
    
    -- Combo Stats
    pra_avg NUMERIC,
    pra_rank INTEGER,
    
    -- Last 5 Trend
    l5_pts_avg NUMERIC,
    l5_reb_avg NUMERIC,
    l5_ast_avg NUMERIC,
    
    -- Context
    minutes_avg NUMERIC,
    dd2_pct NUMERIC
)
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
BEGIN
    RETURN QUERY
    SELECT 
        d.team_id::BIGINT,
        d.team_abbr,
        d.team_name,
        d.position,
        d.games,
        
        d.pts_avg,
        d.pts_rank,
        d.reb_avg,
        d.reb_rank,
        d.ast_avg,
        d.ast_rank,
        d.fg3m_avg,
        d.fg3m_rank,
        d.stl_avg,
        d.stl_rank,
        d.blk_avg,
        d.blk_rank,
        
        d.fg_pct,
        d.fg3_pct,
        d.ft_pct,
        
        d.pra_avg,
        d.pra_rank,
        
        d.l5_pts_avg,
        d.l5_reb_avg,
        d.l5_ast_avg,
        
        d.minutes_avg,
        d.dd2_pct
    FROM nba_team_defense_by_position d
    WHERE d.team_id = p_team_id
      AND d.season = p_season
    ORDER BY 
        CASE d.position 
            WHEN 'PG' THEN 1 
            WHEN 'SG' THEN 2 
            WHEN 'SF' THEN 3 
            WHEN 'PF' THEN 4 
            WHEN 'C' THEN 5 
        END;
END;
$$;

-- ============================================================
-- RPC: Get Position Defense Rankings (League-wide)
-- ============================================================
-- Returns all teams ranked for a specific position.
-- Great for "Which teams are best/worst against PGs?" views.
--
-- Usage:
--   SELECT * FROM get_position_defense_rankings('PG');
--   SELECT * FROM get_position_defense_rankings('C', 'player_rebounds');
-- ============================================================

DROP FUNCTION IF EXISTS get_position_defense_rankings(TEXT, TEXT, TEXT);

CREATE OR REPLACE FUNCTION get_position_defense_rankings(
    p_position TEXT,
    p_market TEXT DEFAULT 'player_points',
    p_season TEXT DEFAULT '2025-26'
)
RETURNS TABLE (
    rank INTEGER,
    team_id BIGINT,
    team_abbr TEXT,
    team_name TEXT,
    games INTEGER,
    
    -- Market-specific stat
    stat_avg NUMERIC,
    stat_rank INTEGER,
    stat_min INTEGER,
    stat_max INTEGER,
    
    -- Trend (L5)
    l5_avg NUMERIC,
    trend TEXT,  -- 'up', 'down', 'stable'
    
    -- Shooting context
    fg_pct NUMERIC,
    fg3_pct NUMERIC,
    
    -- Additional context
    minutes_avg NUMERIC,
    matchup_quality TEXT
)
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
BEGIN
    RETURN QUERY
    SELECT 
        ROW_NUMBER() OVER (ORDER BY 
            CASE p_market
                WHEN 'player_points' THEN d.pts_avg
                WHEN 'player_rebounds' THEN d.reb_avg
                WHEN 'player_assists' THEN d.ast_avg
                WHEN 'player_threes_made' THEN d.fg3m_avg
                WHEN 'player_steals' THEN d.stl_avg
                WHEN 'player_blocks' THEN d.blk_avg
                WHEN 'player_points_rebounds_assists' THEN d.pra_avg
                ELSE d.pts_avg
            END DESC
        )::INTEGER AS rank,
        d.team_id::BIGINT,
        d.team_abbr,
        d.team_name,
        d.games,
        
        -- Market-specific stat
        CASE p_market
            WHEN 'player_points' THEN d.pts_avg
            WHEN 'player_rebounds' THEN d.reb_avg
            WHEN 'player_assists' THEN d.ast_avg
            WHEN 'player_threes_made' THEN d.fg3m_avg
            WHEN 'player_steals' THEN d.stl_avg
            WHEN 'player_blocks' THEN d.blk_avg
            WHEN 'player_points_rebounds_assists' THEN d.pra_avg
            ELSE d.pts_avg
        END AS stat_avg,
        
        CASE p_market
            WHEN 'player_points' THEN d.pts_rank
            WHEN 'player_rebounds' THEN d.reb_rank
            WHEN 'player_assists' THEN d.ast_rank
            WHEN 'player_threes_made' THEN d.fg3m_rank
            WHEN 'player_steals' THEN d.stl_rank
            WHEN 'player_blocks' THEN d.blk_rank
            WHEN 'player_points_rebounds_assists' THEN d.pra_rank
            ELSE d.pts_rank
        END AS stat_rank,
        
        CASE p_market
            WHEN 'player_points' THEN d.pts_min
            WHEN 'player_rebounds' THEN d.reb_min
            WHEN 'player_assists' THEN d.ast_min
            ELSE NULL
        END AS stat_min,
        
        CASE p_market
            WHEN 'player_points' THEN d.pts_max
            WHEN 'player_rebounds' THEN d.reb_max
            WHEN 'player_assists' THEN d.ast_max
            ELSE NULL
        END AS stat_max,
        
        -- L5 trend
        CASE p_market
            WHEN 'player_points' THEN d.l5_pts_avg
            WHEN 'player_rebounds' THEN d.l5_reb_avg
            WHEN 'player_assists' THEN d.l5_ast_avg
            WHEN 'player_threes_made' THEN d.l5_fg3m_avg
            WHEN 'player_points_rebounds_assists' THEN d.l5_pra_avg
            ELSE d.l5_pts_avg
        END AS l5_avg,
        
        -- Trend direction
        CASE 
            WHEN CASE p_market
                WHEN 'player_points' THEN d.l5_pts_avg
                WHEN 'player_rebounds' THEN d.l5_reb_avg
                WHEN 'player_assists' THEN d.l5_ast_avg
                ELSE d.l5_pts_avg
            END > CASE p_market
                WHEN 'player_points' THEN d.pts_avg
                WHEN 'player_rebounds' THEN d.reb_avg
                WHEN 'player_assists' THEN d.ast_avg
                ELSE d.pts_avg
            END * 1.05 THEN 'up'
            WHEN CASE p_market
                WHEN 'player_points' THEN d.l5_pts_avg
                WHEN 'player_rebounds' THEN d.l5_reb_avg
                WHEN 'player_assists' THEN d.l5_ast_avg
                ELSE d.l5_pts_avg
            END < CASE p_market
                WHEN 'player_points' THEN d.pts_avg
                WHEN 'player_rebounds' THEN d.reb_avg
                WHEN 'player_assists' THEN d.ast_avg
                ELSE d.pts_avg
            END * 0.95 THEN 'down'
            ELSE 'stable'
        END AS trend,
        
        d.fg_pct,
        d.fg3_pct,
        d.minutes_avg,
        
        CASE 
            WHEN CASE p_market
                WHEN 'player_points' THEN d.pts_rank
                WHEN 'player_rebounds' THEN d.reb_rank
                WHEN 'player_assists' THEN d.ast_rank
                ELSE d.pts_rank
            END <= 10 THEN 'favorable'
            WHEN CASE p_market
                WHEN 'player_points' THEN d.pts_rank
                WHEN 'player_rebounds' THEN d.reb_rank
                WHEN 'player_assists' THEN d.ast_rank
                ELSE d.pts_rank
            END <= 20 THEN 'neutral'
            ELSE 'unfavorable'
        END AS matchup_quality
        
    FROM nba_team_defense_by_position d
    WHERE d.position = UPPER(p_position)
      AND d.season = p_season
    ORDER BY stat_avg DESC;
END;
$$;

-- Grant access
GRANT EXECUTE ON FUNCTION get_team_defense_details(BIGINT, TEXT, TEXT) TO authenticated;
GRANT EXECUTE ON FUNCTION get_team_defense_details(BIGINT, TEXT, TEXT) TO anon;
GRANT EXECUTE ON FUNCTION get_team_defense_details(BIGINT, TEXT, TEXT) TO service_role;

GRANT EXECUTE ON FUNCTION get_team_defense_all_positions(BIGINT, TEXT) TO authenticated;
GRANT EXECUTE ON FUNCTION get_team_defense_all_positions(BIGINT, TEXT) TO anon;
GRANT EXECUTE ON FUNCTION get_team_defense_all_positions(BIGINT, TEXT) TO service_role;

GRANT EXECUTE ON FUNCTION get_position_defense_rankings(TEXT, TEXT, TEXT) TO authenticated;
GRANT EXECUTE ON FUNCTION get_position_defense_rankings(TEXT, TEXT, TEXT) TO anon;
GRANT EXECUTE ON FUNCTION get_position_defense_rankings(TEXT, TEXT, TEXT) TO service_role;

-- ============================================================
-- Example Usage
-- ============================================================
-- 
-- 1. Get Lakers defense details vs Point Guards:
--    SELECT * FROM get_team_defense_details(1610612747, 'PG');
--
-- 2. Get Lakers defense vs ALL positions:
--    SELECT * FROM get_team_defense_all_positions(1610612747);
--
-- 3. Get league-wide PG defense rankings (for points):
--    SELECT * FROM get_position_defense_rankings('PG', 'player_points');
--
-- 4. Get league-wide Center defense rankings (for rebounds):
--    SELECT * FROM get_position_defense_rankings('C', 'player_rebounds');
--
-- ============================================================

select * from get_team_defense_all_positions(1610612747);