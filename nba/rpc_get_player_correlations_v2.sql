-- ============================================================
-- RPC: Get Player Correlations V2 (Production Grade)
-- ============================================================
-- Professional-grade correlation analysis for betting users.
-- Includes statistical rigor, hit rates against lines, and context.
--
-- Usage:
--   SELECT * FROM get_player_correlations_v2(2544, 'player_assists', 6.5);
-- ============================================================

DROP FUNCTION IF EXISTS get_player_correlations_v2(BIGINT, TEXT, NUMERIC, TEXT);

CREATE OR REPLACE FUNCTION get_player_correlations_v2(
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
    v_anchor_position TEXT;
BEGIN
    -- Get anchor player info
    SELECT team_id, name, COALESCE(depth_chart_pos::TEXT, position::TEXT)
    INTO v_anchor_team_id, v_anchor_name, v_anchor_position
    FROM nba_players_hr
    WHERE nba_player_id = p_player_id;

    WITH 
    -- ===========================================
    -- STEP 1: Anchor player's games with context
    -- ===========================================
    anchor_games AS (
        SELECT 
            bs.game_id,
            bs.game_date,
            bs.team_id,
            bs.opponent_team_id,
            bs.minutes,
            g.home_team_id,
            g.away_team_id,
            CASE WHEN bs.team_id = g.home_team_id THEN 'home' ELSE 'away' END as home_away,
            -- Check if back-to-back (game yesterday)
            EXISTS (
                SELECT 1 FROM nba_player_box_scores prev 
                WHERE prev.player_id = p_player_id 
                AND prev.game_date = bs.game_date - INTERVAL '1 day'
            ) as is_back_to_back,
            -- Calculate the stat for this market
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
            END AS anchor_stat,
            bs.pts, bs.reb, bs.ast, bs.fg3m, bs.stl, bs.blk,
            (bs.pts + bs.reb + bs.ast) as pra
        FROM nba_player_box_scores bs
        LEFT JOIN nba_games_hr g ON bs.game_id = g.game_id
        WHERE bs.player_id = p_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 0
    ),
    
    -- Classify hit/miss
    anchor_classified AS (
        SELECT 
            *,
            CASE WHEN anchor_stat >= p_line THEN true ELSE false END as did_hit
        FROM anchor_games
    ),
    
    -- ===========================================
    -- STEP 2: Statistical summary for anchor
    -- ===========================================
    anchor_stats AS (
        SELECT 
            COUNT(*) as total_games,
            COUNT(*) FILTER (WHERE did_hit) as games_hit,
            COUNT(*) FILTER (WHERE NOT did_hit) as games_miss,
            ROUND(100.0 * COUNT(*) FILTER (WHERE did_hit) / NULLIF(COUNT(*), 0), 1) as hit_rate,
            
            -- Averages
            ROUND(AVG(anchor_stat), 1) as avg_stat,
            ROUND(AVG(anchor_stat) FILTER (WHERE did_hit), 1) as avg_when_hit,
            ROUND(AVG(anchor_stat) FILTER (WHERE NOT did_hit), 1) as avg_when_miss,
            
            -- Standard deviation (volatility)
            ROUND(STDDEV(anchor_stat)::NUMERIC, 2) as std_dev,
            
            -- Min/Max
            MIN(anchor_stat) as min_stat,
            MAX(anchor_stat) as max_stat,
            
            -- Streak info
            (SELECT COUNT(*) FROM (
                SELECT game_date, did_hit,
                       ROW_NUMBER() OVER (ORDER BY game_date DESC) as rn
                FROM anchor_classified
            ) recent WHERE rn <= 5 AND did_hit) as hits_last_5,
            
            -- Home/Away splits
            ROUND(100.0 * COUNT(*) FILTER (WHERE did_hit AND home_away = 'home') / 
                  NULLIF(COUNT(*) FILTER (WHERE home_away = 'home'), 0), 1) as hit_rate_home,
            ROUND(100.0 * COUNT(*) FILTER (WHERE did_hit AND home_away = 'away') / 
                  NULLIF(COUNT(*) FILTER (WHERE home_away = 'away'), 0), 1) as hit_rate_away,
            
            -- Back-to-back impact
            ROUND(100.0 * COUNT(*) FILTER (WHERE did_hit AND is_back_to_back) / 
                  NULLIF(COUNT(*) FILTER (WHERE is_back_to_back), 0), 1) as hit_rate_b2b,
            ROUND(100.0 * COUNT(*) FILTER (WHERE did_hit AND NOT is_back_to_back) / 
                  NULLIF(COUNT(*) FILTER (WHERE NOT is_back_to_back), 0), 1) as hit_rate_rest
        FROM anchor_classified
    ),
    
    -- ===========================================
    -- STEP 3: Teammate correlations with HIT RATES
    -- ===========================================
    teammate_box_scores AS (
        SELECT 
            bs.player_id,
            bs.game_id,
            p.name as player_name,
            COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT) as position,
            bs.pts, bs.reb, bs.ast, bs.fg3m, bs.stl, bs.blk,
            (bs.pts + bs.reb + bs.ast) as pra,
            bs.minutes,
            ac.did_hit as anchor_hit,
            ac.anchor_stat
        FROM nba_player_box_scores bs
        JOIN nba_players_hr p ON bs.player_id = p.nba_player_id
        JOIN anchor_classified ac ON bs.game_id = ac.game_id
        WHERE bs.team_id = v_anchor_team_id
          AND bs.player_id != p_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 5
    ),
    
    -- Calculate teammate stats with statistical rigor
    teammate_correlations AS (
        SELECT 
            tbs.player_id,
            tbs.player_name,
            tbs.position,
            
            -- Sample sizes
            COUNT(*) as total_games_together,
            COUNT(*) FILTER (WHERE anchor_hit) as games_when_anchor_hits,
            COUNT(*) FILTER (WHERE NOT anchor_hit) as games_when_anchor_misses,
            ROUND(AVG(tbs.minutes), 1) as avg_minutes,
            
            -- ===============================
            -- POINTS
            -- ===============================
            ROUND(AVG(tbs.pts), 1) as pts_overall,
            ROUND(STDDEV(tbs.pts)::NUMERIC, 2) as pts_std_dev,
            ROUND(AVG(tbs.pts) FILTER (WHERE anchor_hit), 1) as pts_when_hit,
            ROUND(AVG(tbs.pts) FILTER (WHERE NOT anchor_hit), 1) as pts_when_miss,
            ROUND(AVG(tbs.pts) FILTER (WHERE anchor_hit) - AVG(tbs.pts) FILTER (WHERE NOT anchor_hit), 1) as pts_diff,
            
            -- ===============================
            -- REBOUNDS
            -- ===============================
            ROUND(AVG(tbs.reb), 1) as reb_overall,
            ROUND(AVG(tbs.reb) FILTER (WHERE anchor_hit), 1) as reb_when_hit,
            ROUND(AVG(tbs.reb) FILTER (WHERE NOT anchor_hit), 1) as reb_when_miss,
            ROUND(AVG(tbs.reb) FILTER (WHERE anchor_hit) - AVG(tbs.reb) FILTER (WHERE NOT anchor_hit), 1) as reb_diff,
            
            -- ===============================
            -- ASSISTS
            -- ===============================
            ROUND(AVG(tbs.ast), 1) as ast_overall,
            ROUND(AVG(tbs.ast) FILTER (WHERE anchor_hit), 1) as ast_when_hit,
            ROUND(AVG(tbs.ast) FILTER (WHERE NOT anchor_hit), 1) as ast_when_miss,
            ROUND(AVG(tbs.ast) FILTER (WHERE anchor_hit) - AVG(tbs.ast) FILTER (WHERE NOT anchor_hit), 1) as ast_diff,
            
            -- ===============================
            -- THREES
            -- ===============================
            ROUND(AVG(tbs.fg3m), 1) as fg3m_overall,
            ROUND(AVG(tbs.fg3m) FILTER (WHERE anchor_hit), 1) as fg3m_when_hit,
            ROUND(AVG(tbs.fg3m) FILTER (WHERE NOT anchor_hit), 1) as fg3m_when_miss,
            ROUND(AVG(tbs.fg3m) FILTER (WHERE anchor_hit) - AVG(tbs.fg3m) FILTER (WHERE NOT anchor_hit), 1) as fg3m_diff,
            
            -- ===============================
            -- PRA (Points + Rebounds + Assists)
            -- ===============================
            ROUND(AVG(tbs.pra), 1) as pra_overall,
            ROUND(AVG(tbs.pra) FILTER (WHERE anchor_hit), 1) as pra_when_hit,
            ROUND(AVG(tbs.pra) FILTER (WHERE NOT anchor_hit), 1) as pra_when_miss,
            ROUND(AVG(tbs.pra) FILTER (WHERE anchor_hit) - AVG(tbs.pra) FILTER (WHERE NOT anchor_hit), 1) as pra_diff
            
        FROM teammate_box_scores tbs
        GROUP BY tbs.player_id, tbs.player_name, tbs.position
        HAVING COUNT(*) >= 5  -- Minimum 5 games together for reliability
           AND COUNT(*) FILTER (WHERE anchor_hit) >= 3
           AND COUNT(*) FILTER (WHERE NOT anchor_hit) >= 2
    ),
    
    -- ===========================================
    -- STEP 4: Calculate HIT RATES for common lines
    -- ===========================================
    teammate_hit_rates AS (
        SELECT 
            tc.*,
            
            -- Statistical significance estimate
            -- (diff / std_dev) > 1 suggests meaningful correlation
            CASE 
                WHEN tc.pts_std_dev > 0 AND ABS(tc.pts_diff) / tc.pts_std_dev >= 1.0 THEN 'significant'
                WHEN tc.pts_std_dev > 0 AND ABS(tc.pts_diff) / tc.pts_std_dev >= 0.5 THEN 'notable'
                ELSE 'weak'
            END as pts_significance,
            
            -- Correlation strength (absolute impact)
            CASE 
                WHEN ABS(tc.pts_diff) >= 5 THEN 'strong'
                WHEN ABS(tc.pts_diff) >= 3 THEN 'moderate'
                WHEN ABS(tc.pts_diff) >= 1.5 THEN 'mild'
                ELSE 'minimal'
            END as pts_correlation_strength,
            
            -- Direction
            CASE 
                WHEN tc.pts_diff > 0 THEN 'positive'
                WHEN tc.pts_diff < 0 THEN 'negative'
                ELSE 'neutral'
            END as pts_correlation_direction,
            
            -- Confidence score (0-100 based on sample size and consistency)
            LEAST(100, GREATEST(0,
                (tc.games_when_anchor_hits * 5) +  -- More games = more confidence
                (CASE WHEN ABS(tc.pts_diff) >= 3 THEN 20 ELSE 0 END) +  -- Larger diff = more confidence
                (CASE WHEN tc.pts_std_dev < 5 THEN 15 ELSE 0 END)  -- Lower variance = more confidence
            ))::INTEGER as confidence_score
            
        FROM teammate_correlations tc
    )
    
    -- ===========================================
    -- FINAL: Build comprehensive JSON response
    -- ===========================================
    SELECT jsonb_build_object(
        'version', '2.0',
        'generated_at', NOW(),
        
        -- Anchor player context
        'anchor_player', jsonb_build_object(
            'player_id', p_player_id,
            'player_name', v_anchor_name,
            'position', v_anchor_position,
            'team_id', v_anchor_team_id,
            'market', p_market,
            'line', p_line,
            'season', p_season
        ),
        
        -- Statistical summary with rigor
        'anchor_stats', (
            SELECT jsonb_build_object(
                'total_games', total_games,
                'games_hit', games_hit,
                'games_miss', games_miss,
                'hit_rate', hit_rate,
                'avg_stat', avg_stat,
                'avg_when_hit', avg_when_hit,
                'avg_when_miss', avg_when_miss,
                'std_dev', std_dev,
                'min', min_stat,
                'max', max_stat,
                'hits_last_5', hits_last_5,
                'splits', jsonb_build_object(
                    'home', jsonb_build_object('hit_rate', hit_rate_home),
                    'away', jsonb_build_object('hit_rate', hit_rate_away),
                    'back_to_back', jsonb_build_object('hit_rate', hit_rate_b2b),
                    'rested', jsonb_build_object('hit_rate', hit_rate_rest)
                ),
                'sample_quality', CASE 
                    WHEN total_games >= 15 AND games_hit >= 5 AND games_miss >= 5 THEN 'excellent'
                    WHEN total_games >= 10 AND games_hit >= 3 AND games_miss >= 3 THEN 'good'
                    WHEN total_games >= 5 THEN 'limited'
                    ELSE 'insufficient'
                END
            )
            FROM anchor_stats
        ),
        
        -- Teammate correlations (sorted by confidence & impact)
        'teammate_correlations', (
            SELECT COALESCE(jsonb_agg(
                jsonb_build_object(
                    'player_id', thr.player_id,
                    'player_name', thr.player_name,
                    'position', thr.position,
                    'sample', jsonb_build_object(
                        'total_games', thr.total_games_together,
                        'when_anchor_hits', thr.games_when_anchor_hits,
                        'when_anchor_misses', thr.games_when_anchor_misses,
                        'avg_minutes', thr.avg_minutes
                    ),
                    'confidence_score', thr.confidence_score,
                    'correlations', jsonb_build_object(
                        'pts', jsonb_build_object(
                            'overall', thr.pts_overall,
                            'when_hit', thr.pts_when_hit,
                            'when_miss', thr.pts_when_miss,
                            'diff', thr.pts_diff,
                            'std_dev', thr.pts_std_dev,
                            'significance', thr.pts_significance,
                            'strength', thr.pts_correlation_strength,
                            'direction', thr.pts_correlation_direction
                        ),
                        'reb', jsonb_build_object(
                            'overall', thr.reb_overall,
                            'when_hit', thr.reb_when_hit,
                            'when_miss', thr.reb_when_miss,
                            'diff', thr.reb_diff
                        ),
                        'ast', jsonb_build_object(
                            'overall', thr.ast_overall,
                            'when_hit', thr.ast_when_hit,
                            'when_miss', thr.ast_when_miss,
                            'diff', thr.ast_diff
                        ),
                        'fg3m', jsonb_build_object(
                            'overall', thr.fg3m_overall,
                            'when_hit', thr.fg3m_when_hit,
                            'when_miss', thr.fg3m_when_miss,
                            'diff', thr.fg3m_diff
                        ),
                        'pra', jsonb_build_object(
                            'overall', thr.pra_overall,
                            'when_hit', thr.pra_when_hit,
                            'when_miss', thr.pra_when_miss,
                            'diff', thr.pra_diff
                        )
                    )
                )
                ORDER BY thr.confidence_score DESC, ABS(thr.pts_diff) DESC
            ), '[]'::jsonb)
            FROM teammate_hit_rates thr
        ),
        
        -- Quick insights for UI
        'insights', jsonb_build_object(
            'strongest_positive', (
                SELECT jsonb_build_object(
                    'player_name', player_name,
                    'stat', 'pts',
                    'diff', pts_diff,
                    'confidence', confidence_score
                )
                FROM teammate_hit_rates
                WHERE pts_diff > 0
                ORDER BY pts_diff DESC
                LIMIT 1
            ),
            'strongest_negative', (
                SELECT jsonb_build_object(
                    'player_name', player_name,
                    'stat', 'pts',
                    'diff', pts_diff,
                    'confidence', confidence_score
                )
                FROM teammate_hit_rates
                WHERE pts_diff < 0
                ORDER BY pts_diff ASC
                LIMIT 1
            ),
            'most_reliable', (
                SELECT jsonb_build_object(
                    'player_name', player_name,
                    'confidence', confidence_score,
                    'games_together', total_games_together
                )
                FROM teammate_hit_rates
                ORDER BY confidence_score DESC
                LIMIT 1
            )
        ),
        
        -- Parlay suggestions (high confidence positive correlations)
        'parlay_suggestions', (
            SELECT COALESCE(jsonb_agg(
                jsonb_build_object(
                    'player_id', player_id,
                    'player_name', player_name,
                    'suggested_market', 'player_points',
                    'boost_when_anchor_hits', pts_diff,
                    'confidence', confidence_score,
                    'reasoning', 
                        player_name || ' averages ' || pts_when_hit || ' pts when ' || 
                        v_anchor_name || ' hits ' || p_line || '+ ' || 
                        REPLACE(p_market, 'player_', '') || 
                        ' (vs ' || pts_when_miss || ' when miss)'
                )
            ), '[]'::jsonb)
            FROM teammate_hit_rates
            WHERE pts_diff >= 2
              AND confidence_score >= 40
              AND pts_significance IN ('significant', 'notable')
            ORDER BY confidence_score DESC, pts_diff DESC
            LIMIT 3
        ),
        
        -- Warnings for users
        'warnings', (
            SELECT jsonb_agg(warning) FROM (
                SELECT 'Limited sample size - interpret with caution' as warning
                FROM anchor_stats WHERE total_games < 10
                UNION ALL
                SELECT 'Early season data may not reflect true patterns'
                WHERE p_season = '2025-26' AND (SELECT total_games FROM anchor_stats) < 15
                UNION ALL
                SELECT 'High variance in anchor stat - correlations may be unreliable'
                FROM anchor_stats WHERE std_dev > (SELECT avg_stat FROM anchor_stats) * 0.4
            ) w
        )
        
    ) INTO v_result;
    
    RETURN v_result;
