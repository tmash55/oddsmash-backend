-- ============================================================
-- RPC: Get Player Correlations
-- ============================================================
-- When Player A hits a specific line, what happens with teammates?
-- Used for player profile drill-down and parlay building.
--
-- Usage:
--   -- When LeBron hits 6.5+ assists, what are teammate hit rates?
--   SELECT * FROM get_player_correlations(2544, 'player_assists', 6.5);
--
--   -- When Jokic hits 24.5+ points, what happens?
--   SELECT * FROM get_player_correlations(203999, 'player_points', 24.5);
-- ============================================================

DROP FUNCTION IF EXISTS get_player_correlations(BIGINT, TEXT, NUMERIC, TEXT);

CREATE OR REPLACE FUNCTION get_player_correlations(
    p_player_id BIGINT,
    p_market TEXT,
    p_line NUMERIC,
    p_season TEXT DEFAULT '2025-26'
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_result JSONB;
    v_anchor_team_id INTEGER;
    v_anchor_name TEXT;
BEGIN
    -- Get anchor player's team
    SELECT team_id, name INTO v_anchor_team_id, v_anchor_name
    FROM nba_players_hr
    WHERE nba_player_id = p_player_id;

    WITH 
    -- Step 1: Find games where anchor player HIT the line
    anchor_hit_games AS (
        SELECT 
            bs.game_id,
            bs.game_date,
            bs.team_id,
            CASE p_market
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
            END AS anchor_stat
        FROM nba_player_box_scores bs
        WHERE bs.player_id = p_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 0
    ),
    anchor_hits AS (
        SELECT * FROM anchor_hit_games WHERE anchor_stat >= p_line
    ),
    anchor_misses AS (
        SELECT * FROM anchor_hit_games WHERE anchor_stat < p_line
    ),
    
    -- Step 2: Get all anchor player's games for comparison
    anchor_all_games AS (
        SELECT 
            bs.game_id,
            bs.pts,
            bs.reb,
            bs.ast,
            bs.fg3m,
            bs.stl,
            bs.blk,
            bs.tov,
            (bs.pts + bs.reb + bs.ast) as pra
        FROM nba_player_box_scores bs
        WHERE bs.player_id = p_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 0
    ),
    
    -- Step 3: Anchor player's OTHER stats when they hit vs miss
    anchor_self_correlation AS (
        SELECT 
            'self' as correlation_type,
            p_player_id as player_id,
            v_anchor_name as player_name,
            -- When anchor HITS
            COUNT(DISTINCT ah.game_id) as games_when_hit,
            ROUND(AVG(aag.pts) FILTER (WHERE aag.game_id IN (SELECT game_id FROM anchor_hits)), 1) as pts_when_hit,
            ROUND(AVG(aag.reb) FILTER (WHERE aag.game_id IN (SELECT game_id FROM anchor_hits)), 1) as reb_when_hit,
            ROUND(AVG(aag.ast) FILTER (WHERE aag.game_id IN (SELECT game_id FROM anchor_hits)), 1) as ast_when_hit,
            ROUND(AVG(aag.fg3m) FILTER (WHERE aag.game_id IN (SELECT game_id FROM anchor_hits)), 1) as fg3m_when_hit,
            ROUND(AVG(aag.pra) FILTER (WHERE aag.game_id IN (SELECT game_id FROM anchor_hits)), 1) as pra_when_hit,
            -- When anchor MISSES
            COUNT(DISTINCT am.game_id) as games_when_miss,
            ROUND(AVG(aag.pts) FILTER (WHERE aag.game_id IN (SELECT game_id FROM anchor_misses)), 1) as pts_when_miss,
            ROUND(AVG(aag.reb) FILTER (WHERE aag.game_id IN (SELECT game_id FROM anchor_misses)), 1) as reb_when_miss,
            ROUND(AVG(aag.ast) FILTER (WHERE aag.game_id IN (SELECT game_id FROM anchor_misses)), 1) as ast_when_miss,
            ROUND(AVG(aag.fg3m) FILTER (WHERE aag.game_id IN (SELECT game_id FROM anchor_misses)), 1) as fg3m_when_miss,
            ROUND(AVG(aag.pra) FILTER (WHERE aag.game_id IN (SELECT game_id FROM anchor_misses)), 1) as pra_when_miss,
            -- Overall
            ROUND(AVG(aag.pts), 1) as pts_overall,
            ROUND(AVG(aag.reb), 1) as reb_overall,
            ROUND(AVG(aag.ast), 1) as ast_overall,
            ROUND(AVG(aag.fg3m), 1) as fg3m_overall,
            ROUND(AVG(aag.pra), 1) as pra_overall
        FROM anchor_all_games aag
        LEFT JOIN anchor_hits ah ON aag.game_id = ah.game_id
        LEFT JOIN anchor_misses am ON aag.game_id = am.game_id
    ),
    
    -- Step 4: Get teammate stats in games where anchor hit vs missed
    teammate_stats AS (
        SELECT 
            bs.player_id,
            p.name as player_name,
            COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT) as position,
            -- Games played together
            COUNT(DISTINCT bs.game_id) as total_games_together,
            COUNT(DISTINCT bs.game_id) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_hits)) as games_when_anchor_hits,
            COUNT(DISTINCT bs.game_id) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_misses)) as games_when_anchor_misses,
            -- Stats when anchor HITS
            ROUND(AVG(bs.pts) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_hits)), 1) as pts_when_hit,
            ROUND(AVG(bs.reb) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_hits)), 1) as reb_when_hit,
            ROUND(AVG(bs.ast) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_hits)), 1) as ast_when_hit,
            ROUND(AVG(bs.fg3m) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_hits)), 1) as fg3m_when_hit,
            ROUND(AVG(bs.stl) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_hits)), 1) as stl_when_hit,
            ROUND(AVG(bs.blk) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_hits)), 1) as blk_when_hit,
            ROUND(AVG(bs.pts + bs.reb + bs.ast) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_hits)), 1) as pra_when_hit,
            -- Stats when anchor MISSES
            ROUND(AVG(bs.pts) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_misses)), 1) as pts_when_miss,
            ROUND(AVG(bs.reb) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_misses)), 1) as reb_when_miss,
            ROUND(AVG(bs.ast) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_misses)), 1) as ast_when_miss,
            ROUND(AVG(bs.fg3m) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_misses)), 1) as fg3m_when_miss,
            ROUND(AVG(bs.stl) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_misses)), 1) as stl_when_miss,
            ROUND(AVG(bs.blk) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_misses)), 1) as blk_when_miss,
            ROUND(AVG(bs.pts + bs.reb + bs.ast) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_misses)), 1) as pra_when_miss,
            -- Overall stats (for comparison)
            ROUND(AVG(bs.pts), 1) as pts_overall,
            ROUND(AVG(bs.reb), 1) as reb_overall,
            ROUND(AVG(bs.ast), 1) as ast_overall,
            ROUND(AVG(bs.fg3m), 1) as fg3m_overall,
            ROUND(AVG(bs.stl), 1) as stl_overall,
            ROUND(AVG(bs.blk), 1) as blk_overall,
            ROUND(AVG(bs.pts + bs.reb + bs.ast), 1) as pra_overall,
            ROUND(AVG(bs.minutes), 1) as minutes_avg
        FROM nba_player_box_scores bs
        JOIN nba_players_hr p ON bs.player_id = p.nba_player_id
        WHERE bs.team_id = v_anchor_team_id
          AND bs.player_id != p_player_id  -- Exclude anchor player
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 5  -- Only players who actually played
          AND bs.game_id IN (SELECT game_id FROM anchor_hit_games)  -- Games anchor played
        GROUP BY bs.player_id, p.name, p.depth_chart_pos, p.position
        HAVING COUNT(DISTINCT bs.game_id) >= 3  -- At least 3 games together
    ),
    
    -- Step 5: Calculate correlation strength (difference when hit vs miss)
    teammate_correlations AS (
        SELECT 
            ts.*,
            -- Positive = teammate does BETTER when anchor hits
            ROUND(ts.pts_when_hit - ts.pts_when_miss, 1) as pts_diff,
            ROUND(ts.reb_when_hit - ts.reb_when_miss, 1) as reb_diff,
            ROUND(ts.ast_when_hit - ts.ast_when_miss, 1) as ast_diff,
            ROUND(ts.fg3m_when_hit - ts.fg3m_when_miss, 1) as fg3m_diff,
            ROUND(ts.pra_when_hit - ts.pra_when_miss, 1) as pra_diff,
            -- Correlation strength label
            CASE 
                WHEN ABS(ts.pts_when_hit - ts.pts_when_miss) >= 5 THEN 'strong'
                WHEN ABS(ts.pts_when_hit - ts.pts_when_miss) >= 2 THEN 'moderate'
                ELSE 'weak'
            END as pts_correlation_strength
        FROM teammate_stats ts
    )
    
    -- Build final result
    SELECT jsonb_build_object(
        'anchor_player', jsonb_build_object(
            'player_id', p_player_id,
            'player_name', v_anchor_name,
            'team_id', v_anchor_team_id,
            'market', p_market,
            'line', p_line,
            'season', p_season
        ),
        'sample_size', jsonb_build_object(
            'total_games', (SELECT COUNT(*) FROM anchor_hit_games),
            'games_hit', (SELECT COUNT(*) FROM anchor_hits),
            'games_miss', (SELECT COUNT(*) FROM anchor_misses),
            'hit_rate', ROUND((SELECT COUNT(*)::NUMERIC FROM anchor_hits) / 
                              NULLIF((SELECT COUNT(*) FROM anchor_hit_games), 0) * 100, 1)
        ),
        'self_correlation', (
            SELECT jsonb_build_object(
                'pts', jsonb_build_object(
                    'when_hit', pts_when_hit,
                    'when_miss', pts_when_miss,
                    'overall', pts_overall,
                    'diff', ROUND(pts_when_hit - pts_when_miss, 1)
                ),
                'reb', jsonb_build_object(
                    'when_hit', reb_when_hit,
                    'when_miss', reb_when_miss,
                    'overall', reb_overall,
                    'diff', ROUND(reb_when_hit - reb_when_miss, 1)
                ),
                'ast', jsonb_build_object(
                    'when_hit', ast_when_hit,
                    'when_miss', ast_when_miss,
                    'overall', ast_overall,
                    'diff', ROUND(ast_when_hit - ast_when_miss, 1)
                ),
                'fg3m', jsonb_build_object(
                    'when_hit', fg3m_when_hit,
                    'when_miss', fg3m_when_miss,
                    'overall', fg3m_overall,
                    'diff', ROUND(fg3m_when_hit - fg3m_when_miss, 1)
                ),
                'pra', jsonb_build_object(
                    'when_hit', pra_when_hit,
                    'when_miss', pra_when_miss,
                    'overall', pra_overall,
                    'diff', ROUND(pra_when_hit - pra_when_miss, 1)
                )
            )
            FROM anchor_self_correlation
        ),
        'teammate_correlations', (
            SELECT jsonb_agg(
                jsonb_build_object(
                    'player_id', tc.player_id,
                    'player_name', tc.player_name,
                    'position', tc.position,
                    'games_together', tc.total_games_together,
                    'games_when_anchor_hits', tc.games_when_anchor_hits,
                    'games_when_anchor_misses', tc.games_when_anchor_misses,
                    'minutes_avg', tc.minutes_avg,
                    'stats', jsonb_build_object(
                        'pts', jsonb_build_object(
                            'when_hit', tc.pts_when_hit,
                            'when_miss', tc.pts_when_miss,
                            'overall', tc.pts_overall,
                            'diff', tc.pts_diff,
                            'correlation', tc.pts_correlation_strength
                        ),
                        'reb', jsonb_build_object(
                            'when_hit', tc.reb_when_hit,
                            'when_miss', tc.reb_when_miss,
                            'overall', tc.reb_overall,
                            'diff', tc.reb_diff
                        ),
                        'ast', jsonb_build_object(
                            'when_hit', tc.ast_when_hit,
                            'when_miss', tc.ast_when_miss,
                            'overall', tc.ast_overall,
                            'diff', tc.ast_diff
                        ),
                        'fg3m', jsonb_build_object(
                            'when_hit', tc.fg3m_when_hit,
                            'when_miss', tc.fg3m_when_miss,
                            'overall', tc.fg3m_overall,
                            'diff', tc.fg3m_diff
                        ),
                        'pra', jsonb_build_object(
                            'when_hit', tc.pra_when_hit,
                            'when_miss', tc.pra_when_miss,
                            'overall', tc.pra_overall,
                            'diff', tc.pra_diff
                        )
                    )
                )
                ORDER BY ABS(tc.pra_diff) DESC  -- Sort by strongest correlation
            )
            FROM teammate_correlations tc
            WHERE tc.games_when_anchor_hits >= 2  -- Need at least 2 games in both scenarios
              AND tc.games_when_anchor_misses >= 2
        ),
        'top_positive_correlations', (
            SELECT jsonb_agg(
                jsonb_build_object(
                    'player_id', tc.player_id,
                    'player_name', tc.player_name,
                    'position', tc.position,
                    'stat', 'pts',
                    'when_hit', tc.pts_when_hit,
                    'when_miss', tc.pts_when_miss,
                    'diff', tc.pts_diff,
                    'sample_size', tc.games_when_anchor_hits
                )
            )
            FROM teammate_correlations tc
            WHERE tc.pts_diff > 0
              AND tc.games_when_anchor_hits >= 3
            ORDER BY tc.pts_diff DESC
            LIMIT 5
        ),
        'top_negative_correlations', (
            SELECT jsonb_agg(
                jsonb_build_object(
                    'player_id', tc.player_id,
                    'player_name', tc.player_name,
                    'position', tc.position,
                    'stat', 'pts',
                    'when_hit', tc.pts_when_hit,
                    'when_miss', tc.pts_when_miss,
                    'diff', tc.pts_diff,
                    'sample_size', tc.games_when_anchor_hits
                )
            )
            FROM teammate_correlations tc
            WHERE tc.pts_diff < 0
              AND tc.games_when_anchor_hits >= 3
            ORDER BY tc.pts_diff ASC
            LIMIT 5
        )
    ) INTO v_result;
    
    RETURN v_result;
