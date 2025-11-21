-- Update get_positional_matchup_stats RPC function to include player team abbreviation
-- Run this migration to add team_abbr to the recent_games output

DROP FUNCTION IF EXISTS get_positional_matchup_stats(integer, text, text, integer);

CREATE OR REPLACE FUNCTION get_positional_matchup_stats(
    p_opponent_team_id integer,
    p_position text,
    p_season text DEFAULT '2025-26',
    p_limit integer DEFAULT 10
)
RETURNS json
LANGUAGE plpgsql
AS $$
DECLARE
    result json;
BEGIN
    WITH matchup_games AS (
        SELECT 
            bs.player_id,
            bs.game_id,
            bs.game_date,
            bs.pts,
            bs.reb,
            bs.ast,
            bs.blk,
            bs.stl,
            bs.fgm,
            bs.fga,
            bs.fg3a,
            bs.ftm,
            bs.fta,
            bs.minutes
        FROM nba_player_box_scores bs
        INNER JOIN nba_players_hr p ON bs.player_id = p.nba_player_id
        WHERE bs.opponent_team_id = p_opponent_team_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND p.position = p_position::nba_position
          AND bs.minutes IS NOT NULL
          AND bs.minutes > 0
        ORDER BY bs.game_date DESC
        LIMIT p_limit
    ),
    stats AS (
        SELECT
            COUNT(DISTINCT mg.player_id) as player_count,
            COUNT(*) as total_games,
            ROUND(AVG(mg.pts), 1) as avg_stat,
            MIN(mg.pts) as min_stat,
            MAX(mg.pts) as max_stat,
            ROUND(AVG(mg.pts), 1) as avg_points,
            ROUND(AVG(mg.reb), 1) as avg_rebounds,
            ROUND(AVG(mg.ast), 1) as avg_assists
        FROM matchup_games mg
    ),
    recent_games AS (
        SELECT 
            p.name as player_name,
            t.abbreviation as team_abbr,
            mg.game_date::date as date,
            mg.pts as stat,
            mg.pts,
            mg.reb,
            mg.ast,
            mg.minutes
        FROM matchup_games mg
        INNER JOIN nba_players_hr p ON mg.player_id = p.nba_player_id
        LEFT JOIN nba_teams t ON p.team_id = t.team_id
        ORDER BY mg.game_date DESC
        LIMIT p_limit
    )
    SELECT json_build_object(
        'player_count', s.player_count,
        'total_games', s.total_games,
        'avg_stat', s.avg_stat,
        'min_stat', s.min_stat,
        'max_stat', s.max_stat,
        'avg_points', s.avg_points,
        'avg_rebounds', s.avg_rebounds,
        'avg_assists', s.avg_assists,
        'recent_games', COALESCE((
            SELECT json_agg(row_to_json(rg))
            FROM recent_games rg
        ), '[]'::json)
    ) INTO result
    FROM stats s;

    RETURN result;
END;
$$;

-- Add comment
COMMENT ON FUNCTION get_positional_matchup_stats(integer, text, text, integer) IS 
'Get stats for players at a specific position against an opponent. 
Returns averages and recent game logs WITH team abbreviations.
Filters out preseason games and games with 0/null minutes.';

-- Example usage:
-- SELECT get_positional_matchup_stats(1610612765, 'G', '2025-26', 10);









