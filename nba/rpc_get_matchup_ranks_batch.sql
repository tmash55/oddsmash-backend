-- ============================================================
-- RPC: Get Matchup Ranks for Multiple Players (Batch)
-- ============================================================
-- Efficient batch lookup for hit rate table display.
-- Takes arrays of player_ids, markets, and opponent_team_ids.
--
-- Rank 1 = best defense (allows least) = HARDEST matchup
-- Rank 30 = worst defense (allows most) = EASIEST matchup
--
-- Usage:
--   SELECT * FROM get_matchup_ranks_batch(
--     ARRAY[203507, 201566],
--     ARRAY['player_points', 'player_rebounds'],
--     ARRAY[1610612747, 1610612744]
--   );
-- ============================================================

DROP FUNCTION IF EXISTS get_matchup_ranks_batch(BIGINT[], TEXT[], BIGINT[]);

CREATE OR REPLACE FUNCTION get_matchup_ranks_batch(
    p_player_ids BIGINT[],
    p_markets TEXT[],
    p_opponent_team_ids BIGINT[]
)
RETURNS TABLE (
    player_id BIGINT,
    market TEXT,
    opponent_team_id BIGINT,
    player_position TEXT,
    matchup_rank INTEGER,
    rank_label TEXT,
    avg_allowed NUMERIC,
    matchup_quality TEXT
)
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
BEGIN
    RETURN QUERY
    WITH requests AS (
        SELECT 
            p_player_ids[i] AS pid,
            p_markets[i] AS mkt,
            p_opponent_team_ids[i] AS opp_id
        FROM generate_series(1, array_length(p_player_ids, 1)) AS i
    ),
    player_positions AS (
        SELECT 
            p.nba_player_id,
            CASE 
                WHEN COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT) = 'G' THEN 'PG'
                WHEN COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT) = 'F' THEN 'SF'
                WHEN COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT) IN ('G-F', 'F-G') THEN 'SF'
                WHEN COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT) IN ('F-C', 'C-F') THEN 'PF'
                ELSE COALESCE(p.depth_chart_pos::TEXT, p.position::TEXT)
            END AS mapped_pos
        FROM nba_players_hr p
        WHERE p.nba_player_id = ANY(p_player_ids)
    ),
    ranked_data AS (
        SELECT 
            req.pid,
            req.mkt,
            req.opp_id,
            pp.mapped_pos,
            -- All rank columns now exist
            CASE req.mkt
                WHEN 'player_points' THEN def.pts_rank
                WHEN 'player_rebounds' THEN def.reb_rank
                WHEN 'player_assists' THEN def.ast_rank
                WHEN 'player_threes_made' THEN def.fg3m_rank
                WHEN 'player_steals' THEN def.stl_rank
                WHEN 'player_blocks' THEN def.blk_rank
                WHEN 'player_turnovers' THEN def.tov_rank
                WHEN 'player_points_rebounds_assists' THEN def.pra_rank
                WHEN 'player_points_rebounds' THEN def.pr_rank
                WHEN 'player_points_assists' THEN def.pa_rank
                WHEN 'player_rebounds_assists' THEN def.ra_rank
                WHEN 'player_blocks_steals' THEN def.bs_rank
                ELSE NULL
            END AS the_rank,
            -- All avg columns exist
            CASE req.mkt
                WHEN 'player_points' THEN def.pts_avg
                WHEN 'player_rebounds' THEN def.reb_avg
                WHEN 'player_assists' THEN def.ast_avg
                WHEN 'player_threes_made' THEN def.fg3m_avg
                WHEN 'player_steals' THEN def.stl_avg
                WHEN 'player_blocks' THEN def.blk_avg
                WHEN 'player_turnovers' THEN def.tov_avg
                WHEN 'player_points_rebounds_assists' THEN def.pra_avg
                WHEN 'player_points_rebounds' THEN def.pr_avg
                WHEN 'player_points_assists' THEN def.pa_avg
                WHEN 'player_rebounds_assists' THEN def.ra_avg
                WHEN 'player_blocks_steals' THEN def.bs_avg
                ELSE NULL
            END AS the_avg
        FROM requests req
        LEFT JOIN player_positions pp ON pp.nba_player_id = req.pid
        LEFT JOIN nba_team_defense_by_position def 
            ON def.team_id = req.opp_id 
            AND def.position = pp.mapped_pos
            AND def.season = '2025-26'
    )
    SELECT 
        rd.pid AS player_id,
        rd.mkt AS market,
        rd.opp_id AS opponent_team_id,
        rd.mapped_pos AS player_position,
        rd.the_rank AS matchup_rank,
        CASE 
            WHEN rd.the_rank IS NULL THEN NULL
            ELSE rd.the_rank::TEXT || 
                CASE 
                    WHEN rd.the_rank IN (11, 12, 13) THEN 'th'
                    WHEN rd.the_rank % 10 = 1 THEN 'st'
                    WHEN rd.the_rank % 10 = 2 THEN 'nd'
                    WHEN rd.the_rank % 10 = 3 THEN 'rd'
                    ELSE 'th'
                END
        END AS rank_label,
        ROUND(rd.the_avg, 1) AS avg_allowed,
        CASE
            WHEN rd.the_rank IS NULL THEN NULL
            WHEN rd.the_rank <= 10 THEN 'unfavorable'  -- Best defense = hardest matchup
            WHEN rd.the_rank <= 20 THEN 'neutral'
            ELSE 'favorable'  -- Worst defense = easiest matchup
        END AS matchup_quality
    FROM ranked_data rd;
END;
$$;

-- Grant access
GRANT EXECUTE ON FUNCTION get_matchup_ranks_batch(BIGINT[], TEXT[], BIGINT[]) TO authenticated;
GRANT EXECUTE ON FUNCTION get_matchup_ranks_batch(BIGINT[], TEXT[], BIGINT[]) TO anon;
GRANT EXECUTE ON FUNCTION get_matchup_ranks_batch(BIGINT[], TEXT[], BIGINT[]) TO service_role;

-- ============================================================
-- Example usage:
-- ============================================================
-- SELECT * FROM get_matchup_ranks_batch(
--     ARRAY[203507, 201566, 203954]::BIGINT[],
--     ARRAY['player_points', 'player_rebounds', 'player_assists']::TEXT[],
--     ARRAY[1610612747, 1610612744, 1610612738]::BIGINT[]
-- );
--
-- Returns:
-- | player_id | market          | opponent_team_id | player_position | matchup_rank | rank_label | avg_allowed | matchup_quality |
-- |-----------|-----------------|------------------|-----------------|--------------|------------|-------------|-----------------|
-- | 203507    | player_points   | 1610612747       | PF              | 5            | 5th        | 18.5        | unfavorable     |  -- Rank 5 = top defense = hard matchup
-- | 201566    | player_rebounds | 1610612744       | C               | 12           | 12th       | 11.2        | neutral         |
-- | 203954    | player_assists  | 1610612738       | PG              | 28           | 28th       | 8.5         | favorable       |  -- Rank 28 = weak defense = easy matchup
-- ============================================================
