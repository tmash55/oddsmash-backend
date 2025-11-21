-- Test the updated get_positional_matchup_stats function
-- This should now include team_abbr in the recent_games array

-- Example 1: Get stats for guards against the Pistons
SELECT get_positional_matchup_stats(
    1610612765,  -- Pistons team_id
    'G',         -- Guards
    '2025-26',   -- Season
    10           -- Last 10 games
);

-- Example 2: Get stats for forwards against the Lakers
SELECT get_positional_matchup_stats(
    1610612747,  -- Lakers team_id
    'F',         -- Forwards
    '2025-26',
    15
);

-- Example 3: Get stats for centers against the Warriors
SELECT get_positional_matchup_stats(
    1610612744,  -- Warriors team_id
    'C',         -- Centers
    '2025-26',
    20
);

-- The output should now include team_abbr in each recent_games entry:
-- {
--   "player_count": 14,
--   "total_games": 16,
--   "avg_stat": 13.6,
--   "min_stat": 0,
--   "max_stat": 37,
--   "avg_points": 13.6,
--   "avg_rebounds": 3.7,
--   "avg_assists": 3.9,
--   "recent_games": [
--     {
--       "player_name": "Luka Dončić",
--       "team_abbr": "DAL",           <-- NEW FIELD
--       "date": "2025-11-23",
--       "stat": 33,
--       "pts": 33,
--       "reb": 11,
--       "ast": 8,
--       "minutes": 40.17
--     },
--     ...
--   ]
-- }









