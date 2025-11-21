-- RPC Function: Get Team Rosters with Injury Status and Season Averages
-- Returns players from both teams for a matchup view

DROP FUNCTION IF EXISTS get_team_rosters(integer, integer, text);

CREATE OR REPLACE FUNCTION get_team_rosters(
    p_team_id integer,
    p_opponent_team_id integer,
    p_season text DEFAULT '2025-26'
)
RETURNS jsonb
LANGUAGE plpgsql
AS $$
DECLARE
    result jsonb;
BEGIN
    WITH player_season_stats AS (
        -- Calculate season averages for all players on both teams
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
            -- Last 5 games averages
            ROUND(AVG(CASE WHEN rn <= 5 THEN bs.pts END), 1) as l5_points,
            ROUND(AVG(CASE WHEN rn <= 5 THEN bs.reb END), 1) as l5_rebounds,
            ROUND(AVG(CASE WHEN rn <= 5 THEN bs.ast END), 1) as l5_assists
        FROM (
            SELECT 
                bs.*,
                ROW_NUMBER() OVER (PARTITION BY bs.player_id ORDER BY bs.game_date DESC) as rn
            FROM nba_player_box_scores bs
            WHERE bs.season = p_season
              AND bs.season_type != 'Preseason'
              AND bs.minutes IS NOT NULL
              AND bs.minutes > 0
        ) bs
        WHERE bs.player_id IN (
            SELECT nba_player_id FROM nba_players_hr WHERE team_id IN (p_team_id, p_opponent_team_id)
        )
        GROUP BY bs.player_id
    ),
    team_players AS (
        SELECT 
            p.nba_player_id as player_id,
            p.name,
            p.first_name,
            p.last_name,
            p.position,
            p.jersey_number,
            p.team_id,
            t.abbreviation as team_abbr,
            t.name as team_name,
            p.injury_status,
            p.injury_notes,
            p.status as player_status,
            COALESCE(s.games_played, 0) as games_played,
            s.avg_points,
            s.avg_rebounds,
            s.avg_assists,
            s.avg_threes,
            s.avg_blocks,
            s.avg_steals,
            s.avg_minutes,
            s.avg_pra,
            s.l5_points,
            s.l5_rebounds,
            s.l5_assists,
            CASE 
                WHEN p.team_id = p_team_id THEN 'team'
                ELSE 'opponent'
            END as roster_type
        FROM nba_players_hr p
        LEFT JOIN nba_teams t ON p.team_id = t.team_id
        LEFT JOIN player_season_stats s ON p.nba_player_id = s.player_id
        WHERE p.team_id IN (p_team_id, p_opponent_team_id)
          AND p.status = 'active'
        ORDER BY 
            p.team_id,
            COALESCE(s.avg_minutes, 0) DESC,  -- Sort by playing time
            p.jersey_number
    )
    SELECT jsonb_build_object(
        'team', (
            SELECT jsonb_build_object(
                'team_id', p_team_id,
                'team_abbr', (SELECT abbreviation FROM nba_teams WHERE team_id = p_team_id),
                'team_name', (SELECT name FROM nba_teams WHERE team_id = p_team_id),
                'players', COALESCE((
                    SELECT jsonb_agg(
                        jsonb_build_object(
                            'player_id', player_id,
                            'name', name,
                            'first_name', first_name,
                            'last_name', last_name,
                            'position', position,
                            'jersey_number', jersey_number,
                            'injury_status', injury_status,
                            'injury_notes', injury_notes,
                            'player_status', player_status,
                            'games_played', games_played,
                            'season_avg', jsonb_build_object(
                                'points', avg_points,
                                'rebounds', avg_rebounds,
                                'assists', avg_assists,
                                'threes', avg_threes,
                                'blocks', avg_blocks,
                                'steals', avg_steals,
                                'minutes', avg_minutes,
                                'pra', avg_pra
                            ),
                            'last_5_avg', jsonb_build_object(
                                'points', l5_points,
                                'rebounds', l5_rebounds,
                                'assists', l5_assists
                            )
                        )
                        ORDER BY COALESCE(avg_minutes, 0) DESC
                    )
                    FROM team_players
                    WHERE roster_type = 'team'
                ), '[]'::jsonb)
            )
        ),
        'opponent', (
            SELECT jsonb_build_object(
                'team_id', p_opponent_team_id,
                'team_abbr', (SELECT abbreviation FROM nba_teams WHERE team_id = p_opponent_team_id),
                'team_name', (SELECT name FROM nba_teams WHERE team_id = p_opponent_team_id),
                'players', COALESCE((
                    SELECT jsonb_agg(
                        jsonb_build_object(
                            'player_id', player_id,
                            'name', name,
                            'first_name', first_name,
                            'last_name', last_name,
                            'position', position,
                            'jersey_number', jersey_number,
                            'injury_status', injury_status,
                            'injury_notes', injury_notes,
                            'player_status', player_status,
                            'games_played', games_played,
                            'season_avg', jsonb_build_object(
                                'points', avg_points,
                                'rebounds', avg_rebounds,
                                'assists', avg_assists,
                                'threes', avg_threes,
                                'blocks', avg_blocks,
                                'steals', avg_steals,
                                'minutes', avg_minutes,
                                'pra', avg_pra
                            ),
                            'last_5_avg', jsonb_build_object(
                                'points', l5_points,
                                'rebounds', l5_rebounds,
                                'assists', l5_assists
                            )
                        )
                        ORDER BY COALESCE(avg_minutes, 0) DESC
                    )
                    FROM team_players
                    WHERE roster_type = 'opponent'
                ), '[]'::jsonb)
            )
        )
    ) INTO result;
    
    RETURN result;
END;
$$;

COMMENT ON FUNCTION get_team_rosters(integer, integer, text) IS 
'Get players from both teams for a matchup view.
Returns player info, injury status, and season/L5 averages.
Players sorted by average minutes (starters first).

Parameters:
  - p_team_id: The main team ID
  - p_opponent_team_id: The opposing team ID  
  - p_season: Season (default: 2025-26)

Example usage:
  SELECT get_team_rosters(1610612744, 1610612747, ''2025-26'');
  -- Returns Warriors vs Lakers rosters
';

-- Example queries
-- SELECT get_team_rosters(1610612744, 1610612747);  -- Warriors vs Lakers
-- SELECT get_team_rosters(1610612738, 1610612751);  -- Celtics vs Nets