END;
$$;

-- ============================================================
-- RPC: Get Player Correlations Summary (Lightweight)
-- ============================================================
-- Lighter version for quick display in hit rate table
--
-- Usage:
--   SELECT * FROM get_player_correlations_summary(2544, 'player_assists', 6.5);
-- ============================================================

DROP FUNCTION IF EXISTS get_player_correlations_summary(BIGINT, TEXT, NUMERIC, TEXT);

CREATE OR REPLACE FUNCTION get_player_correlations_summary(
    p_player_id BIGINT,
    p_market TEXT,
    p_line NUMERIC,
    p_season TEXT DEFAULT '2025-26'
)
RETURNS TABLE (
    teammate_player_id BIGINT,
    teammate_name TEXT,
    teammate_position TEXT,
    games_when_anchor_hits INTEGER,
    pts_when_hit NUMERIC,
    pts_when_miss NUMERIC,
    pts_diff NUMERIC,
    reb_when_hit NUMERIC,
    reb_diff NUMERIC,
    ast_when_hit NUMERIC,
    ast_diff NUMERIC,
    correlation_strength TEXT
)
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_anchor_team_id INTEGER;
BEGIN
    -- Get anchor player's team
    SELECT team_id INTO v_anchor_team_id
    FROM nba_players_hr
    WHERE nba_player_id = p_player_id;

    RETURN QUERY
    WITH 
    anchor_hit_games AS (
        SELECT 
            bs.game_id,
            CASE p_market
                WHEN 'player_points' THEN bs.pts
                WHEN 'player_rebounds' THEN bs.reb
                WHEN 'player_assists' THEN bs.ast
                WHEN 'player_threes_made' THEN bs.fg3m
                WHEN 'player_points_rebounds_assists' THEN (bs.pts + bs.reb + bs.ast)
                ELSE bs.pts
            END AS anchor_stat
        FROM nba_player_box_scores bs
        WHERE bs.player_id = p_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 0
    ),
    anchor_hits AS (
        SELECT game_id FROM anchor_hit_games WHERE anchor_stat >= p_line
    ),
    anchor_misses AS (
        SELECT game_id FROM anchor_hit_games WHERE anchor_stat < p_line
    ),
    teammate_stats AS (
        SELECT 
            bs.player_id,
            p.name,
            COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT) as pos,
            COUNT(*) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_hits)) as hit_games,
            ROUND(AVG(bs.pts) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_hits)), 1) as pts_hit,
            ROUND(AVG(bs.pts) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_misses)), 1) as pts_miss,
            ROUND(AVG(bs.reb) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_hits)), 1) as reb_hit,
            ROUND(AVG(bs.reb) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_misses)), 1) as reb_miss,
            ROUND(AVG(bs.ast) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_hits)), 1) as ast_hit,
            ROUND(AVG(bs.ast) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_misses)), 1) as ast_miss
        FROM nba_player_box_scores bs
        JOIN nba_players_hr p ON bs.player_id = p.nba_player_id
        WHERE bs.team_id = v_anchor_team_id
          AND bs.player_id != p_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 5
          AND bs.game_id IN (SELECT game_id FROM anchor_hit_games)
        GROUP BY bs.player_id, p.name, p.depth_chart_pos, p.position
        HAVING COUNT(*) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_hits)) >= 2
           AND COUNT(*) FILTER (WHERE bs.game_id IN (SELECT game_id FROM anchor_misses)) >= 2
    )
    SELECT 
        ts.player_id::BIGINT,
        ts.name,
        ts.pos,
        ts.hit_games::INTEGER,
        ts.pts_hit,
        ts.pts_miss,
        ROUND(ts.pts_hit - ts.pts_miss, 1),
        ts.reb_hit,
        ROUND(ts.reb_hit - ts.reb_miss, 1),
        ts.ast_hit,
        ROUND(ts.ast_hit - ts.ast_miss, 1),
        CASE 
            WHEN ABS(ts.pts_hit - ts.pts_miss) >= 5 THEN 'strong'
            WHEN ABS(ts.pts_hit - ts.pts_miss) >= 2 THEN 'moderate'
            ELSE 'weak'
        END
    FROM teammate_stats ts
    ORDER BY ABS(ts.pts_hit - ts.pts_miss) DESC;
