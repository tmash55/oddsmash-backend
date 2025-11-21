-- ============================================================
-- RPC: Get Correlation Hit Rates for Multiple Lines
-- ============================================================
-- When anchor player hits their prop, check hit rates against
-- ACTUAL betting lines (from Redis) for teammates.
--
-- Frontend Flow:
--   1. Get teammate's current lines from Redis (props:nba:hitrate)
--   2. Pass lines to this RPC
--   3. Display hit rates for each line
--
-- Usage:
--   SELECT * FROM get_correlation_multi_lines(
--     2544, 'player_assists', 6.5,  -- Anchor: LeBron 6.5+ assists
--     203076,                       -- Teammate: AD
--     ARRAY[
--       ROW('player_points', 24.5),
--       ROW('player_rebounds', 10.5),
--       ROW('player_assists', 3.5),
--       ROW('player_points_rebounds_assists', 38.5)
--     ]::prop_line[],
--     20  -- Last 20 games
--   );
-- ============================================================

-- Create type for prop lines if not exists
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'prop_line') THEN
        CREATE TYPE prop_line AS (
            market TEXT,
            line NUMERIC
        );
    END IF;
END $$;

DROP FUNCTION IF EXISTS get_correlation_multi_lines(BIGINT, TEXT, NUMERIC, BIGINT, prop_line[], INTEGER, TEXT);

