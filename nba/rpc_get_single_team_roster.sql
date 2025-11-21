-- RPC Function: Get Single Team Roster with Injury Status and Season Averages
-- Simpler version for getting just one team's players

DROP FUNCTION IF EXISTS get_team_roster(integer, text);

CREATE OR REPLACE FUNCTION get_team_roster(
    p_team_id integer,
    p_season text DEFAULT '2025-26'
)
RETURNS jsonb
LANGUAGE plpgsql
AS $$
DECLARE
    result jsonb;
BEGIN
    WITH player_season_stats AS (
        SELECT 
            bs.player_id,
            COUNT(*) as games_played,
            ROUND(AVG(bs.pts), 1) as avg_points,
            ROUND(AVG(bs.reb), 1) as avg_rebounds,
            ROUND(AVG(bs.ast), 1) as avg_assists,
            ROUND(AVG(bs.fg3m), 1) as avg_threes,
            ROUND(AVG(bs.blk), 1) as avg_blocks,
            ROUND(AVG(bs.stl), 1) as avg_steals,
            ROUND(AVG(bs.minutes), 1) as avg_minutes,
            ROUND(AVG(bs.pts + bs.reb + bs.ast), 1) as avg_pra,
            ROUND(AVG(bs.usage_pct), 1) as avg_usage
        FROM nba_player_box_scores bs
        WHERE bs.season = p_season
          AND bs.season_type != 'Preseason'
          AND bs.minutes IS NOT NULL
          AND bs.minutes > 0
          AND bs.player_id IN (
              SELECT nba_player_id FROM nba_players_hr WHERE team_id = p_team_id
          )
        GROUP BY bs.player_id
    )
    SELECT jsonb_build_object(
        'team_id', p_team_id,
        'team_abbr', t.abbreviation,
        'team_name', t.name,
        'player_count', (SELECT COUNT(*) FROM nba_players_hr WHERE team_id = p_team_id AND status = 'active'),
        'players', COALESCE((
            SELECT jsonb_agg(
                jsonb_build_object(
                    'player_id', p.nba_player_id,
                    'name', p.name,
                    'position', p.position,
                    'jersey_number', p.jersey_number,
                    'injury_status', p.injury_status,
                    'injury_notes', p.injury_notes,
                    'games_played', COALESCE(s.games_played, 0),
                    'avg_points', s.avg_points,
                    'avg_rebounds', s.avg_rebounds,
                    'avg_assists', s.avg_assists,
                    'avg_threes', s.avg_threes,
                    'avg_blocks', s.avg_blocks,
                    'avg_steals', s.avg_steals,
                    'avg_minutes', s.avg_minutes,
                    'avg_pra', s.avg_pra,
                    'avg_usage', s.avg_usage
                )
                ORDER BY COALESCE(s.avg_minutes, 0) DESC, p.jersey_number
            )
            FROM nba_players_hr p
            LEFT JOIN player_season_stats s ON p.nba_player_id = s.player_id
            WHERE p.team_id = p_team_id
              AND p.status = 'active'
        ), '[]'::jsonb)
    ) INTO result
    FROM nba_teams t
    WHERE t.team_id = p_team_id;
    
    RETURN result;
END;
$$;

COMMENT ON FUNCTION get_team_roster(integer, text) IS 
'Get all players for a single team with injury status and season averages.
Players sorted by average minutes (starters first).

Parameters:
  - p_team_id: Team ID
  - p_season: Season (default: 2025-26)

Example: SELECT get_team_roster(1610612744, ''2025-26'');
';









