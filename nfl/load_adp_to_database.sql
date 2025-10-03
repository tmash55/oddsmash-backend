-- SQL script to load ADP data into the adp_values table
-- Run this after the CSV with player_ids has been generated

-- First, create a temporary table to load the CSV data
CREATE TEMP TABLE temp_adp_import (
    full_name TEXT,
    overall_rank INT,
    position_rank INT,
    position TEXT,
    team TEXT,
    platform_id INT,
    season INT,
    source_url TEXT,
    note TEXT,
    player_id TEXT,
    matched_name TEXT,
    match_confidence FLOAT
);

-- Instructions for loading CSV data:
-- 1. Use your database client's CSV import feature
-- 2. Or use COPY command (PostgreSQL):
-- \COPY temp_adp_import FROM 'sleeper_adp_db_ready_YYYYMMDD_HHMMSS_with_player_ids.csv' WITH CSV HEADER;

-- Insert data into the main adp_values table
-- Only insert records where we have a confident match (>= 0.8)
INSERT INTO adp_values (
    player_id,
    platform_id,
    overall_rank,
    position_rank,
    season,
    source_url,
    note
)
SELECT 
    t.player_id,
    t.platform_id,
    t.overall_rank,
    t.position_rank,
    t.season,
    t.source_url,
    t.note || ' (Match confidence: ' || t.match_confidence || ')'
FROM temp_adp_import t
WHERE t.player_id IS NOT NULL 
  AND t.player_id != ''
  AND t.match_confidence >= 0.8
ON CONFLICT (player_id, platform_id, season) 
DO UPDATE SET
    overall_rank = EXCLUDED.overall_rank,
    position_rank = EXCLUDED.position_rank,
    source_url = EXCLUDED.source_url,
    note = EXCLUDED.note,
    updated_at = NOW();

-- Show import results
SELECT 
    'Total records imported' as description,
    COUNT(*) as count
FROM adp_values 
WHERE platform_id = 3 AND season = 2025
UNION ALL
SELECT 
    'Records with high confidence (>=0.9)' as description,
    COUNT(*)
FROM temp_adp_import 
WHERE match_confidence >= 0.9
UNION ALL
SELECT 
    'Records with medium confidence (0.8-0.89)' as description,
    COUNT(*)
FROM temp_adp_import 
WHERE match_confidence >= 0.8 AND match_confidence < 0.9
UNION ALL
SELECT 
    'Records skipped (low confidence <0.8)' as description,
    COUNT(*)
FROM temp_adp_import 
WHERE match_confidence < 0.8 OR player_id IS NULL OR player_id = '';

-- Show sample of imported data
SELECT 
    nfl.full_name as player_name,
    nfl.position,
    nfl.team,
    adp.overall_rank,
    adp.position_rank,
    adp.note
FROM adp_values adp
JOIN nfl_players nfl ON adp.player_id = nfl.player_id
WHERE adp.platform_id = 3 
  AND adp.season = 2025
ORDER BY adp.overall_rank
LIMIT 10;

-- Show players that might need manual review (lower confidence matches)
SELECT 
    full_name as scraped_name,
    matched_name as db_name,
    position,
    team,
    match_confidence,
    'REVIEW: Low confidence match' as status
FROM temp_adp_import
WHERE match_confidence < 0.8 AND match_confidence > 0
ORDER BY match_confidence DESC;

-- Cleanup
DROP TABLE temp_adp_import;