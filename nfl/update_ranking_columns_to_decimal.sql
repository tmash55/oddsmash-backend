-- SQL Migration: Update ranking columns to support decimal precision
-- This allows for more precise consensus calculations (e.g., 15.3 instead of 15)

-- Update overall_rank column to DECIMAL(6,2)
-- Allows values like 999.99 (max 999 with 2 decimal places)
ALTER TABLE adp_values 
ALTER COLUMN overall_rank TYPE DECIMAL(6,2);

-- Update position_rank column to DECIMAL(5,2) 
-- Allows values like 99.99 (max 99 with 2 decimal places)
ALTER TABLE adp_values 
ALTER COLUMN position_rank TYPE DECIMAL(5,2);

-- Verify the changes
SELECT 
    column_name, 
    data_type, 
    numeric_precision, 
    numeric_scale
FROM information_schema.columns 
WHERE table_name = 'adp_values' 
  AND column_name IN ('overall_rank', 'position_rank')
ORDER BY column_name;

-- Test the new precision with a sample update
-- (This is just for verification - remove if not needed)
/*
UPDATE adp_values 
SET overall_rank = 15.33, position_rank = 7.67
WHERE id = (SELECT id FROM adp_values LIMIT 1);

-- Check the result
SELECT overall_rank, position_rank 
FROM adp_values 
WHERE overall_rank = 15.33 
LIMIT 1;
*/

-- Performance note: DECIMAL columns are stored efficiently in PostgreSQL
-- and this change should not impact query performance significantly

COMMENT ON COLUMN adp_values.overall_rank IS 'Overall ranking with decimal precision for consensus calculations';
COMMENT ON COLUMN adp_values.position_rank IS 'Position ranking with decimal precision for consensus calculations';