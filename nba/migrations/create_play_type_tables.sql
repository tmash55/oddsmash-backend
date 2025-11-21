-- Migration: Create Play Type Analysis Tables
-- Run this migration to add play type tracking for players and team defense

-- ============================================================================
-- Table 1: Player Offensive Play Types
-- ============================================================================
CREATE TABLE IF NOT EXISTS nba_player_play_types (
    id SERIAL PRIMARY KEY,
    player_id BIGINT NOT NULL,
    season VARCHAR(10) NOT NULL DEFAULT '2025-26',
    play_type VARCHAR(30) NOT NULL,
    
    -- Stats
    games_played INT,
    possessions INT,
    points NUMERIC(8,2),
    points_per_game NUMERIC(6,2),
    pct_of_total NUMERIC(5,2),
    ppp NUMERIC(5,3),
    fg_pct NUMERIC(5,3),
    efg_pct NUMERIC(5,3),
    percentile NUMERIC(5,3),
    
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    
    UNIQUE(player_id, season, play_type)
);

CREATE INDEX IF NOT EXISTS idx_player_play_types_player ON nba_player_play_types(player_id);
CREATE INDEX IF NOT EXISTS idx_player_play_types_season ON nba_player_play_types(season);
CREATE INDEX IF NOT EXISTS idx_player_play_types_play_type ON nba_player_play_types(play_type);

COMMENT ON TABLE nba_player_play_types IS 'Synergy play type offensive stats for NBA players';
COMMENT ON COLUMN nba_player_play_types.play_type IS 'PRBallHandler, PRRollman, Isolation, Transition, Postup, Spotup, Handoff, Cut, OffScreen, Putbacks, Misc, FreeThrows';
COMMENT ON COLUMN nba_player_play_types.ppp IS 'Points per possession';
COMMENT ON COLUMN nba_player_play_types.pct_of_total IS 'Percentage of players total points from this play type';

-- ============================================================================
-- Table 2: Team Defensive Play Types
-- ============================================================================
CREATE TABLE IF NOT EXISTS nba_team_defense_play_types (
    id SERIAL PRIMARY KEY,
    team_id BIGINT NOT NULL,
    season VARCHAR(10) NOT NULL DEFAULT '2025-26',
    play_type VARCHAR(30) NOT NULL,
    
    -- Stats
    games_played INT,
    possessions INT,
    points_allowed NUMERIC(8,2),
    ppp_allowed NUMERIC(5,3),
    fg_pct_allowed NUMERIC(5,3),
    efg_pct_allowed NUMERIC(5,3),
    percentile NUMERIC(5,3),
    
    -- Rankings (1-30, where 1 = best defense at stopping this play type)
    ppp_rank INT,
    
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    
    UNIQUE(team_id, season, play_type)
);

CREATE INDEX IF NOT EXISTS idx_team_defense_play_types_team ON nba_team_defense_play_types(team_id);
CREATE INDEX IF NOT EXISTS idx_team_defense_play_types_season ON nba_team_defense_play_types(season);
CREATE INDEX IF NOT EXISTS idx_team_defense_play_types_play_type ON nba_team_defense_play_types(play_type);

COMMENT ON TABLE nba_team_defense_play_types IS 'Synergy play type defensive stats for NBA teams';
COMMENT ON COLUMN nba_team_defense_play_types.ppp_rank IS '1 = best defense (lowest PPP allowed), 30 = worst defense';

-- ============================================================================
-- Table 3: Team FTA Defense (for Free Throws ranking)
-- ============================================================================
CREATE TABLE IF NOT EXISTS nba_team_fta_defense (
    id SERIAL PRIMARY KEY,
    team_id BIGINT NOT NULL,
    season VARCHAR(10) NOT NULL DEFAULT '2025-26',
    
    games_played INT,
    fta_allowed INT,
    fta_per_game NUMERIC(5,2),
    
    -- Rank (1 = most FTA allowed = worst at preventing fouls, 30 = best)
    fta_rank INT,
    
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    
    UNIQUE(team_id, season)
);

CREATE INDEX IF NOT EXISTS idx_team_fta_defense_team ON nba_team_fta_defense(team_id);
CREATE INDEX IF NOT EXISTS idx_team_fta_defense_season ON nba_team_fta_defense(season);

COMMENT ON TABLE nba_team_fta_defense IS 'Team free throw attempts allowed - used for Free Throws defense ranking';
COMMENT ON COLUMN nba_team_fta_defense.fta_rank IS '1 = most FTA allowed (favorable for opponent), 30 = fewest FTA allowed';

-- ============================================================================
-- Verification
-- ============================================================================
-- After running, verify with:
-- SELECT table_name FROM information_schema.tables WHERE table_name LIKE 'nba_%play_type%' OR table_name = 'nba_team_fta_defense';

