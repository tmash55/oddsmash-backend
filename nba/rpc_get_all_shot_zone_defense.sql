-- ============================================================================
-- RPC Function: get_all_team_defense_shot_zones
-- ============================================================================
-- Returns all teams' shot zone defense stats organized by zone
-- Similar to get_all_team_defense_stats but for shot zones
--
-- Usage:
--   SELECT get_all_team_defense_shot_zones();
--   SELECT get_all_team_defense_shot_zones('2025-26');
--
-- Returns JSON:
-- {
--   "season": "2025-26",
--   "generated_at": "2026-01-19T...",
--   "zones": {
--     "Restricted Area": [
--       { "team_id": 123, "team_abbr": "OKC", "opp_fg_pct": 0.58, "rank": 1, ... },
--       ...
--     ],
--     "Mid-Range": [...],
--     ...
--   }
-- }
-- ============================================================================

CREATE OR REPLACE FUNCTION get_all_team_defense_shot_zones(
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
        'zones', (
            SELECT json_object_agg(zone, teams)
            FROM (
                SELECT 
                    sz.zone,
                    json_agg(
                        json_build_object(
                            'team_id', sz.team_id,
                            'team_abbr', t.abbreviation,
                            'team_name', t.name,
                            'opp_fgm', sz.opp_fgm,
                            'opp_fga', sz.opp_fga,
                            'opp_fg_pct', sz.opp_fg_pct,
                            'rank', sz.rank,
                            -- Matchup labels for filtering
                            'matchup_label', CASE 
                                WHEN sz.rank <= 10 THEN 'tough'
                                WHEN sz.rank >= 21 THEN 'favorable'
                                ELSE 'neutral'
                            END
                        )
                        ORDER BY sz.rank ASC
                    ) as teams
                FROM nba_team_defense_shot_zones sz
                JOIN nba_teams t ON t.team_id = sz.team_id
                WHERE sz.season = p_season
                GROUP BY sz.zone
            ) by_zone
        ),
        -- Summary stats
        'summary', json_build_object(
            'total_teams', (
                SELECT COUNT(DISTINCT team_id) 
                FROM nba_team_defense_shot_zones 
                WHERE season = p_season
            ),
            'total_zones', (
                SELECT COUNT(DISTINCT zone) 
                FROM nba_team_defense_shot_zones 
                WHERE season = p_season
            ),
            'zone_list', (
                SELECT json_agg(DISTINCT zone ORDER BY zone)
                FROM nba_team_defense_shot_zones
                WHERE season = p_season
            )
        )
    ) INTO v_result;
    
    RETURN v_result;
END;
$$;

-- Grant permissions
GRANT EXECUTE ON FUNCTION get_all_team_defense_shot_zones(VARCHAR) TO anon, authenticated, service_role;

COMMENT ON FUNCTION get_all_team_defense_shot_zones IS 
'Returns all teams shot zone defense stats organized by zone.
Rank 1 = best defense (lowest opponent FG% allowed).
Use for filtering: tough (1-10), neutral (11-20), favorable (21-30).';
