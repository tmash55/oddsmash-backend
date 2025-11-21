-- Migration: Add sel_key column for Props Discovery
-- This column stores the stable selection key (player_id:side:line) for Redis lookups
-- 
-- Run this AFTER the nba_hit_rate_profiles_v2 table exists
-- 
-- Usage:
--   psql -h your-host -d your-db -U your-user -f add_sel_key_column.sql

-- Add sel_key column to nba_hit_rate_profiles_v2
ALTER TABLE nba_hit_rate_profiles_v2 
ADD COLUMN IF NOT EXISTS sel_key TEXT;

-- Add comment explaining the column
COMMENT ON COLUMN nba_hit_rate_profiles_v2.sel_key IS 
'Stable selection key for Redis lookups. Format: player_id:side:line (e.g., 885f7e22-26ab-5276-8277-684fe7836b:over:15.5). Used to fetch bestodds and oddsidx from Redis.';

-- Create index for fast lookup by sel_key
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_hitrate_sel_key 
ON nba_hit_rate_profiles_v2(sel_key) 
WHERE sel_key IS NOT NULL;

-- Create composite index for event_id + sel_key (common query pattern)
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_hitrate_event_sel_key 
ON nba_hit_rate_profiles_v2(event_id, sel_key) 
WHERE sel_key IS NOT NULL;

-- Verify the column was added
SELECT column_name, data_type, is_nullable 
FROM information_schema.columns 
WHERE table_name = 'nba_hit_rate_profiles_v2' 
AND column_name = 'sel_key';
