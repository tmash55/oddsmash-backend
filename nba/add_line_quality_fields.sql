-- Add line quality metrics to nba_hit_rate_profiles
-- These help filter out "trap lines" with extreme juice

ALTER TABLE nba_hit_rate_profiles
ADD COLUMN over_price text,           -- e.g., "-150", "+120"
ADD COLUMN under_price text,          -- e.g., "+130", "-140"
ADD COLUMN line_quality text,         -- 'sharp', 'soft', 'trap'
ADD COLUMN book_count integer;        -- Number of books offering this line

-- Add comments
COMMENT ON COLUMN nba_hit_rate_profiles.over_price IS 'Best over price from odds (e.g., "-150")';
COMMENT ON COLUMN nba_hit_rate_profiles.under_price IS 'Best under price from odds (e.g., "+130")';
COMMENT ON COLUMN nba_hit_rate_profiles.line_quality IS 'sharp = competitive odds, soft = high juice, trap = extreme juice';
COMMENT ON COLUMN nba_hit_rate_profiles.book_count IS 'Number of sportsbooks offering this line (more = better consensus)';

-- Index for filtering by line quality
CREATE INDEX idx_hit_rate_line_quality ON nba_hit_rate_profiles (line_quality) WHERE line_quality = 'sharp';

-- Index for filtering by book count
CREATE INDEX idx_hit_rate_book_count ON nba_hit_rate_profiles (book_count) WHERE book_count >= 2;









