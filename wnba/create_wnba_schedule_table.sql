CREATE TABLE IF NOT EXISTS wnba_schedule (
    gid INTEGER PRIMARY KEY,  -- game ID (e.g., 1012500013)
    gcode TEXT,              -- game code (e.g., 20250502/DALLVA)
    gdte DATE NOT NULL,      -- game date (e.g., 2025-05-02)
    htm TIMESTAMP,           -- home team time
    vtm TIMESTAMP,           -- visiting team time
    etm TIMESTAMP,           -- eastern time
    utctm TIME,             -- UTC time
    arena_name TEXT,         -- an: arena name
    arena_city TEXT,         -- ac: arena city
    arena_state CHAR(2),     -- as: arena state
    status_id INTEGER,       -- st: status (1: scheduled, 2: in progress, 3: final)
    status_text TEXT,        -- stt: status text
    
    -- Home Team Info
    home_team_id INTEGER,    -- h.tid: team ID
    home_team_city TEXT,     -- h.tc: team city
    home_team_name TEXT,     -- h.tn: team name
    home_team_abbrev TEXT,   -- h.ta: team abbreviation
    home_team_score INTEGER, -- h.s: score
    home_team_record TEXT,   -- h.re: record (e.g., "1-0")
    
    -- Visiting Team Info
    visitor_team_id INTEGER, -- v.tid: team ID
    visitor_team_city TEXT,  -- v.tc: team city
    visitor_team_name TEXT,  -- v.tn: team name
    visitor_team_abbrev TEXT,-- v.ta: team abbreviation
    visitor_team_score INTEGER, -- v.s: score
    visitor_team_record TEXT,-- v.re: record (e.g., "0-1")
    
    -- Additional Info
    is_completed BOOLEAN DEFAULT FALSE,
    game_log_created BOOLEAN DEFAULT FALSE,
    game_log_created_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Create index on commonly queried fields
CREATE INDEX idx_wnba_schedule_game_date ON wnba_schedule(gdte);
CREATE INDEX idx_wnba_schedule_teams ON wnba_schedule(home_team_id, visitor_team_id);
CREATE INDEX idx_wnba_schedule_game_log ON wnba_schedule(is_completed, game_log_created, gdte);

-- Add comment to table
COMMENT ON TABLE wnba_schedule IS 'WNBA game schedule from NBA Stats API including detailed game information';

-- Sample insert statement for reference
/*
INSERT INTO wnba_schedule (
    gid,
    gcode,
    gdte,
    htm,
    vtm,
    etm,
    utctm,
    arena_name,
    arena_city,
    arena_state,
    status_id,
    status_text,
    home_team_id,
    home_team_city,
    home_team_name,
    home_team_abbrev,
    home_team_score,
    home_team_record,
    visitor_team_id,
    visitor_team_city,
    visitor_team_name,
    visitor_team_abbrev,
    visitor_team_score,
    visitor_team_record
) VALUES (
    1012500013,
    '20250502/DALLVA',
    '2025-05-02',
    '2025-05-02T16:00:00',
    '2025-05-02T18:00:00',
    '2025-05-02T19:00:00',
    '23:00',
    'Purcell Pavilion at Joyce Center',
    'Notre Dame',
    'IN',
    3,
    'Final',
    1611661319,
    'Las Vegas',
    'Aces',
    'LVA',
    112,
    '1-0',
    1611661321,
    'Dallas',
    'Wings',
    'DAL',
    78,
    '0-1'
);
*/ 