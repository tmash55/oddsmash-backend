-- ============================================================
-- RPC: Get Player Correlations V3 (With Game Filters & Hit Rates)
-- ============================================================
-- Shows actual hit rates for teammates when anchor player hits.
-- Supports last N games filter for recency.
--
-- Usage:
--   -- Last 20 games
--   SELECT * FROM get_player_correlations_v3(2544, 'player_assists', 6.5, 20);
--
--   -- Full season
--   SELECT * FROM get_player_correlations_v3(2544, 'player_assists', 6.5);
--
--   -- With specific teammate lines to check
--   SELECT * FROM get_player_correlations_v3(
--     2544, 'player_assists', 6.5, 20, '2025-26',
--     '[{"player_id": 203076, "market": "player_points", "line": 24.5}]'::jsonb
--   );
-- ============================================================

DROP FUNCTION IF EXISTS get_player_correlations_v3(BIGINT, TEXT, NUMERIC, INTEGER, TEXT, JSONB, INTEGER);

CREATE OR REPLACE FUNCTION get_player_correlations_v3(
    p_player_id BIGINT,
    p_market TEXT,
    p_line NUMERIC,
    p_last_n_games INTEGER DEFAULT NULL,  -- NULL = full season
    p_season TEXT DEFAULT '2025-26',
    p_teammate_lines JSONB DEFAULT NULL,  -- Optional: specific lines to check
    p_game_log_limit INTEGER DEFAULT 20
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
    -- STEP 1: Get anchor player's games (with optional limit)
    -- ===========================================
    anchor_games_raw AS (
        SELECT 
            bs.game_id,
            bs.game_date,
            bs.team_id,
            bs.opponent_team_id,
            bs.minutes,
            CASE WHEN bs.team_id = g.home_team_id THEN 'home' ELSE 'away' END as home_away,
            EXISTS (
                SELECT 1 FROM nba_player_box_scores prev 
                WHERE prev.player_id = p_player_id 
                AND prev.game_date = bs.game_date - INTERVAL '1 day'
                AND prev.season = p_season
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
            (bs.pts + bs.reb + bs.ast) as pra,
            ROW_NUMBER() OVER (ORDER BY bs.game_date DESC) as game_num
        FROM nba_player_box_scores bs
        LEFT JOIN nba_games_hr g ON bs.game_id = g.game_id
        WHERE bs.player_id = p_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 0
    ),
    
    -- Apply last N games filter
    anchor_games AS (
        SELECT * FROM anchor_games_raw
        WHERE p_last_n_games IS NULL OR game_num <= p_last_n_games
    ),
    
    -- Classify hit/miss
    anchor_classified AS (
        SELECT 
            *,
            CASE WHEN anchor_stat >= p_line THEN true ELSE false END as did_hit
        FROM anchor_games
    ),
    
    -- Baseline averages for anchor (used for self-correlation lines)
    anchor_baseline AS (
        SELECT
            ROUND(AVG(pts), 0) AS pts_line,
            ROUND(AVG(reb), 0) AS reb_line,
            ROUND(AVG(ast), 0) AS ast_line,
            ROUND(AVG(fg3m) * 2, 0) / 2.0 AS fg3m_line,
            ROUND(AVG(pra), 0) AS pra_line
        FROM anchor_classified
    ),
    
    -- ===========================================
    -- STEP 2: Summary stats for anchor
    -- ===========================================
    anchor_summary AS (
        SELECT 
            COUNT(*) as total_games,
            COUNT(*) FILTER (WHERE did_hit) as games_hit,
            COUNT(*) FILTER (WHERE NOT did_hit) as games_miss,
            ROUND(100.0 * COUNT(*) FILTER (WHERE did_hit) / NULLIF(COUNT(*), 0), 1) as hit_rate,
            ROUND(AVG(anchor_stat), 1) as avg_stat,
            
            -- Home/Away breakdown
            COUNT(*) FILTER (WHERE home_away = 'home') as home_games,
            COUNT(*) FILTER (WHERE did_hit AND home_away = 'home') as home_hits,
            COUNT(*) FILTER (WHERE home_away = 'away') as away_games,
            COUNT(*) FILTER (WHERE did_hit AND home_away = 'away') as away_hits,
            
            -- B2B breakdown
            COUNT(*) FILTER (WHERE is_back_to_back) as b2b_games,
            COUNT(*) FILTER (WHERE did_hit AND is_back_to_back) as b2b_hits,
            COUNT(*) FILTER (WHERE NOT is_back_to_back) as rest_games,
            COUNT(*) FILTER (WHERE did_hit AND NOT is_back_to_back) as rest_hits
        FROM anchor_classified
    ),
    
    -- Anchor self-correlation stats (how anchor's other markets behave)
    anchor_self AS (
        SELECT
            base.pts_line,
            base.reb_line,
            base.ast_line,
            base.fg3m_line,
            base.pra_line,
            games_when_hit,
            
            -- Points
            pts_avg_when_hit,
            pts_avg_when_miss,
            pts_diff,
            pts_hits_when_hit,
            
            -- Rebounds
            reb_avg_when_hit,
            reb_avg_when_miss,
            reb_diff,
            reb_hits_when_hit,
            
            -- Assists
            ast_avg_when_hit,
            ast_avg_when_miss,
            ast_diff,
            ast_hits_when_hit,
            
            -- Threes
            fg3m_avg_when_hit,
            fg3m_avg_when_miss,
            fg3m_diff,
            fg3m_hits_when_hit,
            
            -- PRA
            pra_avg_when_hit,
            pra_avg_when_miss,
            pra_diff,
            pra_hits_when_hit
        FROM anchor_baseline base
        CROSS JOIN LATERAL (
            SELECT
                COUNT(*) FILTER (WHERE did_hit) as games_when_hit,
                ROUND(AVG(pts) FILTER (WHERE did_hit), 1) as pts_avg_when_hit,
                ROUND(AVG(pts) FILTER (WHERE NOT did_hit), 1) as pts_avg_when_miss,
                ROUND(AVG(pts) FILTER (WHERE did_hit) - AVG(pts) FILTER (WHERE NOT did_hit), 1) as pts_diff,
                COUNT(*) FILTER (WHERE did_hit AND pts >= base.pts_line) as pts_hits_when_hit,
                
                ROUND(AVG(reb) FILTER (WHERE did_hit), 1) as reb_avg_when_hit,
                ROUND(AVG(reb) FILTER (WHERE NOT did_hit), 1) as reb_avg_when_miss,
                ROUND(AVG(reb) FILTER (WHERE did_hit) - AVG(reb) FILTER (WHERE NOT did_hit), 1) as reb_diff,
                COUNT(*) FILTER (WHERE did_hit AND reb >= base.reb_line) as reb_hits_when_hit,
                
                ROUND(AVG(ast) FILTER (WHERE did_hit), 1) as ast_avg_when_hit,
                ROUND(AVG(ast) FILTER (WHERE NOT did_hit), 1) as ast_avg_when_miss,
                ROUND(AVG(ast) FILTER (WHERE did_hit) - AVG(ast) FILTER (WHERE NOT did_hit), 1) as ast_diff,
                COUNT(*) FILTER (WHERE did_hit AND ast >= base.ast_line) as ast_hits_when_hit,
                
                ROUND(AVG(fg3m) FILTER (WHERE did_hit), 1) as fg3m_avg_when_hit,
                ROUND(AVG(fg3m) FILTER (WHERE NOT did_hit), 1) as fg3m_avg_when_miss,
                ROUND(AVG(fg3m) FILTER (WHERE did_hit) - AVG(fg3m) FILTER (WHERE NOT did_hit), 1) as fg3m_diff,
                COUNT(*) FILTER (WHERE did_hit AND fg3m >= base.fg3m_line) as fg3m_hits_when_hit,
                
                ROUND(AVG(pra) FILTER (WHERE did_hit), 1) as pra_avg_when_hit,
                ROUND(AVG(pra) FILTER (WHERE NOT did_hit), 1) as pra_avg_when_miss,
                ROUND(AVG(pra) FILTER (WHERE did_hit) - AVG(pra) FILTER (WHERE NOT did_hit), 1) as pra_diff,
                COUNT(*) FILTER (WHERE did_hit AND pra >= base.pra_line) as pra_hits_when_hit
            FROM anchor_classified ac
        ) stats
    ),
    
    anchor_self_json AS (
        SELECT jsonb_build_object(
            'points', jsonb_build_object(
                'avg_when_hit', pts_avg_when_hit,
                'avg_when_miss', pts_avg_when_miss,
                'diff', pts_diff,
                'hit_rate_when_anchor_hits', jsonb_build_object(
                    'line_used', pts_line - 0.5,
                    'times_hit', pts_hits_when_hit,
                    'games', games_when_hit,
                    'pct', ROUND(100.0 * pts_hits_when_hit / NULLIF(games_when_hit, 0), 0)
                )
            ),
            'rebounds', jsonb_build_object(
                'avg_when_hit', reb_avg_when_hit,
                'avg_when_miss', reb_avg_when_miss,
                'diff', reb_diff,
                'hit_rate_when_anchor_hits', jsonb_build_object(
                    'line_used', reb_line - 0.5,
                    'times_hit', reb_hits_when_hit,
                    'games', games_when_hit,
                    'pct', ROUND(100.0 * reb_hits_when_hit / NULLIF(games_when_hit, 0), 0)
                )
            ),
            'assists', jsonb_build_object(
                'avg_when_hit', ast_avg_when_hit,
                'avg_when_miss', ast_avg_when_miss,
                'diff', ast_diff,
                'hit_rate_when_anchor_hits', jsonb_build_object(
                    'line_used', ast_line - 0.5,
                    'times_hit', ast_hits_when_hit,
                    'games', games_when_hit,
                    'pct', ROUND(100.0 * ast_hits_when_hit / NULLIF(games_when_hit, 0), 0)
                )
            ),
            'threes', jsonb_build_object(
                'avg_when_hit', fg3m_avg_when_hit,
                'avg_when_miss', fg3m_avg_when_miss,
                'diff', fg3m_diff,
                'hit_rate_when_anchor_hits', jsonb_build_object(
                    'line_used', fg3m_line,
                    'times_hit', fg3m_hits_when_hit,
                    'games', games_when_hit,
                    'pct', ROUND(100.0 * fg3m_hits_when_hit / NULLIF(games_when_hit, 0), 0)
                )
            ),
            'pra', jsonb_build_object(
                'avg_when_hit', pra_avg_when_hit,
                'avg_when_miss', pra_avg_when_miss,
                'diff', pra_diff,
                'hit_rate_when_anchor_hits', jsonb_build_object(
                    'line_used', pra_line - 0.5,
                    'times_hit', pra_hits_when_hit,
                    'games', games_when_hit,
                    'pct', ROUND(100.0 * pra_hits_when_hit / NULLIF(games_when_hit, 0), 0)
                )
            )
        ) AS self_json
        FROM anchor_self
    ),
    
    -- ===========================================
    -- STEP 3: Get teammate box scores for games anchor played
    -- ===========================================
    teammate_games AS (
        SELECT 
            bs.player_id,
            bs.game_id,
            p.name as player_name,
            COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT) as position,
            bs.pts, bs.reb, bs.ast, bs.fg3m, bs.stl, bs.blk,
            bs.tov,
            (bs.pts + bs.reb + bs.ast) as pra,
            (bs.pts + bs.reb) as pr,
            (bs.pts + bs.ast) as pa,
            (bs.reb + bs.ast) as ra,
            (bs.blk + bs.stl) as bs_combo,
            bs.minutes,
            ac.did_hit as anchor_hit,
            ac.home_away,
            ac.is_back_to_back,
            ac.game_date
        FROM nba_player_box_scores bs
        JOIN nba_players_hr p ON bs.player_id = p.nba_player_id
        JOIN anchor_classified ac ON bs.game_id = ac.game_id
        WHERE bs.team_id = v_anchor_team_id
          AND bs.player_id != p_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 5
    ),
    
    -- ===========================================
    -- STEP 4: Calculate teammate correlations with HIT RATES
    -- ===========================================
    teammate_correlations AS (
        SELECT 
            tg.player_id,
            tg.player_name,
            tg.position,
            
            -- Overall stats
            COUNT(*) as total_games_together,
            ROUND(AVG(tg.pts), 1) as pts_avg,
            ROUND(AVG(tg.reb), 1) as reb_avg,
            ROUND(AVG(tg.ast), 1) as ast_avg,
            ROUND(AVG(tg.fg3m), 1) as fg3m_avg,
            ROUND(AVG(tg.stl), 1) as stl_avg,
            ROUND(AVG(tg.blk), 1) as blk_avg,
            ROUND(AVG(tg.tov), 1) as tov_avg,
            ROUND(AVG(tg.pra), 1) as pra_avg,
            ROUND(AVG(tg.pr), 1) as pr_avg,
            ROUND(AVG(tg.pa), 1) as pa_avg,
            ROUND(AVG(tg.ra), 1) as ra_avg,
            ROUND(AVG(tg.bs_combo), 1) as bs_avg,
            ROUND(AVG(tg.minutes), 1) as minutes_avg,
            
            -- When anchor HITS
            COUNT(*) FILTER (WHERE anchor_hit) as games_when_anchor_hits,
            ROUND(AVG(tg.pts) FILTER (WHERE anchor_hit), 1) as pts_when_hit,
            ROUND(AVG(tg.reb) FILTER (WHERE anchor_hit), 1) as reb_when_hit,
            ROUND(AVG(tg.ast) FILTER (WHERE anchor_hit), 1) as ast_when_hit,
            ROUND(AVG(tg.fg3m) FILTER (WHERE anchor_hit), 1) as fg3m_when_hit,
            ROUND(AVG(tg.stl) FILTER (WHERE anchor_hit), 1) as stl_when_hit,
            ROUND(AVG(tg.blk) FILTER (WHERE anchor_hit), 1) as blk_when_hit,
            ROUND(AVG(tg.tov) FILTER (WHERE anchor_hit), 1) as tov_when_hit,
            ROUND(AVG(tg.pra) FILTER (WHERE anchor_hit), 1) as pra_when_hit,
            ROUND(AVG(tg.pr) FILTER (WHERE anchor_hit), 1) as pr_when_hit,
            ROUND(AVG(tg.pa) FILTER (WHERE anchor_hit), 1) as pa_when_hit,
            ROUND(AVG(tg.ra) FILTER (WHERE anchor_hit), 1) as ra_when_hit,
            ROUND(AVG(tg.bs_combo) FILTER (WHERE anchor_hit), 1) as bs_when_hit,
            
            -- When anchor MISSES
            COUNT(*) FILTER (WHERE NOT anchor_hit) as games_when_anchor_misses,
            ROUND(AVG(tg.pts) FILTER (WHERE NOT anchor_hit), 1) as pts_when_miss,
            ROUND(AVG(tg.reb) FILTER (WHERE NOT anchor_hit), 1) as reb_when_miss,
            ROUND(AVG(tg.ast) FILTER (WHERE NOT anchor_hit), 1) as ast_when_miss,
            ROUND(AVG(tg.fg3m) FILTER (WHERE NOT anchor_hit), 1) as fg3m_when_miss,
            ROUND(AVG(tg.stl) FILTER (WHERE NOT anchor_hit), 1) as stl_when_miss,
            ROUND(AVG(tg.blk) FILTER (WHERE NOT anchor_hit), 1) as blk_when_miss,
            ROUND(AVG(tg.tov) FILTER (WHERE NOT anchor_hit), 1) as tov_when_miss,
            ROUND(AVG(tg.pra) FILTER (WHERE NOT anchor_hit), 1) as pra_when_miss,
            ROUND(AVG(tg.pr) FILTER (WHERE NOT anchor_hit), 1) as pr_when_miss,
            ROUND(AVG(tg.pa) FILTER (WHERE NOT anchor_hit), 1) as pa_when_miss,
            ROUND(AVG(tg.ra) FILTER (WHERE NOT anchor_hit), 1) as ra_when_miss,
            ROUND(AVG(tg.bs_combo) FILTER (WHERE NOT anchor_hit), 1) as bs_when_miss,
            
            -- Diffs
            ROUND(AVG(tg.pts) FILTER (WHERE anchor_hit) - AVG(tg.pts) FILTER (WHERE NOT anchor_hit), 1) as pts_diff,
            ROUND(AVG(tg.reb) FILTER (WHERE anchor_hit) - AVG(tg.reb) FILTER (WHERE NOT anchor_hit), 1) as reb_diff,
            ROUND(AVG(tg.ast) FILTER (WHERE anchor_hit) - AVG(tg.ast) FILTER (WHERE NOT anchor_hit), 1) as ast_diff,
            ROUND(AVG(tg.fg3m) FILTER (WHERE anchor_hit) - AVG(tg.fg3m) FILTER (WHERE NOT anchor_hit), 1) as fg3m_diff,
            ROUND(AVG(tg.stl) FILTER (WHERE anchor_hit) - AVG(tg.stl) FILTER (WHERE NOT anchor_hit), 1) as stl_diff,
            ROUND(AVG(tg.blk) FILTER (WHERE anchor_hit) - AVG(tg.blk) FILTER (WHERE NOT anchor_hit), 1) as blk_diff,
            ROUND(AVG(tg.tov) FILTER (WHERE anchor_hit) - AVG(tg.tov) FILTER (WHERE NOT anchor_hit), 1) as tov_diff,
            ROUND(AVG(tg.pra) FILTER (WHERE anchor_hit) - AVG(tg.pra) FILTER (WHERE NOT anchor_hit), 1) as pra_diff,
            ROUND(AVG(tg.pr) FILTER (WHERE anchor_hit) - AVG(tg.pr) FILTER (WHERE NOT anchor_hit), 1) as pr_diff,
            ROUND(AVG(tg.pa) FILTER (WHERE anchor_hit) - AVG(tg.pa) FILTER (WHERE NOT anchor_hit), 1) as pa_diff,
            ROUND(AVG(tg.ra) FILTER (WHERE anchor_hit) - AVG(tg.ra) FILTER (WHERE NOT anchor_hit), 1) as ra_diff,
            ROUND(AVG(tg.bs_combo) FILTER (WHERE anchor_hit) - AVG(tg.bs_combo) FILTER (WHERE NOT anchor_hit), 1) as bs_diff,
            
            -- ===========================================
            -- HIT RATES against teammate's average as proxy line
            -- ===========================================
            -- Points: How often does teammate hit their own average when anchor hits?
            COUNT(*) FILTER (WHERE anchor_hit AND tg.pts >= (
                SELECT ROUND(AVG(pts), 0) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as pts_hits_when_anchor_hits,
            
            -- Rebounds hit rate when anchor hits
            COUNT(*) FILTER (WHERE anchor_hit AND tg.reb >= (
                SELECT ROUND(AVG(reb), 0) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as reb_hits_when_anchor_hits,
            
            -- Assists hit rate when anchor hits  
            COUNT(*) FILTER (WHERE anchor_hit AND tg.ast >= (
                SELECT ROUND(AVG(ast), 0) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as ast_hits_when_anchor_hits,
            -- Threes
            COUNT(*) FILTER (WHERE anchor_hit AND tg.fg3m >= (
                SELECT ROUND(AVG(fg3m), 1) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as fg3_hits_when_anchor_hits,
            -- Steals
            COUNT(*) FILTER (WHERE anchor_hit AND tg.stl >= (
                SELECT ROUND(AVG(stl), 1) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as stl_hits_when_anchor_hits,
            -- Blocks
            COUNT(*) FILTER (WHERE anchor_hit AND tg.blk >= (
                SELECT ROUND(AVG(blk), 1) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as blk_hits_when_anchor_hits,
            -- Turnovers (lower better, so <= avg)
            COUNT(*) FILTER (WHERE anchor_hit AND tg.tov <= (
                SELECT ROUND(AVG(tov), 1) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as tov_hits_when_anchor_hits,
            -- Combo props
            COUNT(*) FILTER (WHERE anchor_hit AND tg.pra >= (
                SELECT ROUND(AVG(pra), 0) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as pra_hits_when_anchor_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND tg.pr >= (
                SELECT ROUND(AVG(pr), 0) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as pr_hits_when_anchor_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND tg.pa >= (
                SELECT ROUND(AVG(pa), 0) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as pa_hits_when_anchor_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND tg.ra >= (
                SELECT ROUND(AVG(ra), 0) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as ra_hits_when_anchor_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND tg.bs_combo >= (
                SELECT ROUND(AVG(bs_combo), 1) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as bs_hits_when_anchor_hits,
            
            -- Home/Away splits
            COUNT(*) FILTER (WHERE anchor_hit AND home_away = 'home') as hits_at_home,
            COUNT(*) FILTER (WHERE anchor_hit AND home_away = 'away') as hits_on_road
            
        FROM teammate_games tg
        GROUP BY tg.player_id, tg.player_name, tg.position
        HAVING COUNT(*) >= 5
           AND COUNT(*) FILTER (WHERE anchor_hit) >= 2
    ),
    
    -- ===========================================
    -- STEP 5: Calculate actual hit rates with common lines
    -- ===========================================
    teammate_with_hit_rates AS (
        SELECT 
            tc.*,
            -- Hit rate calculations (games hit / games when anchor hits)
            ROUND(100.0 * tc.pts_hits_when_anchor_hits / NULLIF(tc.games_when_anchor_hits, 0), 0) as pts_hit_rate_when_anchor_hits,
            ROUND(100.0 * tc.reb_hits_when_anchor_hits / NULLIF(tc.games_when_anchor_hits, 0), 0) as reb_hit_rate_when_anchor_hits,
            ROUND(100.0 * tc.ast_hits_when_anchor_hits / NULLIF(tc.games_when_anchor_hits, 0), 0) as ast_hit_rate_when_anchor_hits,
            ROUND(100.0 * tc.fg3_hits_when_anchor_hits / NULLIF(tc.games_when_anchor_hits, 0), 0) as fg3_hit_rate_when_anchor_hits,
            ROUND(100.0 * tc.stl_hits_when_anchor_hits / NULLIF(tc.games_when_anchor_hits, 0), 0) as stl_hit_rate_when_anchor_hits,
            ROUND(100.0 * tc.blk_hits_when_anchor_hits / NULLIF(tc.games_when_anchor_hits, 0), 0) as blk_hit_rate_when_anchor_hits,
            ROUND(100.0 * tc.tov_hits_when_anchor_hits / NULLIF(tc.games_when_anchor_hits, 0), 0) as tov_hit_rate_when_anchor_hits,
            ROUND(100.0 * tc.pra_hits_when_anchor_hits / NULLIF(tc.games_when_anchor_hits, 0), 0) as pra_hit_rate_when_anchor_hits,
            ROUND(100.0 * tc.pr_hits_when_anchor_hits / NULLIF(tc.games_when_anchor_hits, 0), 0) as pr_hit_rate_when_anchor_hits,
            ROUND(100.0 * tc.pa_hits_when_anchor_hits / NULLIF(tc.games_when_anchor_hits, 0), 0) as pa_hit_rate_when_anchor_hits,
            ROUND(100.0 * tc.ra_hits_when_anchor_hits / NULLIF(tc.games_when_anchor_hits, 0), 0) as ra_hit_rate_when_anchor_hits,
            ROUND(100.0 * tc.bs_hits_when_anchor_hits / NULLIF(tc.games_when_anchor_hits, 0), 0) as bs_hit_rate_when_anchor_hits,
            
            -- Correlation strength
            CASE 
                WHEN ABS(tc.pts_diff) >= 5 THEN 'strong'
                WHEN ABS(tc.pts_diff) >= 2.5 THEN 'moderate'
                ELSE 'weak'
            END as pts_strength
        FROM teammate_correlations tc
    )
    
    -- ===========================================
    -- FINAL: Build JSON response
    -- ===========================================
    SELECT jsonb_build_object(
        'version', '3.0',
        'filters', jsonb_build_object(
            'last_n_games', p_last_n_games,
            'season', p_season,
            'is_filtered', p_last_n_games IS NOT NULL
        ),
        
        'anchor_player', jsonb_build_object(
            'player_id', p_player_id,
            'player_name', v_anchor_name,
            'position', v_anchor_position,
            'team_id', v_anchor_team_id,
            'market', p_market,
            'line', p_line
        ),
        
        'anchor_performance', (
            SELECT jsonb_build_object(
                'games_analyzed', total_games,
                'times_hit', games_hit,
                'times_missed', games_miss,
                'hit_rate', hit_rate,
                'avg_stat', avg_stat,
                'display', games_hit || '/' || total_games || ' (' || hit_rate || '%)',
                
                'splits', jsonb_build_object(
                    'home', jsonb_build_object(
                        'games', home_games,
                        'hits', home_hits,
                        'hit_rate', ROUND(100.0 * home_hits / NULLIF(home_games, 0), 0),
                        'display', home_hits || '/' || home_games
                    ),
                    'away', jsonb_build_object(
                        'games', away_games,
                        'hits', away_hits,
                        'hit_rate', ROUND(100.0 * away_hits / NULLIF(away_games, 0), 0),
                        'display', away_hits || '/' || away_games
                    ),
                    'back_to_back', jsonb_build_object(
                        'games', b2b_games,
                        'hits', b2b_hits,
                        'hit_rate', ROUND(100.0 * b2b_hits / NULLIF(b2b_games, 0), 0),
                        'display', b2b_hits || '/' || b2b_games
                    ),
                    'rested', jsonb_build_object(
                        'games', rest_games,
                        'hits', rest_hits,
                        'hit_rate', ROUND(100.0 * rest_hits / NULLIF(rest_games, 0), 0),
                        'display', rest_hits || '/' || rest_games
                    )
                )
            )
            FROM anchor_summary
        ),
        
        'teammate_correlations', (
            SELECT COALESCE(jsonb_agg(
                jsonb_build_object(
                    'player_id', thr.player_id,
                    'player_name', thr.player_name,
                    'position', thr.position,
                    'minutes_avg', thr.minutes_avg,
                    
                    'sample', jsonb_build_object(
                        'total_games', thr.total_games_together,
                        'when_anchor_hits', thr.games_when_anchor_hits,
                        'when_anchor_misses', thr.games_when_anchor_misses
                    ),
                    
                    'points', jsonb_build_object(
                        'avg_overall', thr.pts_avg,
                        'avg_when_hit', thr.pts_when_hit,
                        'avg_when_miss', thr.pts_when_miss,
                        'diff', thr.pts_diff,
                        'strength', thr.pts_strength,
                        -- THE KEY DATA: actual hit rate
                        'hit_rate_when_anchor_hits', jsonb_build_object(
                            'line_used', ROUND(thr.pts_avg, 0) - 0.5,  -- Use avg as proxy line
                            'times_hit', thr.pts_hits_when_anchor_hits,
                            'games', thr.games_when_anchor_hits,
                            'pct', thr.pts_hit_rate_when_anchor_hits,
                            'display', thr.pts_hits_when_anchor_hits || '/' || thr.games_when_anchor_hits || 
                                       ' (' || thr.pts_hit_rate_when_anchor_hits || '%)'
                        )
                    ),
                    
                    'rebounds', jsonb_build_object(
                        'avg_overall', thr.reb_avg,
                        'avg_when_hit', thr.reb_when_hit,
                        'avg_when_miss', thr.reb_when_miss,
                        'diff', thr.reb_diff,
                        'hit_rate_when_anchor_hits', jsonb_build_object(
                            'line_used', ROUND(thr.reb_avg, 0) - 0.5,
                            'times_hit', thr.reb_hits_when_anchor_hits,
                            'games', thr.games_when_anchor_hits,
                            'pct', thr.reb_hit_rate_when_anchor_hits,
                            'display', thr.reb_hits_when_anchor_hits || '/' || thr.games_when_anchor_hits
                        )
                    ),
                    
                    'assists', jsonb_build_object(
                        'avg_overall', thr.ast_avg,
                        'avg_when_hit', thr.ast_when_hit,
                        'avg_when_miss', thr.ast_when_miss,
                        'diff', thr.ast_diff,
                        'hit_rate_when_anchor_hits', jsonb_build_object(
                            'line_used', ROUND(thr.ast_avg, 0) - 0.5,
                            'times_hit', thr.ast_hits_when_anchor_hits,
                            'games', thr.games_when_anchor_hits,
                            'pct', thr.ast_hit_rate_when_anchor_hits,
                            'display', thr.ast_hits_when_anchor_hits || '/' || thr.games_when_anchor_hits
                        )
                    ),
                    
                    'pra', jsonb_build_object(
                        'avg_overall', thr.pra_avg,
                        'avg_when_hit', thr.pra_when_hit,
                        'avg_when_miss', thr.pra_when_miss,
                        'diff', thr.pra_diff,
                        'hit_rate_when_anchor_hits', jsonb_build_object(
                            'line_used', ROUND(thr.pra_avg, 0) - 0.5,
                            'times_hit', thr.pra_hits_when_anchor_hits,
                            'games', thr.games_when_anchor_hits,
                            'pct', thr.pra_hit_rate_when_anchor_hits,
                            'display', thr.pra_hits_when_anchor_hits || '/' || thr.games_when_anchor_hits
                        )
                    ),
                    
                    'threes', jsonb_build_object(
                        'avg_overall', thr.fg3m_avg,
                        'avg_when_hit', thr.fg3m_when_hit,
                        'avg_when_miss', thr.fg3m_when_miss,
                        'diff', thr.fg3m_diff,
                        'hit_rate_when_anchor_hits', jsonb_build_object(
                            'line_used', ROUND(thr.fg3m_avg * 2, 0) / 2.0,
                            'times_hit', thr.fg3_hits_when_anchor_hits,
                            'games', thr.games_when_anchor_hits,
                            'pct', thr.fg3_hit_rate_when_anchor_hits,
                            'display', thr.fg3_hits_when_anchor_hits || '/' || thr.games_when_anchor_hits
                        )
                    ),
                    
                    'steals', jsonb_build_object(
                        'avg_overall', thr.stl_avg,
                        'avg_when_hit', thr.stl_when_hit,
                        'avg_when_miss', thr.stl_when_miss,
                        'diff', thr.stl_diff,
                        'hit_rate_when_anchor_hits', jsonb_build_object(
                            'line_used', ROUND(thr.stl_avg * 2, 0) / 2.0,
                            'times_hit', thr.stl_hits_when_anchor_hits,
                            'games', thr.games_when_anchor_hits,
                            'pct', thr.stl_hit_rate_when_anchor_hits,
                            'display', thr.stl_hits_when_anchor_hits || '/' || thr.games_when_anchor_hits
                        )
                    ),
                    
                    'blocks', jsonb_build_object(
                        'avg_overall', thr.blk_avg,
                        'avg_when_hit', thr.blk_when_hit,
                        'avg_when_miss', thr.blk_when_miss,
                        'diff', thr.blk_diff,
                        'hit_rate_when_anchor_hits', jsonb_build_object(
                            'line_used', ROUND(thr.blk_avg * 2, 0) / 2.0,
                            'times_hit', thr.blk_hits_when_anchor_hits,
                            'games', thr.games_when_anchor_hits,
                            'pct', thr.blk_hit_rate_when_anchor_hits,
                            'display', thr.blk_hits_when_anchor_hits || '/' || thr.games_when_anchor_hits
                        )
                    ),
                    
                    'turnovers', jsonb_build_object(
                        'avg_overall', thr.tov_avg,
                        'avg_when_hit', thr.tov_when_hit,
                        'avg_when_miss', thr.tov_when_miss,
                        'diff', thr.tov_diff,
                        'direction', 'lower_is_better',
                        'hit_rate_when_anchor_hits', jsonb_build_object(
                            'line_used', ROUND(thr.tov_avg, 0) - 0.5,
                            'times_hit', thr.tov_hits_when_anchor_hits,
                            'games', thr.games_when_anchor_hits,
                            'pct', thr.tov_hit_rate_when_anchor_hits,
                            'display', thr.tov_hits_when_anchor_hits || '/' || thr.games_when_anchor_hits
                        )
                    ),
                    
                    'points_rebounds', jsonb_build_object(
                        'avg_overall', thr.pr_avg,
                        'avg_when_hit', thr.pr_when_hit,
                        'avg_when_miss', thr.pr_when_miss,
                        'diff', thr.pr_diff,
                        'hit_rate_when_anchor_hits', jsonb_build_object(
                            'line_used', ROUND(thr.pr_avg, 0) - 0.5,
                            'times_hit', thr.pr_hits_when_anchor_hits,
                            'games', thr.games_when_anchor_hits,
                            'pct', thr.pr_hit_rate_when_anchor_hits,
                            'display', thr.pr_hits_when_anchor_hits || '/' || thr.games_when_anchor_hits
                        )
                    ),
                    
                    'points_assists', jsonb_build_object(
                        'avg_overall', thr.pa_avg,
                        'avg_when_hit', thr.pa_when_hit,
                        'avg_when_miss', thr.pa_when_miss,
                        'diff', thr.pa_diff,
                        'hit_rate_when_anchor_hits', jsonb_build_object(
                            'line_used', ROUND(thr.pa_avg, 0) - 0.5,
                            'times_hit', thr.pa_hits_when_anchor_hits,
                            'games', thr.games_when_anchor_hits,
                            'pct', thr.pa_hit_rate_when_anchor_hits,
                            'display', thr.pa_hits_when_anchor_hits || '/' || thr.games_when_anchor_hits
                        )
                    ),
                    
                    'rebounds_assists', jsonb_build_object(
                        'avg_overall', thr.ra_avg,
                        'avg_when_hit', thr.ra_when_hit,
                        'avg_when_miss', thr.ra_when_miss,
                        'diff', thr.ra_diff,
                        'hit_rate_when_anchor_hits', jsonb_build_object(
                            'line_used', ROUND(thr.ra_avg, 0) - 0.5,
                            'times_hit', thr.ra_hits_when_anchor_hits,
                            'games', thr.games_when_anchor_hits,
                            'pct', thr.ra_hit_rate_when_anchor_hits,
                            'display', thr.ra_hits_when_anchor_hits || '/' || thr.games_when_anchor_hits
                        )
                    ),
                    
                    'blocks_steals', jsonb_build_object(
                        'avg_overall', thr.bs_avg,
                        'avg_when_hit', thr.bs_when_hit,
                        'avg_when_miss', thr.bs_when_miss,
                        'diff', thr.bs_diff,
                        'hit_rate_when_anchor_hits', jsonb_build_object(
                            'line_used', ROUND(thr.bs_avg * 2, 0) / 2.0,
                            'times_hit', thr.bs_hits_when_anchor_hits,
                            'games', thr.games_when_anchor_hits,
                            'pct', thr.bs_hit_rate_when_anchor_hits,
                            'display', thr.bs_hits_when_anchor_hits || '/' || thr.games_when_anchor_hits
                        )
                    ),
                    
                    'game_logs', COALESCE((
                        SELECT jsonb_agg(row_to_json(gl))
                        FROM (
                            SELECT 
                                tg2.game_id,
                                tg2.game_date,
                                tg2.anchor_hit,
                                tg2.home_away,
                                tg2.is_back_to_back,
                                jsonb_build_object(
                                    'pts', tg2.pts,
                                    'reb', tg2.reb,
                                    'ast', tg2.ast,
                                    'fg3m', tg2.fg3m,
                                    'stl', tg2.stl,
                                    'blk', tg2.blk,
                                    'tov', tg2.tov,
                                    'pra', tg2.pra,
                                    'pr', tg2.pr,
                                    'pa', tg2.pa,
                                    'ra', tg2.ra,
                                    'bs', tg2.bs_combo,
                                    'minutes', tg2.minutes
                                ) AS stats
                            FROM teammate_games tg2
                            WHERE tg2.player_id = thr.player_id
                            ORDER BY tg2.game_date DESC
                            LIMIT p_game_log_limit
                        ) gl
                    ), '[]'::jsonb)
                )
                ORDER BY thr.games_when_anchor_hits DESC, ABS(thr.pts_diff) DESC
            ), '[]'::jsonb)
            FROM teammate_with_hit_rates thr
        ),
        
        -- Quick headline for UI
        'headline', (
            SELECT jsonb_build_object(
                'anchor', v_anchor_name || ' hit ' || p_line || '+ ' || REPLACE(p_market, 'player_', '') ||
                          ' in ' || games_hit || '/' || total_games || ' games (' || hit_rate || '%)',
                'top_teammate', (
                    SELECT player_name || ' averaged ' || pts_when_hit || ' pts in those ' || 
                           games_when_anchor_hits || ' games'
                    FROM teammate_with_hit_rates
                    ORDER BY games_when_anchor_hits DESC
                    LIMIT 1
                )
            )
            FROM anchor_summary
        ),
        
        'anchor_self_correlations', (SELECT self_json FROM anchor_self_json)
        
    ) INTO v_result;

    RETURN v_result;
END;
$$;

-- ============================================================
-- RPC: Get Player Correlations (Live Odds Version)
-- ============================================================
DROP FUNCTION IF EXISTS get_player_correlations_with_odds(BIGINT, BIGINT, TEXT, INTEGER, TEXT, TEXT[], INTEGER);

CREATE OR REPLACE FUNCTION get_player_correlations_with_odds(
    p_game_id BIGINT,
    p_anchor_player_id BIGINT,
    p_anchor_market TEXT,
    p_last_n_games INTEGER DEFAULT NULL,
    p_season TEXT DEFAULT '2025-26',
    p_include_teammate_markets TEXT[] DEFAULT NULL,
    p_game_log_limit INTEGER DEFAULT 20
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_result JSONB;
    v_anchor RECORD;
    v_anchor_line NUMERIC;
    v_anchor_team_id BIGINT;
    v_markets TEXT[];
BEGIN
    IF p_include_teammate_markets IS NULL OR array_length(p_include_teammate_markets, 1) IS NULL THEN
        v_markets := ARRAY[
            'player_points',
            'player_rebounds',
            'player_assists',
            'player_threes_made',
            'player_steals',
            'player_blocks',
            'player_turnovers',
            'player_points_rebounds_assists',
            'player_points_rebounds',
            'player_points_assists',
            'player_rebounds_assists',
            'player_blocks_steals'
        ]::TEXT[];
    ELSE
        v_markets := p_include_teammate_markets;
    END IF;

    SELECT
        hr.*,
        p.name AS player_name,
        COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT) AS player_position
    INTO v_anchor
    FROM nba_hit_rate_profiles hr
    JOIN nba_players_hr p ON p.nba_player_id = hr.player_id
    WHERE hr.game_id = p_game_id
      AND hr.player_id = p_anchor_player_id
      AND hr.market = p_anchor_market
    LIMIT 1;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'No hit rate profile found for player % (market %, game %)', p_anchor_player_id, p_anchor_market, p_game_id;
    END IF;

    IF v_anchor.line IS NULL THEN
        RAISE EXCEPTION 'Hit rate profile missing line for player % (market %, game %)', p_anchor_player_id, p_anchor_market, p_game_id;
    END IF;

    v_anchor_line := v_anchor.line;
    v_anchor_team_id := v_anchor.team_id;

    WITH
    anchor_games_raw AS (
        SELECT
            bs.game_id,
            bs.game_date,
            bs.team_id,
            bs.opponent_team_id,
            bs.minutes,
            CASE WHEN bs.team_id = g.home_team_id THEN 'home' ELSE 'away' END as home_away,
            EXISTS (
                SELECT 1 FROM nba_player_box_scores prev
                WHERE prev.player_id = p_anchor_player_id
                  AND prev.game_date = bs.game_date - INTERVAL '1 day'
                  AND prev.season = p_season
            ) as is_back_to_back,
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
            bs.pts, bs.reb, bs.ast, bs.fg3m, bs.stl, bs.blk,
            (bs.pts + bs.reb + bs.ast) as pra,
            ROW_NUMBER() OVER (ORDER BY bs.game_date DESC) as game_num
        FROM nba_player_box_scores bs
        LEFT JOIN nba_games_hr g ON bs.game_id = g.game_id
        WHERE bs.player_id = p_anchor_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 0
    ),
    anchor_games AS (
        SELECT * FROM anchor_games_raw
        WHERE p_last_n_games IS NULL OR game_num <= p_last_n_games
    ),
    anchor_classified AS (
        SELECT
            *,
            CASE WHEN anchor_stat >= v_anchor_line THEN true ELSE false END as did_hit
        FROM anchor_games
    ),
    anchor_baseline AS (
        SELECT
            ROUND(AVG(pts), 0) AS pts_line,
            ROUND(AVG(reb), 0) AS reb_line,
            ROUND(AVG(ast), 0) AS ast_line,
            ROUND(AVG(fg3m) * 2, 0) / 2.0 AS fg3m_line,
            ROUND(AVG(pra), 0) AS pra_line
        FROM anchor_classified
    ),
    anchor_summary AS (
        SELECT
            COUNT(*) as total_games,
            COUNT(*) FILTER (WHERE did_hit) as games_hit,
            COUNT(*) FILTER (WHERE NOT did_hit) as games_miss,
            ROUND(100.0 * COUNT(*) FILTER (WHERE did_hit) / NULLIF(COUNT(*), 0), 1) as hit_rate,
            ROUND(AVG(anchor_stat), 1) as avg_stat,
            COUNT(*) FILTER (WHERE home_away = 'home') as home_games,
            COUNT(*) FILTER (WHERE did_hit AND home_away = 'home') as home_hits,
            COUNT(*) FILTER (WHERE home_away = 'away') as away_games,
            COUNT(*) FILTER (WHERE did_hit AND home_away = 'away') as away_hits,
            COUNT(*) FILTER (WHERE is_back_to_back) as b2b_games,
            COUNT(*) FILTER (WHERE did_hit AND is_back_to_back) as b2b_hits,
            COUNT(*) FILTER (WHERE NOT is_back_to_back) as rest_games,
            COUNT(*) FILTER (WHERE did_hit AND NOT is_back_to_back) as rest_hits
        FROM anchor_classified
    ),
    anchor_self AS (
        SELECT
            base.pts_line,
            base.reb_line,
            base.ast_line,
            base.fg3m_line,
            base.pra_line,
            games_when_hit,
            pts_avg_when_hit,
            pts_avg_when_miss,
            pts_diff,
            pts_hits_when_hit,
            reb_avg_when_hit,
            reb_avg_when_miss,
            reb_diff,
            reb_hits_when_hit,
            ast_avg_when_hit,
            ast_avg_when_miss,
            ast_diff,
            ast_hits_when_hit,
            fg3m_avg_when_hit,
            fg3m_avg_when_miss,
            fg3m_diff,
            fg3m_hits_when_hit,
            pra_avg_when_hit,
            pra_avg_when_miss,
            pra_diff,
            pra_hits_when_hit
        FROM anchor_baseline base
        CROSS JOIN LATERAL (
            SELECT
                COUNT(*) FILTER (WHERE did_hit) as games_when_hit,
                ROUND(AVG(pts) FILTER (WHERE did_hit), 1) as pts_avg_when_hit,
                ROUND(AVG(pts) FILTER (WHERE NOT did_hit), 1) as pts_avg_when_miss,
                ROUND(AVG(pts) FILTER (WHERE did_hit) - AVG(pts) FILTER (WHERE NOT did_hit), 1) as pts_diff,
                COUNT(*) FILTER (WHERE did_hit AND pts >= base.pts_line) as pts_hits_when_hit,
                ROUND(AVG(reb) FILTER (WHERE did_hit), 1) as reb_avg_when_hit,
                ROUND(AVG(reb) FILTER (WHERE NOT did_hit), 1) as reb_avg_when_miss,
                ROUND(AVG(reb) FILTER (WHERE did_hit) - AVG(reb) FILTER (WHERE NOT did_hit), 1) as reb_diff,
                COUNT(*) FILTER (WHERE did_hit AND reb >= base.reb_line) as reb_hits_when_hit,
                ROUND(AVG(ast) FILTER (WHERE did_hit), 1) as ast_avg_when_hit,
                ROUND(AVG(ast) FILTER (WHERE NOT did_hit), 1) as ast_avg_when_miss,
                ROUND(AVG(ast) FILTER (WHERE did_hit) - AVG(ast) FILTER (WHERE NOT did_hit), 1) as ast_diff,
                COUNT(*) FILTER (WHERE did_hit AND ast >= base.ast_line) as ast_hits_when_hit,
                ROUND(AVG(fg3m) FILTER (WHERE did_hit), 1) as fg3m_avg_when_hit,
                ROUND(AVG(fg3m) FILTER (WHERE NOT did_hit), 1) as fg3m_avg_when_miss,
                ROUND(AVG(fg3m) FILTER (WHERE did_hit) - AVG(fg3m) FILTER (WHERE NOT did_hit), 1) as fg3m_diff,
                COUNT(*) FILTER (WHERE did_hit AND fg3m >= base.fg3m_line) as fg3m_hits_when_hit,
                ROUND(AVG(pra) FILTER (WHERE did_hit), 1) as pra_avg_when_hit,
                ROUND(AVG(pra) FILTER (WHERE NOT did_hit), 1) as pra_avg_when_miss,
                ROUND(AVG(pra) FILTER (WHERE did_hit) - AVG(pra) FILTER (WHERE NOT did_hit), 1) as pra_diff,
                COUNT(*) FILTER (WHERE did_hit AND pra >= base.pra_line) as pra_hits_when_hit
            FROM anchor_classified ac
        ) stats
    ),
    anchor_self_json AS (
        SELECT jsonb_build_object(
            'points', jsonb_build_object(
                'avg_when_hit', pts_avg_when_hit,
                'avg_when_miss', pts_avg_when_miss,
                'diff', pts_diff,
                'hit_rate_when_anchor_hits', jsonb_build_object(
                    'line_used', pts_line - 0.5,
                    'times_hit', pts_hits_when_hit,
                    'games', games_when_hit,
                    'pct', ROUND(100.0 * pts_hits_when_hit / NULLIF(games_when_hit, 0), 0)
                )
            ),
            'rebounds', jsonb_build_object(
                'avg_when_hit', reb_avg_when_hit,
                'avg_when_miss', reb_avg_when_miss,
                'diff', reb_diff,
                'hit_rate_when_anchor_hits', jsonb_build_object(
                    'line_used', reb_line - 0.5,
                    'times_hit', reb_hits_when_hit,
                    'games', games_when_hit,
                    'pct', ROUND(100.0 * reb_hits_when_hit / NULLIF(games_when_hit, 0), 0)
                )
            ),
            'assists', jsonb_build_object(
                'avg_when_hit', ast_avg_when_hit,
                'avg_when_miss', ast_avg_when_miss,
                'diff', ast_diff,
                'hit_rate_when_anchor_hits', jsonb_build_object(
                    'line_used', ast_line - 0.5,
                    'times_hit', ast_hits_when_hit,
                    'games', games_when_hit,
                    'pct', ROUND(100.0 * ast_hits_when_hit / NULLIF(games_when_hit, 0), 0)
                )
            ),
            'threes', jsonb_build_object(
                'avg_when_hit', fg3m_avg_when_hit,
                'avg_when_miss', fg3m_avg_when_miss,
                'diff', fg3m_diff,
                'hit_rate_when_anchor_hits', jsonb_build_object(
                    'line_used', fg3m_line,
                    'times_hit', fg3m_hits_when_hit,
                    'games', games_when_hit,
                    'pct', ROUND(100.0 * fg3m_hits_when_hit / NULLIF(games_when_hit, 0), 0)
                )
            ),
            'pra', jsonb_build_object(
                'avg_when_hit', pra_avg_when_hit,
                'avg_when_miss', pra_avg_when_miss,
                'diff', pra_diff,
                'hit_rate_when_anchor_hits', jsonb_build_object(
                    'line_used', pra_line - 0.5,
                    'times_hit', pra_hits_when_hit,
                    'games', games_when_hit,
                    'pct', ROUND(100.0 * pra_hits_when_hit / NULLIF(games_when_hit, 0), 0)
                )
            )
        ) AS self_json
        FROM anchor_self
    ),
    teammate_games AS (
        SELECT
            bs.player_id,
            bs.game_id,
            p.name as player_name,
            COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT) as position,
            bs.pts, bs.reb, bs.ast, bs.fg3m, bs.stl, bs.blk,
            bs.tov,
            (bs.pts + bs.reb + bs.ast) as pra,
            (bs.pts + bs.reb) as pr,
            (bs.pts + bs.ast) as pa,
            (bs.reb + bs.ast) as ra,
            (bs.blk + bs.stl) as bs_combo,
            bs.minutes,
            ac.did_hit as anchor_hit,
            ac.home_away,
            ac.is_back_to_back,
            ac.game_date
        FROM nba_player_box_scores bs
        JOIN nba_players_hr p ON bs.player_id = p.nba_player_id
        JOIN anchor_classified ac ON bs.game_id = ac.game_id
        WHERE bs.team_id = v_anchor_team_id
          AND bs.player_id != p_anchor_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 5
    ),
    teammate_correlations AS (
        SELECT
            tg.player_id,
            tg.player_name,
            tg.position,
            COUNT(*) as total_games_together,
            ROUND(AVG(tg.pts), 1) as pts_avg,
            ROUND(AVG(tg.reb), 1) as reb_avg,
            ROUND(AVG(tg.ast), 1) as ast_avg,
            ROUND(AVG(tg.fg3m), 1) as fg3m_avg,
            ROUND(AVG(tg.stl), 1) as stl_avg,
            ROUND(AVG(tg.blk), 1) as blk_avg,
            ROUND(AVG(tg.tov), 1) as tov_avg,
            ROUND(AVG(tg.pra), 1) as pra_avg,
            ROUND(AVG(tg.pr), 1) as pr_avg,
            ROUND(AVG(tg.pa), 1) as pa_avg,
            ROUND(AVG(tg.ra), 1) as ra_avg,
            ROUND(AVG(tg.bs_combo), 1) as bs_avg,
            ROUND(AVG(tg.minutes), 1) as minutes_avg,
            COUNT(*) FILTER (WHERE anchor_hit) as games_when_anchor_hits,
            ROUND(AVG(tg.pts) FILTER (WHERE anchor_hit), 1) as pts_when_hit,
            ROUND(AVG(tg.reb) FILTER (WHERE anchor_hit), 1) as reb_when_hit,
            ROUND(AVG(tg.ast) FILTER (WHERE anchor_hit), 1) as ast_when_hit,
            ROUND(AVG(tg.fg3m) FILTER (WHERE anchor_hit), 1) as fg3m_when_hit,
            ROUND(AVG(tg.stl) FILTER (WHERE anchor_hit), 1) as stl_when_hit,
            ROUND(AVG(tg.blk) FILTER (WHERE anchor_hit), 1) as blk_when_hit,
            ROUND(AVG(tg.tov) FILTER (WHERE anchor_hit), 1) as tov_when_hit,
            ROUND(AVG(tg.pra) FILTER (WHERE anchor_hit), 1) as pra_when_hit,
            ROUND(AVG(tg.pr) FILTER (WHERE anchor_hit), 1) as pr_when_hit,
            ROUND(AVG(tg.pa) FILTER (WHERE anchor_hit), 1) as pa_when_hit,
            ROUND(AVG(tg.ra) FILTER (WHERE anchor_hit), 1) as ra_when_hit,
            ROUND(AVG(tg.bs_combo) FILTER (WHERE anchor_hit), 1) as bs_when_hit,
            COUNT(*) FILTER (WHERE NOT anchor_hit) as games_when_anchor_misses,
            ROUND(AVG(tg.pts) FILTER (WHERE NOT anchor_hit), 1) as pts_when_miss,
            ROUND(AVG(tg.reb) FILTER (WHERE NOT anchor_hit), 1) as reb_when_miss,
            ROUND(AVG(tg.ast) FILTER (WHERE NOT anchor_hit), 1) as ast_when_miss,
            ROUND(AVG(tg.fg3m) FILTER (WHERE NOT anchor_hit), 1) as fg3m_when_miss,
            ROUND(AVG(tg.stl) FILTER (WHERE NOT anchor_hit), 1) as stl_when_miss,
            ROUND(AVG(tg.blk) FILTER (WHERE NOT anchor_hit), 1) as blk_when_miss,
            ROUND(AVG(tg.tov) FILTER (WHERE NOT anchor_hit), 1) as tov_when_miss,
            ROUND(AVG(tg.pra) FILTER (WHERE NOT anchor_hit), 1) as pra_when_miss,
            ROUND(AVG(tg.pr) FILTER (WHERE NOT anchor_hit), 1) as pr_when_miss,
            ROUND(AVG(tg.pa) FILTER (WHERE NOT anchor_hit), 1) as pa_when_miss,
            ROUND(AVG(tg.ra) FILTER (WHERE NOT anchor_hit), 1) as ra_when_miss,
            ROUND(AVG(tg.bs_combo) FILTER (WHERE NOT anchor_hit), 1) as bs_when_miss,
            ROUND(AVG(tg.pts) FILTER (WHERE anchor_hit) - AVG(tg.pts) FILTER (WHERE NOT anchor_hit), 1) as pts_diff,
            ROUND(AVG(tg.reb) FILTER (WHERE anchor_hit) - AVG(tg.reb) FILTER (WHERE NOT anchor_hit), 1) as reb_diff,
            ROUND(AVG(tg.ast) FILTER (WHERE anchor_hit) - AVG(tg.ast) FILTER (WHERE NOT anchor_hit), 1) as ast_diff,
            ROUND(AVG(tg.fg3m) FILTER (WHERE anchor_hit) - AVG(tg.fg3m) FILTER (WHERE NOT anchor_hit), 1) as fg3m_diff,
            ROUND(AVG(tg.stl) FILTER (WHERE anchor_hit) - AVG(tg.stl) FILTER (WHERE NOT anchor_hit), 1) as stl_diff,
            ROUND(AVG(tg.blk) FILTER (WHERE anchor_hit) - AVG(tg.blk) FILTER (WHERE NOT anchor_hit), 1) as blk_diff,
            ROUND(AVG(tg.tov) FILTER (WHERE anchor_hit) - AVG(tg.tov) FILTER (WHERE NOT anchor_hit), 1) as tov_diff,
            ROUND(AVG(tg.pra) FILTER (WHERE anchor_hit) - AVG(tg.pra) FILTER (WHERE NOT anchor_hit), 1) as pra_diff,
            ROUND(AVG(tg.pr) FILTER (WHERE anchor_hit) - AVG(tg.pr) FILTER (WHERE NOT anchor_hit), 1) as pr_diff,
            ROUND(AVG(tg.pa) FILTER (WHERE anchor_hit) - AVG(tg.pa) FILTER (WHERE NOT anchor_hit), 1) as pa_diff,
            ROUND(AVG(tg.ra) FILTER (WHERE anchor_hit) - AVG(tg.ra) FILTER (WHERE NOT anchor_hit), 1) as ra_diff,
            ROUND(AVG(tg.bs_combo) FILTER (WHERE anchor_hit) - AVG(tg.bs_combo) FILTER (WHERE NOT anchor_hit), 1) as bs_diff,
            COUNT(*) FILTER (WHERE anchor_hit AND tg.pts >= (
                SELECT ROUND(AVG(pts), 0) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as pts_hits_when_anchor_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND tg.reb >= (
                SELECT ROUND(AVG(reb), 0) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as reb_hits_when_anchor_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND tg.ast >= (
                SELECT ROUND(AVG(ast), 0) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as ast_hits_when_anchor_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND tg.fg3m >= (
                SELECT ROUND(AVG(fg3m), 1) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as fg3_hits_when_anchor_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND tg.stl >= (
                SELECT ROUND(AVG(stl), 1) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as stl_hits_when_anchor_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND tg.blk >= (
                SELECT ROUND(AVG(blk), 1) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as blk_hits_when_anchor_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND tg.tov <= (
                SELECT ROUND(AVG(tov), 1) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as tov_hits_when_anchor_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND tg.pra >= (
                SELECT ROUND(AVG(pra), 0) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as pra_hits_when_anchor_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND tg.pr >= (
                SELECT ROUND(AVG(pr), 0) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as pr_hits_when_anchor_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND tg.pa >= (
                SELECT ROUND(AVG(pa), 0) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as pa_hits_when_anchor_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND tg.ra >= (
                SELECT ROUND(AVG(ra), 0) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as ra_hits_when_anchor_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND tg.bs_combo >= (
                SELECT ROUND(AVG(bs_combo), 1) FROM teammate_games tg2 WHERE tg2.player_id = tg.player_id
            )) as bs_hits_when_anchor_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND home_away = 'home') as hits_at_home,
            COUNT(*) FILTER (WHERE anchor_hit AND home_away = 'away') as hits_on_road
        FROM teammate_games tg
        GROUP BY tg.player_id, tg.player_name, tg.position
        HAVING COUNT(*) >= 5
           AND COUNT(*) FILTER (WHERE anchor_hit) >= 2
    ),
    game_teammate_profiles AS (
        SELECT
            player_id,
            market,
            line,
            odds_selection_id,
            event_id,
            over_price,
            under_price,
            over_price_decimal,
            under_price_decimal,
            home_away,
            is_back_to_back
        FROM nba_hit_rate_profiles
        WHERE game_id = p_game_id
          AND team_id = v_anchor_team_id
          AND player_id != p_anchor_player_id
          AND market = ANY(v_markets)
    ),
    teammate_line_hits AS (
        SELECT
            gp.player_id,
            gp.market,
            COUNT(*) FILTER (
                WHERE tg.anchor_hit
                  AND gp.line IS NOT NULL
                  AND (
                    CASE gp.market
                        WHEN 'player_points' THEN tg.pts >= gp.line
                        WHEN 'player_rebounds' THEN tg.reb >= gp.line
                        WHEN 'player_assists' THEN tg.ast >= gp.line
                        WHEN 'player_threes_made' THEN tg.fg3m >= gp.line
                        WHEN 'player_steals' THEN tg.stl >= gp.line
                        WHEN 'player_blocks' THEN tg.blk >= gp.line
                        WHEN 'player_turnovers' THEN tg.tov <= gp.line
                        WHEN 'player_points_rebounds_assists' THEN tg.pra >= gp.line
                        WHEN 'player_points_rebounds' THEN tg.pr >= gp.line
                        WHEN 'player_points_assists' THEN tg.pa >= gp.line
                        WHEN 'player_rebounds_assists' THEN tg.ra >= gp.line
                        WHEN 'player_blocks_steals' THEN tg.bs_combo >= gp.line
                        ELSE NULL
                    END
                  )
            ) AS hits_when_anchor_hits
        FROM game_teammate_profiles gp
        JOIN teammate_games tg ON tg.player_id = gp.player_id
        GROUP BY gp.player_id, gp.market
    ),
    teammate_line_meta AS (
        SELECT
            gp.player_id,
            jsonb_object_agg(
                gp.market,
                jsonb_build_object(
                    'line', gp.line,
                    'selection_id', gp.odds_selection_id,
                    'event_id', gp.event_id,
                    'over_price', gp.over_price,
                    'under_price', gp.under_price,
                    'over_price_decimal', gp.over_price_decimal,
                    'under_price_decimal', gp.under_price_decimal,
                    'home_away', gp.home_away,
                    'is_back_to_back', gp.is_back_to_back,
                    'hits_when_anchor_hits', COALESCE(tlh.hits_when_anchor_hits, 0)
                )
            ) AS market_meta
        FROM game_teammate_profiles gp
        LEFT JOIN teammate_line_hits tlh
            ON tlh.player_id = gp.player_id
           AND tlh.market = gp.market
        GROUP BY gp.player_id
    )
    SELECT jsonb_build_object(
        'version', '4.0',
        'filters', jsonb_build_object(
            'game_id', p_game_id,
            'last_n_games', p_last_n_games,
            'season', p_season,
            'is_filtered', p_last_n_games IS NOT NULL
        ),
        'anchor_player', jsonb_build_object(
            'player_id', p_anchor_player_id,
            'player_name', v_anchor.player_name,
            'position', v_anchor.player_position,
            'team_id', v_anchor.team_id,
            'team_name', v_anchor.team_name,
            'market', p_anchor_market,
            'line', v_anchor_line,
            'selection_id', v_anchor.odds_selection_id,
            'event_id', v_anchor.event_id,
            'over_price', v_anchor.over_price,
            'under_price', v_anchor.under_price,
            'over_price_decimal', v_anchor.over_price_decimal,
            'under_price_decimal', v_anchor.under_price_decimal,
            'home_away', v_anchor.home_away,
            'is_back_to_back', v_anchor.is_back_to_back
        ),
        'anchor_performance', (
            SELECT jsonb_build_object(
                'games_analyzed', total_games,
                'times_hit', games_hit,
                'times_missed', games_miss,
                'hit_rate', hit_rate,
                'avg_stat', avg_stat,
                'display', games_hit || '/' || total_games || ' (' || hit_rate || '%)',
                'splits', jsonb_build_object(
                    'home', jsonb_build_object(
                        'games', home_games,
                        'hits', home_hits,
                        'hit_rate', ROUND(100.0 * home_hits / NULLIF(home_games, 0), 0),
                        'display', home_hits || '/' || home_games
                    ),
                    'away', jsonb_build_object(
                        'games', away_games,
                        'hits', away_hits,
                        'hit_rate', ROUND(100.0 * away_hits / NULLIF(away_games, 0), 0),
                        'display', away_hits || '/' || away_games
                    ),
                    'back_to_back', jsonb_build_object(
                        'games', b2b_games,
                        'hits', b2b_hits,
                        'hit_rate', ROUND(100.0 * b2b_hits / NULLIF(b2b_games, 0), 0),
                        'display', b2b_hits || '/' || b2b_games
                    ),
                    'rested', jsonb_build_object(
                        'games', rest_games,
                        'hits', rest_hits,
                        'hit_rate', ROUND(100.0 * rest_hits / NULLIF(rest_games, 0), 0),
                        'display', rest_hits || '/' || rest_games
                    )
                )
            )
            FROM anchor_summary
        ),
        'teammate_correlations', (
            SELECT COALESCE(jsonb_agg(
                jsonb_build_object(
                    'player_id', tc.player_id,
                    'player_name', tc.player_name,
                    'position', tc.position,
                    'minutes_avg', tc.minutes_avg,
                    'sample', jsonb_build_object(
                        'total_games', tc.total_games_together,
                        'when_anchor_hits', tc.games_when_anchor_hits,
                        'when_anchor_misses', tc.games_when_anchor_misses
                    ),
                    'points', (
                        SELECT jsonb_build_object(
                            'avg_overall', tc.pts_avg,
                            'avg_when_hit', tc.pts_when_hit,
                            'avg_when_miss', tc.pts_when_miss,
                            'diff', tc.pts_diff,
                            'hit_rate_when_anchor_hits', (
                                COALESCE(meta.market_meta -> 'player_points', '{}'::jsonb)
                                || jsonb_build_object(
                                    'line_used', COALESCE(
                                        (meta.market_meta -> 'player_points' ->> 'line')::NUMERIC,
                                        ROUND(tc.pts_avg, 0) - 0.5
                                    ),
                                    'times_hit', COALESCE(
                                        (meta.market_meta -> 'player_points' ->> 'hits_when_anchor_hits')::INT,
                                        tc.pts_hits_when_anchor_hits
                                    ),
                                    'games', tc.games_when_anchor_hits,
                                    'pct', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE ROUND(
                                            100.0 * COALESCE(
                                                (meta.market_meta -> 'player_points' ->> 'hits_when_anchor_hits')::NUMERIC,
                                                tc.pts_hits_when_anchor_hits::NUMERIC
                                            ) / NULLIF(tc.games_when_anchor_hits, 0),
                                            0
                                        )
                                    END,
                                    'display', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE COALESCE(
                                            (meta.market_meta -> 'player_points' ->> 'hits_when_anchor_hits')::TEXT,
                                            tc.pts_hits_when_anchor_hits::TEXT
                                        ) || '/' || tc.games_when_anchor_hits
                                    END
                                )
                            )
                        )
                    ),
                    'rebounds', (
                        SELECT jsonb_build_object(
                            'avg_overall', tc.reb_avg,
                            'avg_when_hit', tc.reb_when_hit,
                            'avg_when_miss', tc.reb_when_miss,
                            'diff', tc.reb_diff,
                            'hit_rate_when_anchor_hits', (
                                COALESCE(meta.market_meta -> 'player_rebounds', '{}'::jsonb)
                                || jsonb_build_object(
                                    'line_used', COALESCE(
                                        (meta.market_meta -> 'player_rebounds' ->> 'line')::NUMERIC,
                                        ROUND(tc.reb_avg, 0) - 0.5
                                    ),
                                    'times_hit', COALESCE(
                                        (meta.market_meta -> 'player_rebounds' ->> 'hits_when_anchor_hits')::INT,
                                        tc.reb_hits_when_anchor_hits
                                    ),
                                    'games', tc.games_when_anchor_hits,
                                    'pct', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE ROUND(
                                            100.0 * COALESCE(
                                                (meta.market_meta -> 'player_rebounds' ->> 'hits_when_anchor_hits')::NUMERIC,
                                                tc.reb_hits_when_anchor_hits::NUMERIC
                                            ) / NULLIF(tc.games_when_anchor_hits, 0),
                                            0
                                        )
                                    END,
                                    'display', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE COALESCE(
                                            (meta.market_meta -> 'player_rebounds' ->> 'hits_when_anchor_hits')::TEXT,
                                            tc.reb_hits_when_anchor_hits::TEXT
                                        ) || '/' || tc.games_when_anchor_hits
                                    END
                                )
                            )
                        )
                    ),
                    'assists', (
                        SELECT jsonb_build_object(
                            'avg_overall', tc.ast_avg,
                            'avg_when_hit', tc.ast_when_hit,
                            'avg_when_miss', tc.ast_when_miss,
                            'diff', tc.ast_diff,
                            'hit_rate_when_anchor_hits', (
                                COALESCE(meta.market_meta -> 'player_assists', '{}'::jsonb)
                                || jsonb_build_object(
                                    'line_used', COALESCE(
                                        (meta.market_meta -> 'player_assists' ->> 'line')::NUMERIC,
                                        ROUND(tc.ast_avg, 0) - 0.5
                                    ),
                                    'times_hit', COALESCE(
                                        (meta.market_meta -> 'player_assists' ->> 'hits_when_anchor_hits')::INT,
                                        tc.ast_hits_when_anchor_hits
                                    ),
                                    'games', tc.games_when_anchor_hits,
                                    'pct', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE ROUND(
                                            100.0 * COALESCE(
                                                (meta.market_meta -> 'player_assists' ->> 'hits_when_anchor_hits')::NUMERIC,
                                                tc.ast_hits_when_anchor_hits::NUMERIC
                                            ) / NULLIF(tc.games_when_anchor_hits, 0),
                                            0
                                        )
                                    END,
                                    'display', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE COALESCE(
                                            (meta.market_meta -> 'player_assists' ->> 'hits_when_anchor_hits')::TEXT,
                                            tc.ast_hits_when_anchor_hits::TEXT
                                        ) || '/' || tc.games_when_anchor_hits
                                    END
                                )
                            )
                        )
                    ),
                    'threes', (
                        SELECT jsonb_build_object(
                            'avg_overall', tc.fg3m_avg,
                            'avg_when_hit', tc.fg3m_when_hit,
                            'avg_when_miss', tc.fg3m_when_miss,
                            'diff', tc.fg3m_diff,
                            'hit_rate_when_anchor_hits', (
                                COALESCE(meta.market_meta -> 'player_threes_made', '{}'::jsonb)
                                || jsonb_build_object(
                                    'line_used', COALESCE(
                                        (meta.market_meta -> 'player_threes_made' ->> 'line')::NUMERIC,
                                        ROUND(tc.fg3m_avg * 2, 0) / 2.0
                                    ),
                                    'times_hit', COALESCE(
                                        (meta.market_meta -> 'player_threes_made' ->> 'hits_when_anchor_hits')::INT,
                                        tc.fg3_hits_when_anchor_hits
                                    ),
                                    'games', tc.games_when_anchor_hits,
                                    'pct', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE ROUND(
                                            100.0 * COALESCE(
                                                (meta.market_meta -> 'player_threes_made' ->> 'hits_when_anchor_hits')::NUMERIC,
                                                tc.fg3_hits_when_anchor_hits::NUMERIC
                                            ) / NULLIF(tc.games_when_anchor_hits, 0),
                                            0
                                        )
                                    END,
                                    'display', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE COALESCE(
                                            (meta.market_meta -> 'player_threes_made' ->> 'hits_when_anchor_hits')::TEXT,
                                            tc.fg3_hits_when_anchor_hits::TEXT
                                        ) || '/' || tc.games_when_anchor_hits
                                    END
                                )
                            )
                        )
                    ),
                    'steals', (
                        SELECT jsonb_build_object(
                            'avg_overall', tc.stl_avg,
                            'avg_when_hit', tc.stl_when_hit,
                            'avg_when_miss', tc.stl_when_miss,
                            'diff', tc.stl_diff,
                            'hit_rate_when_anchor_hits', (
                                COALESCE(meta.market_meta -> 'player_steals', '{}'::jsonb)
                                || jsonb_build_object(
                                    'line_used', COALESCE(
                                        (meta.market_meta -> 'player_steals' ->> 'line')::NUMERIC,
                                        ROUND(tc.stl_avg * 2, 0) / 2.0
                                    ),
                                    'times_hit', COALESCE(
                                        (meta.market_meta -> 'player_steals' ->> 'hits_when_anchor_hits')::INT,
                                        tc.stl_hits_when_anchor_hits
                                    ),
                                    'games', tc.games_when_anchor_hits,
                                    'pct', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE ROUND(
                                            100.0 * COALESCE(
                                                (meta.market_meta -> 'player_steals' ->> 'hits_when_anchor_hits')::NUMERIC,
                                                tc.stl_hits_when_anchor_hits::NUMERIC
                                            ) / NULLIF(tc.games_when_anchor_hits, 0),
                                            0
                                        )
                                    END,
                                    'display', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE COALESCE(
                                            (meta.market_meta -> 'player_steals' ->> 'hits_when_anchor_hits')::TEXT,
                                            tc.stl_hits_when_anchor_hits::TEXT
                                        ) || '/' || tc.games_when_anchor_hits
                                    END
                                )
                            )
                        )
                    ),
                    'blocks', (
                        SELECT jsonb_build_object(
                            'avg_overall', tc.blk_avg,
                            'avg_when_hit', tc.blk_when_hit,
                            'avg_when_miss', tc.blk_when_miss,
                            'diff', tc.blk_diff,
                            'hit_rate_when_anchor_hits', (
                                COALESCE(meta.market_meta -> 'player_blocks', '{}'::jsonb)
                                || jsonb_build_object(
                                    'line_used', COALESCE(
                                        (meta.market_meta -> 'player_blocks' ->> 'line')::NUMERIC,
                                        ROUND(tc.blk_avg * 2, 0) / 2.0
                                    ),
                                    'times_hit', COALESCE(
                                        (meta.market_meta -> 'player_blocks' ->> 'hits_when_anchor_hits')::INT,
                                        tc.blk_hits_when_anchor_hits
                                    ),
                                    'games', tc.games_when_anchor_hits,
                                    'pct', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE ROUND(
                                            100.0 * COALESCE(
                                                (meta.market_meta -> 'player_blocks' ->> 'hits_when_anchor_hits')::NUMERIC,
                                                tc.blk_hits_when_anchor_hits::NUMERIC
                                            ) / NULLIF(tc.games_when_anchor_hits, 0),
                                            0
                                        )
                                    END,
                                    'display', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE COALESCE(
                                            (meta.market_meta -> 'player_blocks' ->> 'hits_when_anchor_hits')::TEXT,
                                            tc.blk_hits_when_anchor_hits::TEXT
                                        ) || '/' || tc.games_when_anchor_hits
                                    END
                                )
                            )
                        )
                    ),
                    'turnovers', (
                        SELECT jsonb_build_object(
                            'avg_overall', tc.tov_avg,
                            'avg_when_hit', tc.tov_when_hit,
                            'avg_when_miss', tc.tov_when_miss,
                            'diff', tc.tov_diff,
                            'direction', 'lower_is_better',
                            'hit_rate_when_anchor_hits', (
                                COALESCE(meta.market_meta -> 'player_turnovers', '{}'::jsonb)
                                || jsonb_build_object(
                                    'line_used', COALESCE(
                                        (meta.market_meta -> 'player_turnovers' ->> 'line')::NUMERIC,
                                        ROUND(tc.tov_avg, 0) - 0.5
                                    ),
                                    'times_hit', COALESCE(
                                        (meta.market_meta -> 'player_turnovers' ->> 'hits_when_anchor_hits')::INT,
                                        tc.tov_hits_when_anchor_hits
                                    ),
                                    'games', tc.games_when_anchor_hits,
                                    'pct', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE ROUND(
                                            100.0 * COALESCE(
                                                (meta.market_meta -> 'player_turnovers' ->> 'hits_when_anchor_hits')::NUMERIC,
                                                tc.tov_hits_when_anchor_hits::NUMERIC
                                            ) / NULLIF(tc.games_when_anchor_hits, 0),
                                            0
                                        )
                                    END,
                                    'display', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE COALESCE(
                                            (meta.market_meta -> 'player_turnovers' ->> 'hits_when_anchor_hits')::TEXT,
                                            tc.tov_hits_when_anchor_hits::TEXT
                                        ) || '/' || tc.games_when_anchor_hits
                                    END
                                )
                            )
                        )
                    ),
                    'pra', (
                        SELECT jsonb_build_object(
                            'avg_overall', tc.pra_avg,
                            'avg_when_hit', tc.pra_when_hit,
                            'avg_when_miss', tc.pra_when_miss,
                            'diff', tc.pra_diff,
                            'hit_rate_when_anchor_hits', (
                                COALESCE(meta.market_meta -> 'player_points_rebounds_assists', '{}'::jsonb)
                                || jsonb_build_object(
                                    'line_used', COALESCE(
                                        (meta.market_meta -> 'player_points_rebounds_assists' ->> 'line')::NUMERIC,
                                        ROUND(tc.pra_avg, 0) - 0.5
                                    ),
                                    'times_hit', COALESCE(
                                        (meta.market_meta -> 'player_points_rebounds_assists' ->> 'hits_when_anchor_hits')::INT,
                                        tc.pra_hits_when_anchor_hits
                                    ),
                                    'games', tc.games_when_anchor_hits,
                                    'pct', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE ROUND(
                                            100.0 * COALESCE(
                                                (meta.market_meta -> 'player_points_rebounds_assists' ->> 'hits_when_anchor_hits')::NUMERIC,
                                                tc.pra_hits_when_anchor_hits::NUMERIC
                                            ) / NULLIF(tc.games_when_anchor_hits, 0),
                                            0
                                        )
                                    END,
                                    'display', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE COALESCE(
                                            (meta.market_meta -> 'player_points_rebounds_assists' ->> 'hits_when_anchor_hits')::TEXT,
                                            tc.pra_hits_when_anchor_hits::TEXT
                                        ) || '/' || tc.games_when_anchor_hits
                                    END
                                )
                            )
                        )
                    ),
                    'points_rebounds', (
                        SELECT jsonb_build_object(
                            'avg_overall', tc.pr_avg,
                            'avg_when_hit', tc.pr_when_hit,
                            'avg_when_miss', tc.pr_when_miss,
                            'diff', tc.pr_diff,
                            'hit_rate_when_anchor_hits', (
                                COALESCE(meta.market_meta -> 'player_points_rebounds', '{}'::jsonb)
                                || jsonb_build_object(
                                    'line_used', COALESCE(
                                        (meta.market_meta -> 'player_points_rebounds' ->> 'line')::NUMERIC,
                                        ROUND(tc.pr_avg, 0) - 0.5
                                    ),
                                    'times_hit', COALESCE(
                                        (meta.market_meta -> 'player_points_rebounds' ->> 'hits_when_anchor_hits')::INT,
                                        tc.pr_hits_when_anchor_hits
                                    ),
                                    'games', tc.games_when_anchor_hits,
                                    'pct', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE ROUND(
                                            100.0 * COALESCE(
                                                (meta.market_meta -> 'player_points_rebounds' ->> 'hits_when_anchor_hits')::NUMERIC,
                                                tc.pr_hits_when_anchor_hits::NUMERIC
                                            ) / NULLIF(tc.games_when_anchor_hits, 0),
                                            0
                                        )
                                    END,
                                    'display', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE COALESCE(
                                            (meta.market_meta -> 'player_points_rebounds' ->> 'hits_when_anchor_hits')::TEXT,
                                            tc.pr_hits_when_anchor_hits::TEXT
                                        ) || '/' || tc.games_when_anchor_hits
                                    END
                                )
                            )
                        )
                    ),
                    'points_assists', (
                        SELECT jsonb_build_object(
                            'avg_overall', tc.pa_avg,
                            'avg_when_hit', tc.pa_when_hit,
                            'avg_when_miss', tc.pa_when_miss,
                            'diff', tc.pa_diff,
                            'hit_rate_when_anchor_hits', (
                                COALESCE(meta.market_meta -> 'player_points_assists', '{}'::jsonb)
                                || jsonb_build_object(
                                    'line_used', COALESCE(
                                        (meta.market_meta -> 'player_points_assists' ->> 'line')::NUMERIC,
                                        ROUND(tc.pa_avg, 0) - 0.5
                                    ),
                                    'times_hit', COALESCE(
                                        (meta.market_meta -> 'player_points_assists' ->> 'hits_when_anchor_hits')::INT,
                                        tc.pa_hits_when_anchor_hits
                                    ),
                                    'games', tc.games_when_anchor_hits,
                                    'pct', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE ROUND(
                                            100.0 * COALESCE(
                                                (meta.market_meta -> 'player_points_assists' ->> 'hits_when_anchor_hits')::NUMERIC,
                                                tc.pa_hits_when_anchor_hits::NUMERIC
                                            ) / NULLIF(tc.games_when_anchor_hits, 0),
                                            0
                                        )
                                    END,
                                    'display', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE COALESCE(
                                            (meta.market_meta -> 'player_points_assists' ->> 'hits_when_anchor_hits')::TEXT,
                                            tc.pa_hits_when_anchor_hits::TEXT
                                        ) || '/' || tc.games_when_anchor_hits
                                    END
                                )
                            )
                        )
                    ),
                    'rebounds_assists', (
                        SELECT jsonb_build_object(
                            'avg_overall', tc.ra_avg,
                            'avg_when_hit', tc.ra_when_hit,
                            'avg_when_miss', tc.ra_when_miss,
                            'diff', tc.ra_diff,
                            'hit_rate_when_anchor_hits', (
                                COALESCE(meta.market_meta -> 'player_rebounds_assists', '{}'::jsonb)
                                || jsonb_build_object(
                                    'line_used', COALESCE(
                                        (meta.market_meta -> 'player_rebounds_assists' ->> 'line')::NUMERIC,
                                        ROUND(tc.ra_avg, 0) - 0.5
                                    ),
                                    'times_hit', COALESCE(
                                        (meta.market_meta -> 'player_rebounds_assists' ->> 'hits_when_anchor_hits')::INT,
                                        tc.ra_hits_when_anchor_hits
                                    ),
                                    'games', tc.games_when_anchor_hits,
                                    'pct', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE ROUND(
                                            100.0 * COALESCE(
                                                (meta.market_meta -> 'player_rebounds_assists' ->> 'hits_when_anchor_hits')::NUMERIC,
                                                tc.ra_hits_when_anchor_hits::NUMERIC
                                            ) / NULLIF(tc.games_when_anchor_hits, 0),
                                            0
                                        )
                                    END,
                                    'display', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE COALESCE(
                                            (meta.market_meta -> 'player_rebounds_assists' ->> 'hits_when_anchor_hits')::TEXT,
                                            tc.ra_hits_when_anchor_hits::TEXT
                                        ) || '/' || tc.games_when_anchor_hits
                                    END
                                )
                            )
                        )
                    ),
                    'blocks_steals', (
                        SELECT jsonb_build_object(
                            'avg_overall', tc.bs_avg,
                            'avg_when_hit', tc.bs_when_hit,
                            'avg_when_miss', tc.bs_when_miss,
                            'diff', tc.bs_diff,
                            'hit_rate_when_anchor_hits', (
                                COALESCE(meta.market_meta -> 'player_blocks_steals', '{}'::jsonb)
                                || jsonb_build_object(
                                    'line_used', COALESCE(
                                        (meta.market_meta -> 'player_blocks_steals' ->> 'line')::NUMERIC,
                                        ROUND(tc.bs_avg * 2, 0) / 2.0
                                    ),
                                    'times_hit', COALESCE(
                                        (meta.market_meta -> 'player_blocks_steals' ->> 'hits_when_anchor_hits')::INT,
                                        tc.bs_hits_when_anchor_hits
                                    ),
                                    'games', tc.games_when_anchor_hits,
                                    'pct', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE ROUND(
                                            100.0 * COALESCE(
                                                (meta.market_meta -> 'player_blocks_steals' ->> 'hits_when_anchor_hits')::NUMERIC,
                                                tc.bs_hits_when_anchor_hits::NUMERIC
                                            ) / NULLIF(tc.games_when_anchor_hits, 0),
                                            0
                                        )
                                    END,
                                    'display', CASE
                                        WHEN tc.games_when_anchor_hits = 0 THEN NULL
                                        ELSE COALESCE(
                                            (meta.market_meta -> 'player_blocks_steals' ->> 'hits_when_anchor_hits')::TEXT,
                                            tc.bs_hits_when_anchor_hits::TEXT
                                        ) || '/' || tc.games_when_anchor_hits
                                    END
                                )
                            )
                        )
                    ),
                    'game_logs', COALESCE((
                        SELECT jsonb_agg(row_to_json(gl))
                        FROM (
                            SELECT
                                tg2.game_id,
                                tg2.game_date,
                                tg2.anchor_hit,
                                tg2.home_away,
                                tg2.is_back_to_back,
                                jsonb_build_object(
                                    'pts', tg2.pts,
                                    'reb', tg2.reb,
                                    'ast', tg2.ast,
                                    'fg3m', tg2.fg3m,
                                    'stl', tg2.stl,
                                    'blk', tg2.blk,
                                    'tov', tg2.tov,
                                    'pra', tg2.pra,
                                    'pr', tg2.pr,
                                    'pa', tg2.pa,
                                    'ra', tg2.ra,
                                    'bs', tg2.bs_combo,
                                    'minutes', tg2.minutes
                                ) AS stats
                            FROM teammate_games tg2
                            WHERE tg2.player_id = tc.player_id
                            ORDER BY tg2.game_date DESC
                            LIMIT p_game_log_limit
                        ) gl
                    ), '[]'::jsonb)
                )
                ORDER BY tc.games_when_anchor_hits DESC, ABS(tc.pts_diff) DESC
            ), '[]'::jsonb)
            FROM teammate_correlations tc
            LEFT JOIN teammate_line_meta meta ON meta.player_id = tc.player_id
        ),
        'headline', (
            SELECT jsonb_build_object(
                'anchor', v_anchor.player_name || ' hit ' || v_anchor_line || '+ ' || REPLACE(p_anchor_market, 'player_', '') ||
                          ' in ' || games_hit || '/' || total_games || ' games (' || hit_rate || '%)',
                'top_teammate', (
                    SELECT player_name || ' averaged ' || pts_when_hit || ' pts in those ' ||
                           games_when_anchor_hits || ' games'
                    FROM teammate_correlations
                    ORDER BY games_when_anchor_hits DESC
                    LIMIT 1
                )
            )
            FROM anchor_summary
        ),
        'anchor_self_correlations', (SELECT self_json FROM anchor_self_json)
    ) INTO v_result;

    RETURN v_result;
END;
$$;

-- ============================================================
-- RPC: Check Specific Teammate Line Hit Rate
-- ============================================================
-- For when you want to check a specific line for a teammate
-- "When LeBron hits 6.5 assists, how often does AD hit 24.5 points?"
--
-- Usage:
--   SELECT * FROM get_correlation_hit_rate(
--     2544,      -- LeBron (anchor)
--     'player_assists', 6.5,  -- LeBron's prop
--     203076,    -- AD (teammate)
--     'player_points', 24.5   -- AD's prop to check
--   );
-- ============================================================

DROP FUNCTION IF EXISTS get_correlation_hit_rate(BIGINT, TEXT, NUMERIC, BIGINT, TEXT, NUMERIC, INTEGER, TEXT);

CREATE OR REPLACE FUNCTION get_correlation_hit_rate(
    p_anchor_player_id BIGINT,
    p_anchor_market TEXT,
    p_anchor_line NUMERIC,
    p_teammate_player_id BIGINT,
    p_teammate_market TEXT,
    p_teammate_line NUMERIC,
    p_last_n_games INTEGER DEFAULT NULL,
    p_season TEXT DEFAULT '2025-26'
)
RETURNS TABLE (
    anchor_player_id BIGINT,
    anchor_player_name TEXT,
    anchor_market TEXT,
    anchor_line NUMERIC,
    anchor_hit_rate NUMERIC,
    teammate_player_id BIGINT,
    teammate_player_name TEXT,
    teammate_market TEXT,
    teammate_line NUMERIC,
    -- Core correlation data
    games_both_played INTEGER,
    games_anchor_hit INTEGER,
    games_both_hit INTEGER,
    games_teammate_hit_when_anchor_hit INTEGER,
    -- Hit rates
    teammate_overall_hit_rate NUMERIC,
    teammate_hit_rate_when_anchor_hits NUMERIC,
    teammate_hit_rate_when_anchor_misses NUMERIC,
    -- Boost/correlation
    hit_rate_boost NUMERIC,
    -- Display strings
    display_correlation TEXT,
    display_when_anchor_hits TEXT
)
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_anchor_name TEXT;
    v_teammate_name TEXT;
BEGIN
    SELECT name INTO v_anchor_name FROM nba_players_hr WHERE nba_player_id = p_anchor_player_id;
    SELECT name INTO v_teammate_name FROM nba_players_hr WHERE nba_player_id = p_teammate_player_id;

    RETURN QUERY
    WITH 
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
        SELECT *,
               anchor_stat >= p_anchor_line as anchor_hit
        FROM anchor_games
        WHERE p_last_n_games IS NULL OR game_num <= p_last_n_games
    ),
    teammate_games AS (
        SELECT 
            bs.game_id,
            CASE p_teammate_market
                WHEN 'player_points' THEN bs.pts
                WHEN 'player_rebounds' THEN bs.reb
                WHEN 'player_assists' THEN bs.ast
                WHEN 'player_threes_made' THEN bs.fg3m
                WHEN 'player_points_rebounds_assists' THEN (bs.pts + bs.reb + bs.ast)
                ELSE bs.pts
            END AS teammate_stat
        FROM nba_player_box_scores bs
        WHERE bs.player_id = p_teammate_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes > 0
    ),
    combined AS (
        SELECT 
            af.game_id,
            af.anchor_hit,
            af.anchor_stat,
            tg.teammate_stat,
            tg.teammate_stat >= p_teammate_line as teammate_hit
        FROM anchor_filtered af
        JOIN teammate_games tg ON af.game_id = tg.game_id
    ),
    stats AS (
        SELECT 
            COUNT(*) as games_both,
            COUNT(*) FILTER (WHERE anchor_hit) as anchor_hits,
            COUNT(*) FILTER (WHERE teammate_hit) as teammate_hits,
            COUNT(*) FILTER (WHERE anchor_hit AND teammate_hit) as both_hit,
            COUNT(*) FILTER (WHERE anchor_hit AND teammate_hit)::NUMERIC / 
                NULLIF(COUNT(*) FILTER (WHERE anchor_hit), 0) * 100 as tm_hit_when_anchor_hits,
            COUNT(*) FILTER (WHERE NOT anchor_hit AND teammate_hit)::NUMERIC / 
                NULLIF(COUNT(*) FILTER (WHERE NOT anchor_hit), 0) * 100 as tm_hit_when_anchor_misses,
            COUNT(*) FILTER (WHERE teammate_hit)::NUMERIC / NULLIF(COUNT(*), 0) * 100 as tm_overall_rate
        FROM combined
    )
    SELECT 
        p_anchor_player_id,
        v_anchor_name,
        p_anchor_market,
        p_anchor_line,
        ROUND(s.anchor_hits::NUMERIC / NULLIF(s.games_both, 0) * 100, 1),
        p_teammate_player_id,
        v_teammate_name,
        p_teammate_market,
        p_teammate_line,
        s.games_both::INTEGER,
        s.anchor_hits::INTEGER,
        s.both_hit::INTEGER,
        (SELECT COUNT(*) FILTER (WHERE anchor_hit AND teammate_hit) FROM combined)::INTEGER,
        ROUND(s.tm_overall_rate, 1),
        ROUND(s.tm_hit_when_anchor_hits, 1),
        ROUND(s.tm_hit_when_anchor_misses, 1),
        ROUND(s.tm_hit_when_anchor_hits - s.tm_overall_rate, 1),
        -- Display: "AD hits 24.5+ pts 80% when LeBron hits 6.5+ ast (vs 65% overall)"
        v_teammate_name || ' hits ' || p_teammate_line || '+ ' || 
            REPLACE(p_teammate_market, 'player_', '') || ' ' ||
            ROUND(s.tm_hit_when_anchor_hits, 0) || '% when ' || v_anchor_name || 
            ' hits ' || p_anchor_line || '+ ' || REPLACE(p_anchor_market, 'player_', '') ||
            ' (vs ' || ROUND(s.tm_overall_rate, 0) || '% overall)',
        -- Display: "16/20 games (80%)"
        (SELECT COUNT(*) FILTER (WHERE anchor_hit AND teammate_hit) FROM combined)::TEXT || '/' ||
            s.anchor_hits::TEXT || ' games (' || 
            ROUND(s.tm_hit_when_anchor_hits, 0) || '%)'
    FROM stats s;
END;
$$;

-- Grant access
GRANT EXECUTE ON FUNCTION get_player_correlations_v3(BIGINT, TEXT, NUMERIC, INTEGER, TEXT, JSONB, INTEGER) TO authenticated;
GRANT EXECUTE ON FUNCTION get_player_correlations_v3(BIGINT, TEXT, NUMERIC, INTEGER, TEXT, JSONB, INTEGER) TO anon;
GRANT EXECUTE ON FUNCTION get_player_correlations_v3(BIGINT, TEXT, NUMERIC, INTEGER, TEXT, JSONB, INTEGER) TO service_role;

GRANT EXECUTE ON FUNCTION get_correlation_hit_rate(BIGINT, TEXT, NUMERIC, BIGINT, TEXT, NUMERIC, INTEGER, TEXT) TO authenticated;
GRANT EXECUTE ON FUNCTION get_correlation_hit_rate(BIGINT, TEXT, NUMERIC, BIGINT, TEXT, NUMERIC, INTEGER, TEXT) TO anon;
GRANT EXECUTE ON FUNCTION get_correlation_hit_rate(BIGINT, TEXT, NUMERIC, BIGINT, TEXT, NUMERIC, INTEGER, TEXT) TO service_role;

-- ============================================================
-- Example Usage
-- ============================================================
/*

-- 1. Get all teammate correlations for last 20 games:
SELECT * FROM get_player_correlations_v3(2544, 'player_assists', 6.5, 20);

-- Response includes:
{
  "filters": { "last_n_games": 20 },
  "anchor_performance": {
    "games_analyzed": 20,
    "times_hit": 15,
    "hit_rate": 75.0,
    "display": "15/20 (75%)",
    "splits": {
      "home": { "display": "8/10", "hit_rate": 80 },
      "away": { "display": "7/10", "hit_rate": 70 }
    }
  },
  "teammate_correlations": [
    {
      "player_name": "Anthony Davis",
      "points": {
        "hit_rate_when_anchor_hits": {
          "line_used": 24.5,
          "times_hit": 12,
          "games": 15,
          "pct": 80,
          "display": "12/15 (80%)"  // <-- THIS IS WHAT YOU WANTED
        }
      }
    }
  ]
}

-- 2. Check a SPECIFIC correlation:
SELECT * FROM get_correlation_hit_rate(
    2544, 'player_assists', 6.5,   -- LeBron 6.5+ assists
    203076, 'player_points', 24.5,  -- AD 24.5+ points
    20  -- Last 20 games
);

-- Returns:
-- display_correlation: "AD hits 24.5+ pts 80% when LeBron hits 6.5+ ast (vs 65% overall)"
-- display_when_anchor_hits: "12/15 games (80%)"

*/