END;
$$;

-- Grant access
GRANT EXECUTE ON FUNCTION get_player_correlations_v2(BIGINT, TEXT, NUMERIC, TEXT) TO authenticated;
GRANT EXECUTE ON FUNCTION get_player_correlations_v2(BIGINT, TEXT, NUMERIC, TEXT) TO anon;
GRANT EXECUTE ON FUNCTION get_player_correlations_v2(BIGINT, TEXT, NUMERIC, TEXT) TO service_role;

-- ============================================================
-- Example Response (Production Grade)
-- ============================================================
/*
{
  "version": "2.0",
  "generated_at": "2025-12-01T10:30:00Z",
  
  "anchor_player": {
    "player_id": 2544,
    "player_name": "LeBron James",
    "position": "SF",
    "market": "player_assists",
    "line": 6.5
  },
  
  "anchor_stats": {
    "total_games": 18,
    "games_hit": 13,
    "games_miss": 5,
    "hit_rate": 72.2,
    "avg_stat": 7.8,
    "std_dev": 2.34,
    "hits_last_5": 4,
    "splits": {
      "home": { "hit_rate": 80.0 },
      "away": { "hit_rate": 62.5 },
      "back_to_back": { "hit_rate": 60.0 },
      "rested": { "hit_rate": 76.9 }
    },
    "sample_quality": "good"
  },
  
  "teammate_correlations": [
    {
      "player_id": 203076,
      "player_name": "Anthony Davis",
      "position": "PF",
      "confidence_score": 75,
      "sample": {
        "total_games": 16,
        "when_anchor_hits": 12,
        "when_anchor_misses": 4,
        "avg_minutes": 35.2
      },
      "correlations": {
        "pts": {
          "overall": 25.2,
          "when_hit": 27.1,
          "when_miss": 21.5,
          "diff": 5.6,
          "std_dev": 5.8,
          "significance": "notable",
          "strength": "strong",
          "direction": "positive"
        }
      }
    }
  ],
  
  "insights": {
    "strongest_positive": {
      "player_name": "Anthony Davis",
      "stat": "pts",
      "diff": 5.6,
      "confidence": 75
    }
  },
  
  "parlay_suggestions": [
    {
      "player_id": 203076,
      "player_name": "Anthony Davis",
      "suggested_market": "player_points",
      "boost_when_anchor_hits": 5.6,
      "confidence": 75,
      "reasoning": "Anthony Davis averages 27.1 pts when LeBron James hits 6.5+ assists (vs 21.5 when miss)"
    }
  ],
  
  "warnings": [
    "Early season data may not reflect true patterns"
  ]
}
*/





