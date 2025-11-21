-- ============================================================
-- Update nba_injury_status enum to include all NBA statuses
-- ============================================================
-- 
-- The NBA uses these injury statuses:
--   - Out
--   - Questionable
--   - Doubtful
--   - Probable
--   - Available (playing through injury)
-- ============================================================

-- First, check current enum values (for reference)
-- SELECT enum_range(NULL::nba_injury_status);

-- Add missing values to the enum
-- Note: PostgreSQL doesn't allow removing enum values, only adding

DO $$ 
BEGIN
    -- Add 'Questionable' if it doesn't exist
    IF NOT EXISTS (SELECT 1 FROM pg_enum WHERE enumlabel = 'Questionable' AND enumtypid = 'nba_injury_status'::regtype) THEN
        ALTER TYPE nba_injury_status ADD VALUE 'Questionable';
    END IF;
END $$;

DO $$ 
BEGIN
    -- Add 'Probable' if it doesn't exist
    IF NOT EXISTS (SELECT 1 FROM pg_enum WHERE enumlabel = 'Probable' AND enumtypid = 'nba_injury_status'::regtype) THEN
        ALTER TYPE nba_injury_status ADD VALUE 'Probable';
    END IF;
END $$;

DO $$ 
BEGIN
    -- Add 'Doubtful' if it doesn't exist
    IF NOT EXISTS (SELECT 1 FROM pg_enum WHERE enumlabel = 'Doubtful' AND enumtypid = 'nba_injury_status'::regtype) THEN
        ALTER TYPE nba_injury_status ADD VALUE 'Doubtful';
    END IF;
END $$;

DO $$ 
BEGIN
    -- Add 'Available' if it doesn't exist
    IF NOT EXISTS (SELECT 1 FROM pg_enum WHERE enumlabel = 'Available' AND enumtypid = 'nba_injury_status'::regtype) THEN
        ALTER TYPE nba_injury_status ADD VALUE 'Available';
    END IF;
END $$;

-- Verify the enum now has all values
-- SELECT enum_range(NULL::nba_injury_status);