CREATE OR REPLACE FUNCTION get_correlation_multi_lines(
    p_anchor_player_id BIGINT,
    p_anchor_market TEXT,
    p_anchor_line NUMERIC,
    p_teammate_player_id BIGINT,
    p_lines prop_line[],
    p_last_n_games INTEGER DEFAULT NULL,
    p_season TEXT DEFAULT '2025-26'
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_result JSONB;
    v_anchor_name TEXT;
    v_anchor_team_id INTEGER;
    v_teammate_name TEXT;
    v_teammate_position TEXT;
BEGIN
    -- Get player info
    SELECT name, team_id INTO v_anchor_name, v_anchor_team_id 
    FROM nba_players_hr WHERE nba_player_id = p_anchor_player_id;
    
    SELECT name, COALESCE(depth_chart_pos::TEXT, position::TEXT) 
    INTO v_teammate_name, v_teammate_position
    FROM nba_players_hr WHERE nba_player_id = p_teammate_player_id;

    WITH 
    -- Get anchor player's games
    anchor_games AS (
        SELECT 
            bs.game_id,
            bs.game_date,
            CASE p_anchor_market
                WHEN 'player_points' THEN bs.pts
                WHEN 'player_rebounds' THEN bs.reb
                WHEN 'player_assists' THEN bs.ast
                WHEN 'player_threes_made' THEN bs.fg3m
                WHEN 'player_steals' THEN bs.stl
                WHEN 'player_blocks' THEN bs.blk
                WHEN 'player_turnovers' THEN bs.tov
                WHEN 'player_points_rebounds_assists' THEN (bs.pts + bs.reb + bs.ast)
                WHEN 'player_points_rebounds' THEN (bs.pts + bs.reb)
                WHEN 'player_points_assists' THEN (bs.pts + bs.ast)
                WHEN 'player_rebounds_assists' THEN (bs.reb + bs.ast)
                WHEN 'player_blocks_steals' THEN (bs.blk + bs.stl)
                ELSE bs.pts
            END AS anchor_stat,
            ROW_NUMBER() OVER (ORDER BY bs.game_date DESC) as game_num
        FROM nba_player_box_scores bs
        WHERE bs.player_id = p_anchor_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 0
    ),
    anchor_filtered AS (
        SELECT *,
               anchor_stat >= p_anchor_line as anchor_hit
        FROM anchor_games
        WHERE p_last_n_games IS NULL OR game_num <= p_last_n_games
    ),
    anchor_summary AS (
        SELECT 
            COUNT(*) as total_games,
            COUNT(*) FILTER (WHERE anchor_hit) as games_hit,
            ROUND(100.0 * COUNT(*) FILTER (WHERE anchor_hit) / NULLIF(COUNT(*), 0), 1) as hit_rate
        FROM anchor_filtered
    ),
    
    -- Get teammate's box scores for shared games
    teammate_games AS (
        SELECT 
            bs.game_id,
            bs.pts, bs.reb, bs.ast, bs.fg3m, bs.stl, bs.blk, bs.tov,
            (bs.pts + bs.reb + bs.ast) as pra,
            (bs.pts + bs.reb) as pr,
            (bs.pts + bs.ast) as pa,
            (bs.reb + bs.ast) as ra,
            (bs.blk + bs.stl) as bs_combo,
            af.anchor_hit
        FROM nba_player_box_scores bs
        JOIN anchor_filtered af ON bs.game_id = af.game_id
        WHERE bs.player_id = p_teammate_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 0
    ),
    
    -- Calculate hit rates for each requested line
    line_results AS (
        SELECT 
            pl.market,
            pl.line,
            COUNT(*) as games_together,
            COUNT(*) FILTER (WHERE anchor_hit) as games_anchor_hit,
            COUNT(*) FILTER (WHERE NOT anchor_hit) as games_anchor_miss,
            
            -- Get the teammate's stat for this market
            COUNT(*) FILTER (WHERE anchor_hit AND (
                CASE pl.market
                    WHEN 'player_points' THEN pts
                    WHEN 'player_rebounds' THEN reb
                    WHEN 'player_assists' THEN ast
                    WHEN 'player_threes_made' THEN fg3m
                    WHEN 'player_steals' THEN stl
                    WHEN 'player_blocks' THEN blk
                    WHEN 'player_turnovers' THEN tov
                    WHEN 'player_points_rebounds_assists' THEN pra
                    WHEN 'player_points_rebounds' THEN pr
                    WHEN 'player_points_assists' THEN pa
                    WHEN 'player_rebounds_assists' THEN ra
                    WHEN 'player_blocks_steals' THEN bs_combo
                    ELSE pts
                END
            ) >= pl.line) as hits_when_anchor_hit,
            
            -- Hit when anchor misses
            COUNT(*) FILTER (WHERE NOT anchor_hit AND (
                CASE pl.market
                    WHEN 'player_points' THEN pts
                    WHEN 'player_rebounds' THEN reb
                    WHEN 'player_assists' THEN ast
                    WHEN 'player_threes_made' THEN fg3m
                    WHEN 'player_steals' THEN stl
                    WHEN 'player_blocks' THEN blk
                    WHEN 'player_turnovers' THEN tov
                    WHEN 'player_points_rebounds_assists' THEN pra
                    WHEN 'player_points_rebounds' THEN pr
                    WHEN 'player_points_assists' THEN pa
                    WHEN 'player_rebounds_assists' THEN ra
                    WHEN 'player_blocks_steals' THEN bs_combo
                    ELSE pts
                END
            ) >= pl.line) as hits_when_anchor_miss,
            
            -- Overall hits
            COUNT(*) FILTER (WHERE (
                CASE pl.market
                    WHEN 'player_points' THEN pts
                    WHEN 'player_rebounds' THEN reb
                    WHEN 'player_assists' THEN ast
                    WHEN 'player_threes_made' THEN fg3m
                    WHEN 'player_steals' THEN stl
                    WHEN 'player_blocks' THEN blk
                    WHEN 'player_turnovers' THEN tov
                    WHEN 'player_points_rebounds_assists' THEN pra
                    WHEN 'player_points_rebounds' THEN pr
                    WHEN 'player_points_assists' THEN pa
                    WHEN 'player_rebounds_assists' THEN ra
                    WHEN 'player_blocks_steals' THEN bs_combo
                    ELSE pts
                END
            ) >= pl.line) as total_hits,
            
            -- Average stat
            ROUND(AVG(CASE pl.market
                WHEN 'player_points' THEN pts
                WHEN 'player_rebounds' THEN reb
                WHEN 'player_assists' THEN ast
                WHEN 'player_threes_made' THEN fg3m
                WHEN 'player_steals' THEN stl
                WHEN 'player_blocks' THEN blk
                WHEN 'player_turnovers' THEN tov
                WHEN 'player_points_rebounds_assists' THEN pra
                WHEN 'player_points_rebounds' THEN pr
                WHEN 'player_points_assists' THEN pa
                WHEN 'player_rebounds_assists' THEN ra
                WHEN 'player_blocks_steals' THEN bs_combo
                ELSE pts
            END) FILTER (WHERE anchor_hit), 1) as avg_when_anchor_hit,
            
            ROUND(AVG(CASE pl.market
                WHEN 'player_points' THEN pts
                WHEN 'player_rebounds' THEN reb
                WHEN 'player_assists' THEN ast
                WHEN 'player_threes_made' THEN fg3m
                WHEN 'player_steals' THEN stl
                WHEN 'player_blocks' THEN blk
                WHEN 'player_turnovers' THEN tov
                WHEN 'player_points_rebounds_assists' THEN pra
                WHEN 'player_points_rebounds' THEN pr
                WHEN 'player_points_assists' THEN pa
                WHEN 'player_rebounds_assists' THEN ra
                WHEN 'player_blocks_steals' THEN bs_combo
                ELSE pts
            END) FILTER (WHERE NOT anchor_hit), 1) as avg_when_anchor_miss
            
        FROM UNNEST(p_lines) pl
        CROSS JOIN teammate_games tg
        GROUP BY pl.market, pl.line
    )
    
    SELECT jsonb_build_object(
        'anchor', jsonb_build_object(
            'player_id', p_anchor_player_id,
            'player_name', v_anchor_name,
            'market', p_anchor_market,
            'line', p_anchor_line,
            'performance', (
                SELECT jsonb_build_object(
                    'games', total_games,
                    'hits', games_hit,
                    'hit_rate', hit_rate,
                    'display', games_hit || '/' || total_games || ' (' || hit_rate || '%)'
                )
                FROM anchor_summary
            )
        ),
        
        'teammate', jsonb_build_object(
            'player_id', p_teammate_player_id,
            'player_name', v_teammate_name,
            'position', v_teammate_position
        ),
        
        'filters', jsonb_build_object(
            'last_n_games', p_last_n_games,
            'season', p_season
        ),
        
        'correlations', (
            SELECT jsonb_agg(
                jsonb_build_object(
                    'market', lr.market,
                    'market_display', INITCAP(REPLACE(REPLACE(lr.market, 'player_', ''), '_', ' ')),
                    'line', lr.line,
                    
                    'when_anchor_hits', jsonb_build_object(
                        'games', lr.games_anchor_hit,
                        'hits', lr.hits_when_anchor_hit,
                        'hit_rate', ROUND(100.0 * lr.hits_when_anchor_hit / NULLIF(lr.games_anchor_hit, 0), 0),
                        'avg', lr.avg_when_anchor_hit,
                        'display', lr.hits_when_anchor_hit || '/' || lr.games_anchor_hit || 
                                   ' (' || ROUND(100.0 * lr.hits_when_anchor_hit / NULLIF(lr.games_anchor_hit, 0), 0) || '%)'
                    ),
                    
                    'when_anchor_misses', jsonb_build_object(
                        'games', lr.games_anchor_miss,
                        'hits', lr.hits_when_anchor_miss,
                        'hit_rate', ROUND(100.0 * lr.hits_when_anchor_miss / NULLIF(lr.games_anchor_miss, 0), 0),
                        'avg', lr.avg_when_anchor_miss,
                        'display', lr.hits_when_anchor_miss || '/' || lr.games_anchor_miss
                    ),
                    
                    'overall', jsonb_build_object(
                        'games', lr.games_together,
                        'hits', lr.total_hits,
                        'hit_rate', ROUND(100.0 * lr.total_hits / NULLIF(lr.games_together, 0), 0)
                    ),
                    
                    'boost', ROUND(
                        (100.0 * lr.hits_when_anchor_hit / NULLIF(lr.games_anchor_hit, 0)) -
                        (100.0 * lr.total_hits / NULLIF(lr.games_together, 0)), 0
                    ),
                    
                    'verdict', CASE 
                        WHEN (100.0 * lr.hits_when_anchor_hit / NULLIF(lr.games_anchor_hit, 0)) >= 80 THEN 'strong_hit'
                        WHEN (100.0 * lr.hits_when_anchor_hit / NULLIF(lr.games_anchor_hit, 0)) >= 65 THEN 'likely_hit'
                        WHEN (100.0 * lr.hits_when_anchor_hit / NULLIF(lr.games_anchor_hit, 0)) >= 50 THEN 'coin_flip'
                        ELSE 'risky'
                    END
                )
                ORDER BY 
                    CASE lr.market
                        WHEN 'player_points' THEN 1
                        WHEN 'player_rebounds' THEN 2
                        WHEN 'player_assists' THEN 3
                        WHEN 'player_points_rebounds_assists' THEN 4
                        WHEN 'player_threes_made' THEN 5
                        ELSE 10
                    END
            )
            FROM line_results lr
        ),
        
        -- Quick summary for UI
        'summary', jsonb_build_object(
            'best_bet', (
                SELECT jsonb_build_object(
                    'market', market,
                    'line', line,
                    'hit_rate', ROUND(100.0 * hits_when_anchor_hit / NULLIF(games_anchor_hit, 0), 0),
                    'display', hits_when_anchor_hit || '/' || games_anchor_hit
                )
                FROM line_results
                ORDER BY (100.0 * hits_when_anchor_hit / NULLIF(games_anchor_hit, 0)) DESC
                LIMIT 1
            ),
            'worst_bet', (
                SELECT jsonb_build_object(
                    'market', market,
                    'line', line,
                    'hit_rate', ROUND(100.0 * hits_when_anchor_hit / NULLIF(games_anchor_hit, 0), 0),
                    'display', hits_when_anchor_hit || '/' || games_anchor_hit
                )
                FROM line_results
                ORDER BY (100.0 * hits_when_anchor_hit / NULLIF(games_anchor_hit, 0)) ASC
                LIMIT 1
            )
        )
        
    ) INTO v_result;
    
    RETURN v_result;
END;
$$;

-- ============================================================
-- Simpler version: Uses parallel arrays instead of custom type
-- (Easier to call from frontend)
-- ============================================================

DROP FUNCTION IF EXISTS get_correlation_lines_simple(BIGINT, TEXT, NUMERIC, BIGINT, TEXT[], NUMERIC[], INTEGER, TEXT);

CREATE OR REPLACE FUNCTION get_correlation_lines_simple(
    p_anchor_player_id BIGINT,
    p_anchor_market TEXT,
    p_anchor_line NUMERIC,
    p_teammate_player_id BIGINT,
    p_markets TEXT[],           -- ['player_points', 'player_rebounds', 'player_assists']
    p_lines NUMERIC[],          -- [24.5, 10.5, 3.5]
    p_last_n_games INTEGER DEFAULT NULL,
    p_season TEXT DEFAULT '2025-26'
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_result JSONB;
    v_anchor_name TEXT;
    v_teammate_name TEXT;
    v_teammate_position TEXT;
BEGIN
    SELECT name INTO v_anchor_name FROM nba_players_hr WHERE nba_player_id = p_anchor_player_id;
    SELECT name, COALESCE(depth_chart_pos::TEXT, position::TEXT) 
    INTO v_teammate_name, v_teammate_position
    FROM nba_players_hr WHERE nba_player_id = p_teammate_player_id;

    WITH 
    -- Build lines from parallel arrays
    requested_lines AS (
        SELECT 
            p_markets[i] as market,
            p_lines[i] as line
        FROM generate_series(1, array_length(p_markets, 1)) AS i
    ),
    
    anchor_games AS (
        SELECT 
            bs.game_id,
            bs.game_date,
            CASE p_anchor_market
                WHEN 'player_points' THEN bs.pts
                WHEN 'player_rebounds' THEN bs.reb
                WHEN 'player_assists' THEN bs.ast
                WHEN 'player_threes_made' THEN bs.fg3m
                WHEN 'player_points_rebounds_assists' THEN (bs.pts + bs.reb + bs.ast)
                ELSE bs.pts
            END AS anchor_stat,
            ROW_NUMBER() OVER (ORDER BY bs.game_date DESC) as game_num
        FROM nba_player_box_scores bs
        WHERE bs.player_id = p_anchor_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 0
    ),
    anchor_filtered AS (
        SELECT *, anchor_stat >= p_anchor_line as anchor_hit
        FROM anchor_games
        WHERE p_last_n_games IS NULL OR game_num <= p_last_n_games
    ),
    
    teammate_games AS (
        SELECT 
            bs.game_id,
            bs.pts, bs.reb, bs.ast, bs.fg3m, bs.stl, bs.blk,
            (bs.pts + bs.reb + bs.ast) as pra,
            af.anchor_hit
        FROM nba_player_box_scores bs
        JOIN anchor_filtered af ON bs.game_id = af.game_id
        WHERE bs.player_id = p_teammate_player_id
          AND bs.season = p_season
          AND bs.minutes > 0
    ),
    
    line_results AS (
        SELECT 
            rl.market,
            rl.line,
            COUNT(*) FILTER (WHERE anchor_hit) as games_anchor_hit,
            COUNT(*) FILTER (WHERE anchor_hit AND (
                CASE rl.market
                    WHEN 'player_points' THEN pts
                    WHEN 'player_rebounds' THEN reb
                    WHEN 'player_assists' THEN ast
                    WHEN 'player_threes_made' THEN fg3m
                    WHEN 'player_points_rebounds_assists' THEN pra
                    ELSE pts
                END
            ) >= rl.line) as hits_when_anchor_hit,
            
            ROUND(AVG(CASE rl.market
                WHEN 'player_points' THEN pts
                WHEN 'player_rebounds' THEN reb
                WHEN 'player_assists' THEN ast
                WHEN 'player_threes_made' THEN fg3m
                WHEN 'player_points_rebounds_assists' THEN pra
                ELSE pts
            END) FILTER (WHERE anchor_hit), 1) as avg_when_hit
        FROM requested_lines rl
        CROSS JOIN teammate_games tg
        GROUP BY rl.market, rl.line
    )
    
    SELECT jsonb_build_object(
        'anchor', jsonb_build_object(
            'player_id', p_anchor_player_id,
            'name', v_anchor_name,
            'market', p_anchor_market,
            'line', p_anchor_line,
            'games_hit', (SELECT COUNT(*) FILTER (WHERE anchor_hit) FROM anchor_filtered),
            'total_games', (SELECT COUNT(*) FROM anchor_filtered)
        ),
        'teammate', jsonb_build_object(
            'player_id', p_teammate_player_id,
            'name', v_teammate_name,
            'position', v_teammate_position
        ),
        'last_n_games', p_last_n_games,
        'lines', (
            SELECT jsonb_agg(jsonb_build_object(
                'market', lr.market,
                'line', lr.line,
                'hits', lr.hits_when_anchor_hit,
                'games', lr.games_anchor_hit,
                'hit_rate', ROUND(100.0 * lr.hits_when_anchor_hit / NULLIF(lr.games_anchor_hit, 0), 0),
                'avg', lr.avg_when_hit,
                'display', lr.hits_when_anchor_hit || '/' || lr.games_anchor_hit || 
                           ' (' || ROUND(100.0 * lr.hits_when_anchor_hit / NULLIF(lr.games_anchor_hit, 0), 0) || '%)'
            ))
            FROM line_results lr
        )
    ) INTO v_result;
    
    RETURN v_result;
END;
$$;

-- Grant access
GRANT EXECUTE ON FUNCTION get_correlation_multi_lines(BIGINT, TEXT, NUMERIC, BIGINT, prop_line[], INTEGER, TEXT) TO authenticated;
GRANT EXECUTE ON FUNCTION get_correlation_multi_lines(BIGINT, TEXT, NUMERIC, BIGINT, prop_line[], INTEGER, TEXT) TO anon;
GRANT EXECUTE ON FUNCTION get_correlation_multi_lines(BIGINT, TEXT, NUMERIC, BIGINT, prop_line[], INTEGER, TEXT) TO service_role;

GRANT EXECUTE ON FUNCTION get_correlation_lines_simple(BIGINT, TEXT, NUMERIC, BIGINT, TEXT[], NUMERIC[], INTEGER, TEXT) TO authenticated;
GRANT EXECUTE ON FUNCTION get_correlation_lines_simple(BIGINT, TEXT, NUMERIC, BIGINT, TEXT[], NUMERIC[], INTEGER, TEXT) TO anon;
GRANT EXECUTE ON FUNCTION get_correlation_lines_simple(BIGINT, TEXT, NUMERIC, BIGINT, TEXT[], NUMERIC[], INTEGER, TEXT) TO service_role;

-- ============================================================
-- Example Usage
-- ============================================================
/*

-- Frontend gets AD's current lines from Redis:
-- { player_points: 24.5, player_rebounds: 10.5, player_assists: 3.5, player_points_rebounds_assists: 38.5 }

-- Then calls RPC with parallel arrays (easier from JS):
SELECT * FROM get_correlation_lines_simple(
    2544, 'player_assists', 6.5,  -- LeBron 6.5+ assists
    203076,                        -- AD
    ARRAY['player_points', 'player_rebounds', 'player_assists', 'player_points_rebounds_assists'],
    ARRAY[24.5, 10.5, 3.5, 38.5],
    20  -- Last 20 games
);

-- Response:
{
  "anchor": {
    "player_id": 2544,
    "name": "LeBron James",
    "market": "player_assists",
    "line": 6.5,
    "games_hit": 15,
    "total_games": 20
  },
  "teammate": {
    "player_id": 203076,
    "name": "Anthony Davis",
    "position": "PF"
  },
  "last_n_games": 20,
  "lines": [
    {
      "market": "player_points",
      "line": 24.5,
      "hits": 12,
      "games": 15,
      "hit_rate": 80,
      "avg": 27.3,
      "display": "12/15 (80%)"
    },
    {
      "market": "player_rebounds",
      "line": 10.5,
      "hits": 11,
      "games": 15,
      "hit_rate": 73,
      "avg": 12.1,
      "display": "11/15 (73%)"
    },
    {
      "market": "player_assists",
      "line": 3.5,
      "hits": 14,
      "games": 15,
      "hit_rate": 93,
      "avg": 4.8,
      "display": "14/15 (93%)"
    },
    {
      "market": "player_points_rebounds_assists",
      "line": 38.5,
      "hits": 10,
      "games": 15,
      "hit_rate": 67,
      "avg": 44.2,
      "display": "10/15 (67%)"
    }
  ]
}

*/

