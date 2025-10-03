-- Create table for Sleeper NFL Players data (Supabase/PostgreSQL version)
-- Based on Sleeper API structure with player_id as primary key

CREATE TABLE sleeper_players (
    -- Primary Key
    player_id VARCHAR(20) PRIMARY KEY,
    
    -- Basic Player Information
    first_name VARCHAR(50),
    last_name VARCHAR(50),
    full_name VARCHAR(100),
    position VARCHAR(10),
    number NUMERIC(3,0),
    
    -- Team Information
    team VARCHAR(10),
    team_abbr VARCHAR(10),
    team_changed_at BIGINT,
    
    -- Physical Attributes
    height INTEGER,
    weight INTEGER,
    age NUMERIC(4,1),
    
    -- Birth Information
    birth_date DATE,
    birth_city VARCHAR(100),
    birth_state VARCHAR(50),
    birth_country VARCHAR(50),
    
    -- Education
    college VARCHAR(100),
    high_school VARCHAR(100),
    
    -- Career Information
    years_exp NUMERIC(3,1),
    status VARCHAR(20),
    active BOOLEAN,
    sport VARCHAR(10) DEFAULT 'nfl',
    
    -- Search Fields
    search_first_name VARCHAR(50),
    search_last_name VARCHAR(50),
    search_full_name VARCHAR(100),
    search_rank NUMERIC(8,1),
    
    -- Fantasy Information
    fantasy_positions JSONB, -- JSON array like ['WR']
    fantasy_data_id INTEGER,
    
    -- Depth Chart Information
    depth_chart_position VARCHAR(10),
    depth_chart_order NUMERIC(3,1),
    
    -- Injury Information
    injury_status VARCHAR(50),
    injury_start_date DATE,
    injury_body_part VARCHAR(50),
    injury_notes TEXT,
    practice_participation VARCHAR(50),
    practice_description TEXT,
    
    -- External IDs and References
    api_player_id VARCHAR(20),
    swish_id NUMERIC(15,1),
    sportradar_id VARCHAR(50),
    rotowire_id NUMERIC(10,1),
    rotoworld_id INTEGER,
    espn_id VARCHAR(50),
    yahoo_id VARCHAR(50),
    gsis_id VARCHAR(50),
    opta_id VARCHAR(50),
    pandascore_id VARCHAR(50),
    oddsjam_id VARCHAR(50),
    stats_id VARCHAR(50),
    
    -- Additional Data
    hashtag VARCHAR(100),
    metadata JSONB, -- JSON object
    competitions JSONB, -- JSON array
    news_updated BIGINT,
    
    -- Timestamps
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Create function for updating the updated_at timestamp
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Create trigger to automatically update updated_at
CREATE TRIGGER update_sleeper_players_updated_at
    BEFORE UPDATE ON sleeper_players
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

-- Create indexes for commonly queried fields
CREATE INDEX idx_sleeper_players_team ON sleeper_players(team);
CREATE INDEX idx_sleeper_players_position ON sleeper_players(position);
CREATE INDEX idx_sleeper_players_status ON sleeper_players(status);
CREATE INDEX idx_sleeper_players_active ON sleeper_players(active);
CREATE INDEX idx_sleeper_players_last_name ON sleeper_players(last_name);
CREATE INDEX idx_sleeper_players_search_rank ON sleeper_players(search_rank);

-- Create composite indexes for common query patterns
CREATE INDEX idx_sleeper_players_team_position ON sleeper_players(team, position);
CREATE INDEX idx_sleeper_players_active_status ON sleeper_players(active, status);

-- Create GIN indexes for JSONB fields (for efficient JSON queries)
CREATE INDEX idx_sleeper_players_fantasy_positions ON sleeper_players USING GIN (fantasy_positions);
CREATE INDEX idx_sleeper_players_metadata ON sleeper_players USING GIN (metadata);
CREATE INDEX idx_sleeper_players_competitions ON sleeper_players USING GIN (competitions);

-- Enable Row Level Security (RLS) - optional, remove if not needed
-- ALTER TABLE sleeper_players ENABLE ROW LEVEL SECURITY;

-- Create a policy for authenticated users (optional)
-- CREATE POLICY "Allow authenticated read access" ON sleeper_players
--     FOR SELECT USING (auth.role() = 'authenticated');

-- Grant access to authenticated users (adjust as needed for your use case)
GRANT ALL ON sleeper_players TO authenticated;
GRANT ALL ON sleeper_players TO service_role;