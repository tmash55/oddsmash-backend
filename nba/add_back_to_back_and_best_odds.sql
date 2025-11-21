-- Add back-to-back and odds decimal fields to nba_hit_rate_profiles

-- 1. Back-to-back game indicator
ALTER TABLE nba_hit_rate_profiles
ADD COLUMN is_back_to_back boolean DEFAULT false;

COMMENT ON COLUMN nba_hit_rate_profiles.is_back_to_back IS 'True if player played the day before (back-to-back games)';

-- 2. Decimal odds for both sides (for easy filtering/sorting)
-- Note: over_price and under_price already exist from add_line_quality_fields.sql
ALTER TABLE nba_hit_rate_profiles
ADD COLUMN over_price_decimal numeric,   -- Decimal version of over_price (e.g., 1.67 for -150)
ADD COLUMN under_price_decimal numeric;  -- Decimal version of under_price (e.g., 2.30 for +130)

COMMENT ON COLUMN nba_hit_rate_profiles.over_price_decimal IS 'Over price in decimal format for sorting (higher = better odds)';
COMMENT ON COLUMN nba_hit_rate_profiles.under_price_decimal IS 'Under price in decimal format for sorting (higher = better odds)';

-- Indexes for filtering/sorting
CREATE INDEX idx_hit_rate_back_to_back ON nba_hit_rate_profiles (is_back_to_back) WHERE is_back_to_back = true;
CREATE INDEX idx_hit_rate_over_decimal ON nba_hit_rate_profiles (over_price_decimal) WHERE over_price_decimal IS NOT NULL;
CREATE INDEX idx_hit_rate_under_decimal ON nba_hit_rate_profiles (under_price_decimal) WHERE under_price_decimal IS NOT NULL;
