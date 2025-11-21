-- ============================================================
-- RPC: Get Positional Matchup Stats (V2 - Uses depth_chart_pos)
-- ============================================================
-- 
-- Updated to use depth_chart_pos (specific: PG, SG, SF, PF, C)
-- with fallback to position (generic: G, F, C, GF, FC)
--
-- Now includes closing line data for each game:
--   - closing_line: The closing line for the market
--   - closing_price_over/under: The over/under prices
--   - hit_over: Whether the player hit the over (true/false/null for push)
--   - Summary stats: avg_closing_line, over_hit_rate, games_with_lines
--
-- Usage:
--   SELECT * FROM get_positional_matchup_stats('PG', 1610612747, 'player_points');
--   SELECT * FROM get_positional_matchup_stats('C', 1610612744, 'player_rebounds', '2025-26', 50);
-- ============================================================

CREATE OR REPLACE FUNCTION get_positional_matchup_stats(
  p_position text,
  p_opponent_team_id integer,
  p_market text,
  p_season text DEFAULT '2025-26',
  p_limit integer DEFAULT 50
)
RETURNS jsonb
LANGUAGE plpgsql
AS $$
DECLARE
  result jsonb;
BEGIN
  WITH position_players AS (
    -- Match by depth_chart_pos first (specific: PG, SG, SF, PF, C)
    -- Fall back to position for players without depth_chart_pos
    SELECT nba_player_id
    FROM nba_players_hr
    WHERE 
      -- Primary: exact match on depth_chart_pos (cast to text for comparison)
      depth_chart_pos::text = UPPER(p_position)
      OR (
        -- Fallback: match on position if no depth_chart_pos
        depth_chart_pos IS NULL 
        AND (
          -- Exact match
          position::text = UPPER(p_position)
          -- Or handle generic positions (G matches PG/SG, F matches SF/PF)
          OR (UPPER(p_position) = 'PG' AND position::text = 'G')
          OR (UPPER(p_position) = 'SG' AND position::text = 'G')
          OR (UPPER(p_position) = 'SF' AND position::text = 'F')
          OR (UPPER(p_position) = 'PF' AND position::text = 'F')
          OR (UPPER(p_position) = 'C' AND position::text IN ('C', 'FC'))
          -- Handle combo positions
          OR (UPPER(p_position) IN ('SF', 'PF') AND position::text = 'GF')
          OR (UPPER(p_position) IN ('PF', 'C') AND position::text = 'FC')
        )
      )
  ),
  matchup_games AS (
    SELECT 
      bs.player_id,
      bs.pts,
      bs.reb,
      bs.ast,
      bs.fg3m,
      bs.blk,
      bs.stl,
      bs.tov,
      bs.fgm,
      bs.fga,
      bs.fg3a,
      bs.ftm,
      bs.fta,
      bs.minutes,
      bs.game_date,
      p.name as player_name,
      t.abbreviation as team_abbr,
      -- Use depth_chart_pos if available, else position
      COALESCE(p.depth_chart_pos::text, p.position::text) as player_position,
      -- Get the market stat based on market type
      CASE p_market
        WHEN 'player_points' THEN bs.pts
        WHEN 'player_rebounds' THEN bs.reb
        WHEN 'player_assists' THEN bs.ast
        WHEN 'player_threes_made' THEN bs.fg3m
        WHEN 'player_blocks' THEN bs.blk
        WHEN 'player_steals' THEN bs.stl
        WHEN 'player_turnovers' THEN bs.tov
        WHEN 'player_points_rebounds_assists' THEN (bs.pts + bs.reb + bs.ast)
        WHEN 'player_points_rebounds' THEN (bs.pts + bs.reb)
        WHEN 'player_points_assists' THEN (bs.pts + bs.ast)
        WHEN 'player_rebounds_assists' THEN (bs.reb + bs.ast)
        WHEN 'player_blocks_steals' THEN (bs.blk + bs.stl)
        ELSE bs.pts
      END as market_stat,
      -- Get closing line for this market
      CASE p_market
        WHEN 'player_points' THEN bs.closing_ln_player_points
        WHEN 'player_rebounds' THEN bs.closing_ln_player_rebounds
        WHEN 'player_assists' THEN bs.closing_ln_player_assists
        WHEN 'player_threes_made' THEN bs.closing_ln_player_threes_made
        WHEN 'player_blocks' THEN bs.closing_ln_player_blocks
        WHEN 'player_steals' THEN bs.closing_ln_player_steals
        WHEN 'player_turnovers' THEN bs.closing_ln_player_turnovers
        WHEN 'player_points_rebounds_assists' THEN bs.closing_ln_player_points_rebounds_assists
        WHEN 'player_points_rebounds' THEN bs.closing_ln_player_points_rebounds
        WHEN 'player_points_assists' THEN bs.closing_ln_player_points_assists
        WHEN 'player_rebounds_assists' THEN bs.closing_ln_player_rebounds_assists
        WHEN 'player_blocks_steals' THEN bs.closing_ln_player_blocks_steals
        ELSE NULL
      END as closing_line,
      -- Get over price for this market
      CASE p_market
        WHEN 'player_points' THEN bs.closing_price_over_player_points
        WHEN 'player_rebounds' THEN bs.closing_price_over_player_rebounds
        WHEN 'player_assists' THEN bs.closing_price_over_player_assists
        WHEN 'player_threes_made' THEN bs.closing_price_over_player_threes_made
        WHEN 'player_blocks' THEN bs.closing_price_over_player_blocks
        WHEN 'player_steals' THEN bs.closing_price_over_player_steals
        WHEN 'player_turnovers' THEN bs.closing_price_over_player_turnovers
        WHEN 'player_points_rebounds_assists' THEN bs.closing_price_over_player_points_rebounds_assists
        WHEN 'player_points_rebounds' THEN bs.closing_price_over_player_points_rebounds
        WHEN 'player_points_assists' THEN bs.closing_price_over_player_points_assists
        WHEN 'player_rebounds_assists' THEN bs.closing_price_over_player_rebounds_assists
        WHEN 'player_blocks_steals' THEN bs.closing_price_over_player_blocks_steals
        ELSE NULL
      END as closing_price_over,
      -- Get under price for this market
      CASE p_market
        WHEN 'player_points' THEN bs.closing_price_under_player_points
        WHEN 'player_rebounds' THEN bs.closing_price_under_player_rebounds
        WHEN 'player_assists' THEN bs.closing_price_under_player_assists
        WHEN 'player_threes_made' THEN bs.closing_price_under_player_threes_made
        WHEN 'player_blocks' THEN bs.closing_price_under_player_blocks
        WHEN 'player_steals' THEN bs.closing_price_under_player_steals
        WHEN 'player_turnovers' THEN bs.closing_price_under_player_turnovers
        WHEN 'player_points_rebounds_assists' THEN bs.closing_price_under_player_points_rebounds_assists
        WHEN 'player_points_rebounds' THEN bs.closing_price_under_player_points_rebounds
        WHEN 'player_points_assists' THEN bs.closing_price_under_player_points_assists
        WHEN 'player_rebounds_assists' THEN bs.closing_price_under_player_rebounds_assists
        WHEN 'player_blocks_steals' THEN bs.closing_price_under_player_blocks_steals
        ELSE NULL
      END as closing_price_under
    FROM nba_player_box_scores bs
    JOIN position_players pp ON bs.player_id = pp.nba_player_id
    JOIN nba_players_hr p ON bs.player_id = p.nba_player_id
    LEFT JOIN nba_teams t ON p.team_id = t.team_id
    WHERE bs.opponent_team_id = p_opponent_team_id
      AND bs.season = p_season
      AND bs.season_type != 'Preseason'
      AND bs.minutes IS NOT NULL
      AND bs.minutes > 0
    ORDER BY bs.game_date DESC
    LIMIT p_limit
  )
  SELECT jsonb_build_object(
    'position', UPPER(p_position),
    'opponent_team_id', p_opponent_team_id,
    'market', p_market,
    'season', p_season,
    'total_games', COUNT(*)::integer,
    'player_count', COUNT(DISTINCT player_id)::integer,
    'avg_stat', ROUND(AVG(market_stat), 1),
    'min_stat', MIN(market_stat),
    'max_stat', MAX(market_stat),
    'avg_points', ROUND(AVG(pts), 1),
    'avg_rebounds', ROUND(AVG(reb), 1),
    'avg_assists', ROUND(AVG(ast), 1),
    -- Closing line stats (only for games with closing lines)
    'avg_closing_line', ROUND(AVG(closing_line), 1),
    'games_with_lines', COUNT(closing_line)::integer,
    -- Hit rate: how often did the actual stat beat the closing line?
    'over_hit_count', SUM(CASE WHEN closing_line IS NOT NULL AND market_stat > closing_line THEN 1 ELSE 0 END)::integer,
    'under_hit_count', SUM(CASE WHEN closing_line IS NOT NULL AND market_stat < closing_line THEN 1 ELSE 0 END)::integer,
    'push_count', SUM(CASE WHEN closing_line IS NOT NULL AND market_stat = closing_line THEN 1 ELSE 0 END)::integer,
    'over_hit_rate', ROUND(
      100.0 * SUM(CASE WHEN closing_line IS NOT NULL AND market_stat > closing_line THEN 1 ELSE 0 END) 
      / NULLIF(COUNT(closing_line), 0), 1
    ),
    'recent_games', (
      SELECT jsonb_agg(
        jsonb_build_object(
          'player_id', player_id,
          'player_name', player_name,
          'team_abbr', team_abbr,
          'position', player_position,
          'date', game_date,
          'stat', market_stat,
          'closing_line', closing_line,
          'closing_price_over', closing_price_over,
          'closing_price_under', closing_price_under,
          'hit_over', CASE 
            WHEN closing_line IS NULL THEN NULL
            WHEN market_stat > closing_line THEN true
            WHEN market_stat < closing_line THEN false
            ELSE NULL  -- push
          END,
          'pts', pts,
          'reb', reb,
          'ast', ast,
          'fg3m', fg3m,
          'stl', stl,
          'blk', blk,
          'tov', tov,
          'fgm', fgm,
          'fga', fga,
          'minutes', minutes
        )
        ORDER BY game_date DESC
      )
      FROM (SELECT * FROM matchup_games LIMIT 20) recent
    )
  )
  INTO result
  FROM matchup_games;
  
  RETURN result;
END;
$$;

COMMENT ON FUNCTION get_positional_matchup_stats(text, integer, text, text, integer) IS 
'Get stats for players at a specific position against an opponent.
Uses depth_chart_pos (PG, SG, SF, PF, C) with fallback to position.
Returns averages, closing lines, hit rates, and recent game logs.
Includes closing_line, closing_price_over/under, and hit_over for each game.
Filters out preseason and 0-minute games.';

-- Grant permissions
GRANT EXECUTE ON FUNCTION get_positional_matchup_stats TO anon, authenticated;