END;
$$;

-- Grant access
GRANT EXECUTE ON FUNCTION get_player_correlations(BIGINT, TEXT, NUMERIC, TEXT) TO authenticated;
GRANT EXECUTE ON FUNCTION get_player_correlations(BIGINT, TEXT, NUMERIC, TEXT) TO anon;
GRANT EXECUTE ON FUNCTION get_player_correlations(BIGINT, TEXT, NUMERIC, TEXT) TO service_role;

GRANT EXECUTE ON FUNCTION get_player_correlations_summary(BIGINT, TEXT, NUMERIC, TEXT) TO authenticated;
GRANT EXECUTE ON FUNCTION get_player_correlations_summary(BIGINT, TEXT, NUMERIC, TEXT) TO anon;
GRANT EXECUTE ON FUNCTION get_player_correlations_summary(BIGINT, TEXT, NUMERIC, TEXT) TO service_role;

-- ============================================================
-- Example Usage
-- ============================================================
--
-- 1. Full correlation data for LeBron's assists:
--    SELECT * FROM get_player_correlations(2544, 'player_assists', 6.5);
--
-- 2. When Jokic hits 24.5+ points, what happens with teammates?
--    SELECT * FROM get_player_correlations(203999, 'player_points', 24.5);
--
-- 3. Quick summary table for Anthony Davis rebounds:
--    SELECT * FROM get_player_correlations_summary(203076, 'player_rebounds', 10.5);
--
-- ============================================================
-- Example Response Structure (get_player_correlations):
-- ============================================================
-- {
--   "anchor_player": {
--     "player_id": 2544,
--     "player_name": "LeBron James",
--     "market": "player_assists",
--     "line": 6.5
--   },
--   "sample_size": {
--     "total_games": 20,
--     "games_hit": 14,
--     "games_miss": 6,
--     "hit_rate": 70.0
--   },
--   "self_correlation": {
--     "pts": { "when_hit": 28.5, "when_miss": 22.3, "diff": 6.2 },
--     "reb": { "when_hit": 8.1, "when_miss": 7.2, "diff": 0.9 }
--   },
--   "teammate_correlations": [
--     {
--       "player_id": 203076,
--       "player_name": "Anthony Davis",
--       "stats": {
--         "pts": { "when_hit": 26.5, "when_miss": 23.1, "diff": 3.4 }
--       }
--     }
--   ],
--   "top_positive_correlations": [...],
--   "top_negative_correlations": [...]
-- }
-- ============================================================

