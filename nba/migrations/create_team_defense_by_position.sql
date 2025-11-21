-- ============================================================
-- Create nba_team_defense_by_position table
-- ============================================================
-- 
-- Stores pre-calculated defensive stats for each team by position.
-- Updated daily by the team defense ingestor.
--
-- Flow: games → box_scores → team_defense_by_position → hit_rate_profiles
-- ============================================================

-- Create the table
CREATE TABLE IF NOT EXISTS nba_team_defense_by_position (
    id SERIAL PRIMARY KEY,
    
    -- Team info
    team_id INTEGER NOT NULL,
    team_abbr TEXT NOT NULL,
    team_name TEXT,
    
    -- Position (PG, SG, SF, PF, C)
    position TEXT NOT NULL,
    
    -- Season
    season TEXT NOT NULL DEFAULT '2025-26',
    
    -- Sample size
    games INTEGER NOT NULL DEFAULT 0,
    
    -- ===================
    -- SCORING STATS
    -- ===================
    pts_avg NUMERIC(5,1),
    pts_rank INTEGER,  -- 1 = allows most, 30 = allows least
    
    -- ===================
    -- SHOOTING STATS
    -- ===================
    fgm_avg NUMERIC(5,1),
    fga_avg NUMERIC(5,1),
    fg_pct NUMERIC(5,3),  -- e.g., 0.485
    
    fg3m_avg NUMERIC(5,1),
    fg3a_avg NUMERIC(5,1),
    fg3_pct NUMERIC(5,3),
    
    ftm_avg NUMERIC(5,1),
    fta_avg NUMERIC(5,1),
    ft_pct NUMERIC(5,3),
    
    -- ===================
    -- REBOUND STATS
    -- ===================
    oreb_avg NUMERIC(5,1),
    dreb_avg NUMERIC(5,1),
    reb_avg NUMERIC(5,1),
    reb_rank INTEGER,
    
    -- ===================
    -- PLAYMAKING & OTHER
    -- ===================
    ast_avg NUMERIC(5,1),
    ast_rank INTEGER,
    
    stl_avg NUMERIC(5,1),
    blk_avg NUMERIC(5,1),
    tov_avg NUMERIC(5,1),
    
    -- ===================
    -- COMBO STATS
    -- ===================
    pra_avg NUMERIC(5,1),  -- Points + Rebounds + Assists
    pra_rank INTEGER,
    
    pr_avg NUMERIC(5,1),   -- Points + Rebounds
    pa_avg NUMERIC(5,1),   -- Points + Assists
    ra_avg NUMERIC(5,1),   -- Rebounds + Assists
    bs_avg NUMERIC(5,1),   -- Blocks + Steals
    
    dd2_total INTEGER,     -- Total double-doubles allowed
    dd2_pct NUMERIC(5,3),  -- DD% (dd2_total / games)
    
    -- ===================
    -- LAST 5 GAMES (RECENT TREND)
    -- ===================
    l5_pts_avg NUMERIC(5,1),
    l5_reb_avg NUMERIC(5,1),
    l5_ast_avg NUMERIC(5,1),
    l5_pra_avg NUMERIC(5,1),
    l5_fg3m_avg NUMERIC(5,1),
    
    -- ===================
    -- MINUTES & ADVANCED
    -- ===================
    minutes_avg NUMERIC(5,1),
    
    -- Usage and efficiency (calculated if possible)
    -- These may be NULL if not enough data
    usage_pct NUMERIC(5,1),
    off_rating NUMERIC(5,1),
    def_rating NUMERIC(5,1),
    
    -- ===================
    -- MIN/MAX FOR CONTEXT
    -- ===================
    pts_min INTEGER,
    pts_max INTEGER,
    reb_min INTEGER,
    reb_max INTEGER,
    ast_min INTEGER,
    ast_max INTEGER,
    
    -- ===================
    -- METADATA
    -- ===================
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    
    -- Unique constraint
    CONSTRAINT unique_team_position_season UNIQUE (team_id, position, season)
);

-- ============================================================
-- INDEXES
-- ============================================================

-- Fast lookups by team
CREATE INDEX IF NOT EXISTS idx_team_defense_team_id 
    ON nba_team_defense_by_position(team_id);

-- Fast lookups by position
CREATE INDEX IF NOT EXISTS idx_team_defense_position 
    ON nba_team_defense_by_position(position);

-- Fast lookups by season
CREATE INDEX IF NOT EXISTS idx_team_defense_season 
    ON nba_team_defense_by_position(season);

-- Composite for common queries
CREATE INDEX IF NOT EXISTS idx_team_defense_team_pos_season 
    ON nba_team_defense_by_position(team_id, position, season);

-- Ranking queries
CREATE INDEX IF NOT EXISTS idx_team_defense_pts_rank 
    ON nba_team_defense_by_position(position, pts_rank);

CREATE INDEX IF NOT EXISTS idx_team_defense_pra_rank 
    ON nba_team_defense_by_position(position, pra_rank);

-- ============================================================
-- COMMENTS
-- ============================================================

COMMENT ON TABLE nba_team_defense_by_position IS 
'Pre-calculated defensive stats for each team by position. Updated daily.';

COMMENT ON COLUMN nba_team_defense_by_position.pts_rank IS 
'Rank 1 = allows most points, 30 = allows least (best defense)';

COMMENT ON COLUMN nba_team_defense_by_position.dd2_pct IS 
'Percentage of games where the position recorded a double-double';

COMMENT ON COLUMN nba_team_defense_by_position.games IS 
'Number of games used to calculate these stats';

-- ============================================================
-- RLS (Row Level Security) - Optional
-- ============================================================

-- Enable RLS
ALTER TABLE nba_team_defense_by_position ENABLE ROW LEVEL SECURITY;

-- Allow read access to everyone
CREATE POLICY "Allow public read access" 
    ON nba_team_defense_by_position 
    FOR SELECT 
    USING (true);

-- Allow service role to do everything
CREATE POLICY "Allow service role full access" 
    ON nba_team_defense_by_position 
    FOR ALL 
    USING (auth.role() = 'service_role');

