-- Migration: Add is_starter column to nba_player_box_scores
-- This indicates whether a player started the game (true) or came off the bench (false)
-- 
-- The NBA API BoxScoreTraditionalV3 returns a "starterBench" field with values "Starter" or "Bench"
-- We derive is_starter as a boolean from this field
--
-- Usage:
--   psql -h your-host -d your-db -U your-user -f add_is_starter_column.sql
--   OR run in Supabase SQL editor

-- Add is_starter column
ALTER TABLE nba_player_box_scores 
ADD COLUMN IF NOT EXISTS is_starter BOOLEAN;

-- Add comment explaining the column
COMMENT ON COLUMN nba_player_box_scores.is_starter IS 
'Whether the player started the game. True = starter, False = bench. Derived from NBA API starterBench field.';

-- Create index for filtering by starters (useful for starter-only analysis)
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_box_scores_is_starter 
ON nba_player_box_scores(is_starter) 
WHERE is_starter = true;

-- Create composite index for common query: get starters for a specific game
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_box_scores_game_starter 
ON nba_player_box_scores(game_id, is_starter) 
WHERE is_starter = true;

-- Verify the column was added
SELECT column_name, data_type, is_nullable 
FROM information_schema.columns 
WHERE table_name = 'nba_player_box_scores' 
AND column_name = 'is_starter';
