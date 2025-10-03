-- Supabase RPC Function: Get Latest ADP Data for Frontend
-- This function returns the latest ADP data for all players with consensus rankings
-- and individual platform rankings in a frontend-friendly format

CREATE OR REPLACE FUNCTION get_latest_adp_data()
RETURNS TABLE (
    player_id text,
    name text,
    position text,
    team text,
    consensus_rank decimal,
    consensus_position_rank decimal,
    sleeper_rank integer,
    sleeper_position_rank integer,
    espn_rank integer,
    espn_position_rank integer,
    yahoo_rank integer,
    yahoo_position_rank integer,
    cbs_rank integer,
    cbs_position_rank integer,
    nfc_rank integer,
    nfc_position_rank integer,
    timestamp timestamptz
)
LANGUAGE plpgsql
AS $$
BEGIN
    RETURN QUERY
    WITH latest_consensus AS (
        -- Get the most recent consensus data (platform_id = 8)
        SELECT DISTINCT ON (adp.player_id)
            adp.player_id,
            adp.overall_rank::decimal as consensus_rank,
            adp.position_rank::decimal as consensus_position_rank,
            adp.created_at as consensus_timestamp
        FROM adp_values adp
        WHERE adp.platform_id = 8
        ORDER BY adp.player_id, adp.created_at DESC
    ),
    latest_platform_data AS (
        -- Get the most recent data for each player from each platform
        SELECT DISTINCT ON (adp.player_id, adp.platform_id)
            adp.player_id,
            adp.platform_id,
            adp.overall_rank::integer as overall_rank,
            adp.position_rank::integer as position_rank,
            adp.created_at
        FROM adp_values adp
        WHERE adp.platform_id IN (1, 2, 3, 6, 7) -- ESPN, Yahoo, Sleeper, CBS, NFC
        ORDER BY adp.player_id, adp.platform_id, adp.created_at DESC
    ),
    pivoted_platform_data AS (
        -- Pivot the platform data into separate columns
        SELECT 
            player_id,
            MAX(CASE WHEN platform_id = 3 THEN overall_rank END) as sleeper_rank,
            MAX(CASE WHEN platform_id = 3 THEN position_rank END) as sleeper_position_rank,
            MAX(CASE WHEN platform_id = 1 THEN overall_rank END) as espn_rank,
            MAX(CASE WHEN platform_id = 1 THEN position_rank END) as espn_position_rank,
            MAX(CASE WHEN platform_id = 2 THEN overall_rank END) as yahoo_rank,
            MAX(CASE WHEN platform_id = 2 THEN position_rank END) as yahoo_position_rank,
            MAX(CASE WHEN platform_id = 6 THEN overall_rank END) as cbs_rank,
            MAX(CASE WHEN platform_id = 6 THEN position_rank END) as cbs_position_rank,
            MAX(CASE WHEN platform_id = 7 THEN overall_rank END) as nfc_rank,
            MAX(CASE WHEN platform_id = 7 THEN position_rank END) as nfc_position_rank,
            MAX(created_at) as latest_platform_timestamp
        FROM latest_platform_data
        GROUP BY player_id
    )
    SELECT 
        p.player_id,
        p.full_name as name,
        p.position_abbreviation as position,
        p.team_abbreviation as team,
        COALESCE(lc.consensus_rank, 0::decimal) as consensus_rank,
        COALESCE(lc.consensus_position_rank, 0::decimal) as consensus_position_rank,
        ppd.sleeper_rank,
        ppd.sleeper_position_rank,
        ppd.espn_rank,
        ppd.espn_position_rank,
        ppd.yahoo_rank,
        ppd.yahoo_position_rank,
        ppd.cbs_rank,
        ppd.cbs_position_rank,
        ppd.nfc_rank,
        ppd.nfc_position_rank,
        COALESCE(lc.consensus_timestamp, ppd.latest_platform_timestamp) as timestamp
    FROM nfl_players p
    LEFT JOIN latest_consensus lc ON p.player_id = lc.player_id
    LEFT JOIN pivoted_platform_data ppd ON p.player_id = ppd.player_id
    WHERE (lc.player_id IS NOT NULL OR ppd.player_id IS NOT NULL)
      AND p.position_abbreviation IN ('QB', 'RB', 'WR', 'TE', 'K', 'DEF')
    ORDER BY 
        CASE 
            WHEN lc.consensus_rank > 0 THEN lc.consensus_rank 
            ELSE 9999 
        END,
        p.full_name;
END;
$$;

-- Grant permissions
GRANT EXECUTE ON FUNCTION get_latest_adp_data() TO anon;
GRANT EXECUTE ON FUNCTION get_latest_adp_data() TO authenticated;

-- Add helpful comment
COMMENT ON FUNCTION get_latest_adp_data() IS 'Returns latest ADP data for all players with consensus and individual platform rankings. Optimized for frontend consumption.';