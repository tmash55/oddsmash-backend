-- ============================================================
-- RPC: Get Matchup Rank for Player vs Opponent
-- ============================================================
-- Returns the opponent's defensive rank for the player's position
-- and the specified market. Used in hit rate table matchup column.
--
-- Usage:
--   SELECT * FROM get_matchup_rank(203507, 'player_points', 1610612747);
--   -- Returns: { rank: 5, rank_label: "5th", avg_allowed: 24.5, ... }
--
-- Rank 1 = best defense (allows least) = HARDEST matchup for the player
-- Rank 30 = worst defense (allows most) = EASIEST matchup for the player
-- ============================================================

DROP FUNCTION IF EXISTS get_matchup_rank(BIGINT, TEXT, BIGINT);

CREATE OR REPLACE FUNCTION get_matchup_rank(
    p_player_id BIGINT,
    p_market TEXT,
    p_opponent_team_id BIGINT
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_position TEXT;
    v_rank INTEGER;
    v_avg NUMERIC;
    v_league_avg NUMERIC;
    v_result JSONB;
BEGIN
    -- Step 1: Get player's position (prefer depth_chart_pos over generic position)
    SELECT 
        COALESCE(depth_chart_pos::TEXT, position::TEXT)
    INTO v_position
    FROM nba_players_hr
    WHERE nba_player_id = p_player_id;
    
    IF v_position IS NULL THEN
        RETURN jsonb_build_object(
            'error', 'Player not found or no position',
            'player_id', p_player_id
        );
    END IF;
    
    -- Step 2: Map generic positions to specific if needed
    IF v_position = 'G' THEN
        v_position := 'PG';
    ELSIF v_position = 'F' THEN
        v_position := 'SF';
    ELSIF v_position IN ('G-F', 'F-G') THEN
        v_position := 'SF';
    ELSIF v_position IN ('F-C', 'C-F') THEN
        v_position := 'PF';
    END IF;
    
    -- Step 3: Get rank and average based on market
    SELECT
        CASE p_market
            WHEN 'player_points' THEN pts_rank
            WHEN 'player_rebounds' THEN reb_rank
            WHEN 'player_assists' THEN ast_rank
            WHEN 'player_threes_made' THEN fg3m_rank
            WHEN 'player_steals' THEN stl_rank
            WHEN 'player_blocks' THEN blk_rank
            WHEN 'player_turnovers' THEN tov_rank
            WHEN 'player_points_rebounds_assists' THEN pra_rank
            WHEN 'player_points_rebounds' THEN pr_rank
            WHEN 'player_points_assists' THEN pa_rank
            WHEN 'player_rebounds_assists' THEN ra_rank
            WHEN 'player_blocks_steals' THEN bs_rank
            ELSE NULL
        END,
        CASE p_market
            WHEN 'player_points' THEN pts_avg
            WHEN 'player_rebounds' THEN reb_avg
            WHEN 'player_assists' THEN ast_avg
            WHEN 'player_threes_made' THEN fg3m_avg
            WHEN 'player_blocks' THEN blk_avg
            WHEN 'player_steals' THEN stl_avg
            WHEN 'player_points_rebounds_assists' THEN pra_avg
            WHEN 'player_points_rebounds' THEN pr_avg
            WHEN 'player_points_assists' THEN pa_avg
            WHEN 'player_rebounds_assists' THEN ra_avg
            WHEN 'player_turnovers' THEN tov_avg
            WHEN 'player_blocks_steals' THEN bs_avg
            ELSE NULL
        END
    INTO v_rank, v_avg
    FROM nba_team_defense_by_position
    WHERE team_id = p_opponent_team_id
      AND position = v_position
      AND season = '2025-26';
    
    -- Step 4: Get league average for this position + stat
    SELECT
        AVG(CASE p_market
            WHEN 'player_points' THEN pts_avg
            WHEN 'player_rebounds' THEN reb_avg
            WHEN 'player_assists' THEN ast_avg
            WHEN 'player_threes_made' THEN fg3m_avg
            WHEN 'player_steals' THEN stl_avg
            WHEN 'player_blocks' THEN blk_avg
            WHEN 'player_turnovers' THEN tov_avg
            WHEN 'player_points_rebounds_assists' THEN pra_avg
            WHEN 'player_points_rebounds' THEN pr_avg
            WHEN 'player_points_assists' THEN pa_avg
            WHEN 'player_rebounds_assists' THEN ra_avg
            WHEN 'player_blocks_steals' THEN bs_avg
            ELSE NULL
        END)
    INTO v_league_avg
    FROM nba_team_defense_by_position
    WHERE position = v_position
      AND season = '2025-26';
    
    -- Step 5: Build result
    -- Return avg even if no rank (some markets don't have ranks)
    IF v_avg IS NULL THEN
        RETURN jsonb_build_object(
            'error', 'No defense data found',
            'player_id', p_player_id,
            'position', v_position,
            'opponent_team_id', p_opponent_team_id,
            'market', p_market
        );
    END IF;
    
    v_result := jsonb_build_object(
        'rank', v_rank,  -- May be NULL for markets without rank columns
        'rank_label', CASE 
            WHEN v_rank IS NULL THEN NULL
            ELSE v_rank || CASE 
                WHEN v_rank IN (11, 12, 13) THEN 'th'
                WHEN v_rank % 10 = 1 THEN 'st'
                WHEN v_rank % 10 = 2 THEN 'nd'
                WHEN v_rank % 10 = 3 THEN 'rd'
                ELSE 'th'
            END
        END,
        'avg_allowed', ROUND(v_avg, 1),
        'league_avg', ROUND(v_league_avg, 1),
        'differential', ROUND(v_avg - v_league_avg, 1),
        'position', v_position,
        'matchup_quality', CASE
            WHEN v_rank IS NULL THEN NULL
            WHEN v_rank <= 10 THEN 'unfavorable'  -- Best defense = hardest matchup
            WHEN v_rank <= 20 THEN 'neutral'
            ELSE 'favorable'  -- Worst defense = easiest matchup
        END,
        'opponent_team_id', p_opponent_team_id,
        'market', p_market
    );
    
    RETURN v_result;
END;
$$;

-- Grant access
GRANT EXECUTE ON FUNCTION get_matchup_rank(BIGINT, TEXT, BIGINT) TO authenticated;
GRANT EXECUTE ON FUNCTION get_matchup_rank(BIGINT, TEXT, BIGINT) TO anon;
GRANT EXECUTE ON FUNCTION get_matchup_rank(BIGINT, TEXT, BIGINT) TO service_role;

-- ============================================================
-- Example usage and expected output:
-- ============================================================
-- SELECT get_matchup_rank(203507, 'player_points', 1610612747);
--
-- Returns:
-- {
--   "rank": 5,
--   "rank_label": "5th",
--   "avg_allowed": 18.5,
--   "league_avg": 21.2,
--   "differential": -2.7,
--   "position": "PF",
--   "matchup_quality": "unfavorable",  -- Rank 5 = top defense = hard matchup
--   "opponent_team_id": 1610612747,
--   "market": "player_points"
-- }
--
-- Rank 1-10: unfavorable (best defenses = hardest matchups)
-- Rank 11-20: neutral
-- Rank 21-30: favorable (worst defenses = easiest matchups)
-- ============================================================
