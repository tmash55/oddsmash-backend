-- RPC Function: Get Player Box Scores
-- Returns all box scores for a specific player with game context

DROP FUNCTION IF EXISTS get_player_box_scores(integer, text, integer);

CREATE OR REPLACE FUNCTION get_player_box_scores(
    p_player_id integer,
    p_season text DEFAULT '2025-26',
    p_limit integer DEFAULT 50
)
RETURNS jsonb
LANGUAGE plpgsql
AS $$
DECLARE
    output_result jsonb;
BEGIN
    WITH player_info AS (
        SELECT 
            p.nba_player_id,
            p.name,
            p.first_name,
            p.last_name,
            p.position,
            p.jersey_number,
            p.team_id,
            t.abbreviation as team_abbr,
            t.name as team_name,
            p.injury_status,
            p.injury_notes
        FROM nba_players_hr p
        LEFT JOIN nba_teams t ON p.team_id = t.team_id
        WHERE p.nba_player_id = p_player_id
    ),
    box_scores AS (
        SELECT 
            bs.game_id,
            bs.game_date,
            bs.season,
            bs.season_type,
            bs.home_away,
            bs.opponent_team_id,
            opp.abbreviation as opponent_abbr,
            opp.name as opponent_name,
            -- Core stats
            bs.minutes,
            bs.pts,
            bs.reb,
            bs.ast,
            bs.stl,
            bs.blk,
            bs.tov,
            bs.fouls,
            -- Shooting
            bs.fgm,
            bs.fga,
            bs.fg_pct,
            bs.fg3m,
            bs.fg3a,
            bs.fg3_pct,
            bs.ftm,
            bs.fta,
            bs.ft_pct,
            -- Rebounds breakdown
            bs.oreb,
            bs.dreb,
            -- Advanced
            bs.plus_minus,
            bs.usage_pct,
            bs.ts_pct,
            bs.efg_pct,
            bs.off_rating,
            bs.def_rating,
            bs.net_rating,
            bs.pace,
            bs.pie,
            -- Tracking
            bs.passes,
            bs.potential_off_reb,
            bs.potential_def_reb,
            bs.potential_reb,
            -- Combo stats
            (bs.pts + bs.reb + bs.ast) as pra,
            (bs.pts + bs.reb) as pr,
            (bs.pts + bs.ast) as pa,
            (bs.reb + bs.ast) as ra,
            (bs.blk + bs.stl) as bs_combo,
            -- Game result
            g.home_team_score,
            g.away_team_score,
            CASE 
                WHEN bs.home_away = 'H' THEN 
                    CASE WHEN g.home_team_score > g.away_team_score THEN 'W' ELSE 'L' END
                ELSE 
                    CASE WHEN g.away_team_score > g.home_team_score THEN 'W' ELSE 'L' END
            END as game_result,
            CASE 
                WHEN bs.home_away = 'H' THEN g.home_team_score - g.away_team_score
                ELSE g.away_team_score - g.home_team_score
            END as margin
        FROM nba_player_box_scores bs
        LEFT JOIN nba_teams opp ON bs.opponent_team_id = opp.team_id
        LEFT JOIN nba_games_hr g ON bs.game_id = g.game_id
        WHERE bs.player_id = p_player_id
          AND bs.season = p_season
          AND bs.season_type != 'Preseason'
        ORDER BY bs.game_date DESC
        LIMIT p_limit
    ),
    season_totals AS (
        SELECT 
            COUNT(*) as games_played,
            ROUND(AVG(pts), 1) as avg_points,
            ROUND(AVG(reb), 1) as avg_rebounds,
            ROUND(AVG(ast), 1) as avg_assists,
            ROUND(AVG(stl), 1) as avg_steals,
            ROUND(AVG(blk), 1) as avg_blocks,
            ROUND(AVG(fg3m), 1) as avg_threes,
            ROUND(AVG(minutes), 1) as avg_minutes,
            ROUND(AVG(pts + reb + ast), 1) as avg_pra,
            ROUND(AVG(usage_pct), 1) as avg_usage,
            -- Shooting percentages
            ROUND(SUM(fgm)::numeric / NULLIF(SUM(fga), 0) * 100, 1) as fg_pct,
            ROUND(SUM(fg3m)::numeric / NULLIF(SUM(fg3a), 0) * 100, 1) as fg3_pct,
            ROUND(SUM(ftm)::numeric / NULLIF(SUM(fta), 0) * 100, 1) as ft_pct,
            -- Win/Loss
            SUM(CASE WHEN game_result = 'W' THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN game_result = 'L' THEN 1 ELSE 0 END) as losses
        FROM box_scores
    )
    SELECT jsonb_build_object(
        'player', (
            SELECT jsonb_build_object(
                'player_id', nba_player_id,
                'name', name,
                'first_name', first_name,
                'last_name', last_name,
                'position', position,
                'jersey_number', jersey_number,
                'team_id', team_id,
                'team_abbr', team_abbr,
                'team_name', team_name,
                'injury_status', injury_status,
                'injury_notes', injury_notes
            )
            FROM player_info
        ),
        'season', p_season,
        'season_summary', (
            SELECT jsonb_build_object(
                'games_played', games_played,
                'record', wins || '-' || losses,
                'avg_points', avg_points,
                'avg_rebounds', avg_rebounds,
                'avg_assists', avg_assists,
                'avg_steals', avg_steals,
                'avg_blocks', avg_blocks,
                'avg_threes', avg_threes,
                'avg_minutes', avg_minutes,
                'avg_pra', avg_pra,
                'avg_usage', avg_usage,
                'fg_pct', fg_pct,
                'fg3_pct', fg3_pct,
                'ft_pct', ft_pct
            )
            FROM season_totals
        ),
        'games', COALESCE((
            SELECT jsonb_agg(
                jsonb_build_object(
                    'game_id', game_id,
                    'date', game_date,
                    'season_type', season_type,
                    'home_away', home_away,
                    'opponent_team_id', opponent_team_id,
                    'opponent_abbr', opponent_abbr,
                    'opponent_name', opponent_name,
                    'result', game_result,
                    'margin', margin,
                    'team_score', CASE WHEN home_away = 'H' THEN home_team_score ELSE away_team_score END,
                    'opponent_score', CASE WHEN home_away = 'H' THEN away_team_score ELSE home_team_score END,
                    -- Core stats
                    'minutes', minutes,
                    'pts', pts,
                    'reb', reb,
                    'ast', ast,
                    'stl', stl,
                    'blk', blk,
                    'tov', tov,
                    'fouls', fouls,
                    -- Shooting
                    'fgm', fgm,
                    'fga', fga,
                    'fg_pct', fg_pct,
                    'fg3m', fg3m,
                    'fg3a', fg3a,
                    'fg3_pct', fg3_pct,
                    'ftm', ftm,
                    'fta', fta,
                    'ft_pct', ft_pct,
                    -- Rebounds breakdown
                    'oreb', oreb,
                    'dreb', dreb,
                    -- Advanced
                    'plus_minus', plus_minus,
                    'usage_pct', usage_pct,
                    'ts_pct', ts_pct,
                    'efg_pct', efg_pct,
                    'off_rating', off_rating,
                    'def_rating', def_rating,
                    'net_rating', net_rating,
                    'pace', pace,
                    'pie', pie,
                    -- Tracking
                    'passes', passes,
                    'potential_reb', potential_reb,
                    -- Combo stats
                    'pra', pra,
                    'pr', pr,
                    'pa', pa,
                    'ra', ra,
                    'bs', bs_combo
                )
                ORDER BY game_date DESC
            )
            FROM box_scores
        ), '[]'::jsonb)
    ) INTO output_result;
    
    RETURN output_result;
END;
$$;

COMMENT ON FUNCTION get_player_box_scores(integer, text, integer) IS 
'Get all box scores for a player with game context and season summary.

Parameters:
  - p_player_id: NBA player ID
  - p_season: Season (default: 2025-26)
  - p_limit: Max games to return (default: 50)

Returns:
  - player: Basic player info
  - season_summary: Averages and totals for the season
  - games: Array of game-by-game box scores

Example: SELECT get_player_box_scores(201939, ''2025-26'', 20);
';

-- Example queries
-- SELECT get_player_box_scores(201939);  -- Stephen Curry, current season, last 50 games
-- SELECT get_player_box_scores(2544, '2024-25', 82);  -- LeBron, last season, all games

