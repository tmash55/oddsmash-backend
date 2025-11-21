-- Migration: Create shot zone tables for player shooting and team defense data
-- Run this migration before running the sync_shot_zones.py script

-- ============================================================================
-- Table 1: nba_player_shot_zones
-- Stores player shooting breakdown by court zone
-- ============================================================================

CREATE TABLE IF NOT EXISTS nba_player_shot_zones (
    id SERIAL PRIMARY KEY,
    player_id BIGINT NOT NULL REFERENCES nba_players_hr(nba_player_id),
    season VARCHAR(10) NOT NULL DEFAULT '2025-26',
    zone VARCHAR(30) NOT NULL,  -- 'Restricted Area', 'Above the Break 3', etc.
    
    -- Shooting stats
    fgm INT,                    -- Field goals made
    fga INT,                    -- Field goals attempted  
    fg_pct NUMERIC(5,3),        -- Field goal percentage (0.000 - 1.000)
    
    -- Scoring breakdown
    points INT,                 -- Points scored from this zone (FGM * 2 or 3)
    pct_of_total NUMERIC(5,2),  -- Percentage of player's total points from this zone
    
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    
    UNIQUE(player_id, season, zone)
);

-- Indexes for common queries
CREATE INDEX IF NOT EXISTS idx_player_shot_zones_player ON nba_player_shot_zones(player_id);
CREATE INDEX IF NOT EXISTS idx_player_shot_zones_season ON nba_player_shot_zones(season);
CREATE INDEX IF NOT EXISTS idx_player_shot_zones_zone ON nba_player_shot_zones(zone);

-- ============================================================================
-- Table 2: nba_team_defense_shot_zones  
-- Stores what opponents shoot AGAINST each team by zone (defensive view)
-- ============================================================================

CREATE TABLE IF NOT EXISTS nba_team_defense_shot_zones (
    id SERIAL PRIMARY KEY,
    team_id BIGINT NOT NULL,
    season VARCHAR(10) NOT NULL DEFAULT '2025-26',
    zone VARCHAR(30) NOT NULL,
    
    -- Opponent shooting stats (what opponents shoot against this team)
    opp_fgm INT,                -- Opponent field goals made
    opp_fga INT,                -- Opponent field goals attempted
    opp_fg_pct NUMERIC(5,3),    -- Opponent FG% allowed (0.000 - 1.000)
    
    -- Defensive ranking
    rank INT,                   -- 1-30: Rank 1 = best defense (lowest FG% allowed)
    
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    
    UNIQUE(team_id, season, zone)
);

-- Indexes for common queries
CREATE INDEX IF NOT EXISTS idx_team_defense_shot_zones_team ON nba_team_defense_shot_zones(team_id);
CREATE INDEX IF NOT EXISTS idx_team_defense_shot_zones_season ON nba_team_defense_shot_zones(season);
CREATE INDEX IF NOT EXISTS idx_team_defense_shot_zones_zone ON nba_team_defense_shot_zones(zone);

-- ============================================================================
-- Comments for documentation
-- ============================================================================

COMMENT ON TABLE nba_player_shot_zones IS 'Player shooting stats broken down by court zone (Restricted Area, Mid-Range, Corner 3, etc.)';
COMMENT ON TABLE nba_team_defense_shot_zones IS 'Team defensive stats by zone - what opponents shoot AGAINST each team';

COMMENT ON COLUMN nba_team_defense_shot_zones.rank IS 'Defensive rank 1-30. Rank 1 = best defense (allows lowest FG%). Rank 30 = worst defense.';
COMMENT ON COLUMN nba_player_shot_zones.pct_of_total IS 'What percentage of this player total points come from this zone';

