-- ============================================================================
-- RPC Function: get_all_team_defense_play_types
-- ============================================================================
-- Returns all teams' play type defense stats organized by play type
-- Similar to get_all_team_defense_stats but for Synergy play types
--
-- Usage:
--   SELECT get_all_team_defense_play_types();
--   SELECT get_all_team_defense_play_types('2025-26');
--
-- Returns JSON:
-- {
--   "season": "2025-26",
--   "generated_at": "2026-01-19T...",
--   "play_types": {
--     "Isolation": [
--       { "team_id": 123, "team_abbr": "OKC", "ppp_allowed": 0.85, "ppp_rank": 1, ... },
--       ...
--     ],
--     "PRBallHandler": [...],
--     "FreeThrows": [...],
--     ...
--   }
-- }
-- ============================================================================

CREATE OR REPLACE FUNCTION get_all_team_defense_play_types(
    p_season VARCHAR DEFAULT '2025-26'
)
RETURNS JSON
LANGUAGE plpgsql
STABLE
AS $$
DECLARE
    v_result JSON;
BEGIN
    SELECT json_build_object(
        'season', p_season,
        'generated_at', NOW(),
        'play_types', (
            SELECT json_object_agg(play_type, teams)
            FROM (
                -- Synergy play types
                SELECT 
                    pt.play_type,
                    json_agg(
                        json_build_object(
                            'team_id', pt.team_id,
                            'team_abbr', t.abbreviation,
                            'team_name', t.name,
                            'games_played', pt.games_played,
                            'possessions', pt.possessions,
                            'points_allowed', pt.points_allowed,
                            'ppp_allowed', pt.ppp_allowed,
                            'fg_pct_allowed', pt.fg_pct_allowed,
                            'ppp_rank', pt.ppp_rank,
                            'percentile', pt.percentile,
                            -- Matchup labels for filtering
                            'matchup_label', CASE 
                                WHEN pt.ppp_rank <= 10 THEN 'tough'
                                WHEN pt.ppp_rank >= 21 THEN 'favorable'
                                ELSE 'neutral'
                            END
                        )
                        ORDER BY pt.ppp_rank ASC
                    ) as teams
                FROM nba_team_defense_play_types pt
                JOIN nba_teams t ON t.team_id = pt.team_id
                WHERE pt.season = p_season
                GROUP BY pt.play_type
                
                UNION ALL
                
                -- Free Throws (from separate table)
                SELECT 
                    'FreeThrows' as play_type,
                    json_agg(
                        json_build_object(
                            'team_id', ft.team_id,
                            'team_abbr', t.abbreviation,
                            'team_name', t.name,
                            'games_played', ft.games_played,
                            'fta_allowed', ft.fta_allowed,
                            'fta_per_game', ft.fta_per_game,
                            'fta_rank', ft.fta_rank,
                            -- Use fta_rank as the primary rank for filtering
                            'ppp_rank', ft.fta_rank,
                            'matchup_label', CASE 
                                WHEN ft.fta_rank <= 10 THEN 'tough'
                                WHEN ft.fta_rank >= 21 THEN 'favorable'
                                ELSE 'neutral'
                            END
                        )
                        ORDER BY ft.fta_rank ASC
                    ) as teams
                FROM nba_team_fta_defense ft
                JOIN nba_teams t ON t.team_id = ft.team_id
                WHERE ft.season = p_season
                GROUP BY 1  -- Group by the literal 'FreeThrows'
            ) by_play_type
        ),
        -- Summary stats
        'summary', json_build_object(
            'total_teams', (
                SELECT COUNT(DISTINCT team_id) 
                FROM nba_team_defense_play_types 
                WHERE season = p_season
            ),
            'synergy_play_types', (
                SELECT COUNT(DISTINCT play_type) 
                FROM nba_team_defense_play_types 
                WHERE season = p_season
            ),
            'play_type_list', (
                SELECT json_agg(DISTINCT play_type ORDER BY play_type)
                FROM (
                    SELECT play_type FROM nba_team_defense_play_types WHERE season = p_season
                    UNION
                    SELECT 'FreeThrows' WHERE EXISTS (SELECT 1 FROM nba_team_fta_defense WHERE season = p_season)
                ) all_types
            )
        ),
        -- Display name mapping for UI
        'display_names', json_build_object(
            'Isolation', 'Isolation',
            'PRBallHandler', 'PNR Ball Handler',
            'PRRollman', 'PNR Roll Man',
            'Postup', 'Post Up',
            'Spotup', 'Spot Up',
            'Handoff', 'Handoff',
            'Cut', 'Cut',
            'OffScreen', 'Off Screen',
            'Transition', 'Transition',
            'Putbacks', 'Putbacks',
            'Misc', 'Miscellaneous',
            'FreeThrows', 'Free Throws'
        )
    ) INTO v_result;
    
    RETURN v_result;
END;
$$;

-- Grant permissions
GRANT EXECUTE ON FUNCTION get_all_team_defense_play_types(VARCHAR) TO anon, authenticated, service_role;

COMMENT ON FUNCTION get_all_team_defense_play_types IS 
'Returns all teams play type defense stats organized by play type.
PPP Rank 1 = best defense (lowest points per possession allowed).
FTA Rank 1 = best at preventing free throws (lowest FTA allowed).
Use for filtering: tough (1-10), neutral (11-20), favorable (21-30).';
