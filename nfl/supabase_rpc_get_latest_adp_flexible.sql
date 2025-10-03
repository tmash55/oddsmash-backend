-- Alternative RPC Function: More flexible version that includes players without consensus
-- This version shows all players with ADP data, even if consensus hasn't been calculated yet
-- Also includes support for historical data retrieval

CREATE OR REPLACE FUNCTION get_latest_adp_data_flexible(
    limit_count integer DEFAULT NULL,
    position_filter text DEFAULT NULL,
    team_filter text DEFAULT NULL,
    include_inactive boolean DEFAULT false
)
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
    timestamp timestamptz,
    has_consensus boolean,
    platform_count integer,
    last_updated timestamptz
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
            COUNT(DISTINCT platform_id) as platform_count,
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
        COALESCE(lc.consensus_timestamp, ppd.latest_platform_timestamp) as timestamp,
        (lc.player_id IS NOT NULL) as has_consensus,
        COALESCE(ppd.platform_count, 0) as platform_count,
        GREATEST(
            COALESCE(lc.consensus_timestamp, '1970-01-01'::timestamptz),
            COALESCE(ppd.latest_platform_timestamp, '1970-01-01'::timestamptz)
        ) as last_updated
    FROM nfl_players p
    LEFT JOIN latest_consensus lc ON p.player_id = lc.player_id
    LEFT JOIN pivoted_platform_data ppd ON p.player_id = ppd.player_id
    WHERE (lc.player_id IS NOT NULL OR ppd.player_id IS NOT NULL)
      AND p.position_abbreviation IN ('QB', 'RB', 'WR', 'TE', 'K', 'DEF')
      AND (position_filter IS NULL OR p.position_abbreviation = position_filter)
      AND (team_filter IS NULL OR p.team_abbreviation = team_filter)
      AND (include_inactive = true OR p.status = 'ACT')
    ORDER BY 
        CASE 
            WHEN lc.consensus_rank > 0 THEN lc.consensus_rank 
            ELSE 9999 
        END,
        p.full_name
    LIMIT limit_count;
END;
$$;

-- Future-ready function for historical ADP trends
CREATE OR REPLACE FUNCTION get_adp_historical_trends(
    target_player_id text,
    days_back integer DEFAULT 30,
    platforms integer[] DEFAULT ARRAY[1,2,3,6,7,8]
)
RETURNS TABLE (
    player_id text,
    platform_id integer,
    platform_name text,
    overall_rank decimal,
    position_rank decimal,
    date_recorded date,
    rank_change_daily integer,
    rank_change_weekly integer
)
LANGUAGE plpgsql
AS $$
BEGIN
    RETURN QUERY
    WITH daily_ranks AS (
        SELECT 
            adp.player_id,
            adp.platform_id,
            fp.name as platform_name,
            adp.overall_rank::decimal,
            adp.position_rank::decimal,
            adp.created_at::date as date_recorded,
            ROW_NUMBER() OVER (
                PARTITION BY adp.player_id, adp.platform_id, adp.created_at::date 
                ORDER BY adp.created_at DESC
            ) as daily_rank
        FROM adp_values adp
        JOIN fantasy_platforms fp ON adp.platform_id = fp.id
        WHERE adp.player_id = target_player_id
          AND adp.platform_id = ANY(platforms)
          AND adp.created_at >= CURRENT_DATE - INTERVAL '1 day' * days_back
    ),
    ranked_daily AS (
        SELECT 
            dr.*,
            LAG(dr.overall_rank, 1) OVER (
                PARTITION BY dr.player_id, dr.platform_id 
                ORDER BY dr.date_recorded
            ) as prev_day_rank,
            LAG(dr.overall_rank, 7) OVER (
                PARTITION BY dr.player_id, dr.platform_id 
                ORDER BY dr.date_recorded
            ) as prev_week_rank
        FROM daily_ranks dr
        WHERE dr.daily_rank = 1  -- Only latest record per day
    )
    SELECT 
        rd.player_id,
        rd.platform_id,
        rd.platform_name,
        rd.overall_rank,
        rd.position_rank,
        rd.date_recorded,
        CASE 
            WHEN rd.prev_day_rank IS NOT NULL 
            THEN (rd.prev_day_rank - rd.overall_rank)::integer
            ELSE NULL 
        END as rank_change_daily,
        CASE 
            WHEN rd.prev_week_rank IS NOT NULL 
            THEN (rd.prev_week_rank - rd.overall_rank)::integer
            ELSE NULL 
        END as rank_change_weekly
    FROM ranked_daily rd
    ORDER BY rd.platform_id, rd.date_recorded DESC;
END;
$$;

-- Grant permissions
GRANT EXECUTE ON FUNCTION get_latest_adp_data_flexible(integer, text, text, boolean) TO anon;
GRANT EXECUTE ON FUNCTION get_latest_adp_data_flexible(integer, text, text, boolean) TO authenticated;
GRANT EXECUTE ON FUNCTION get_adp_historical_trends(text, integer, integer[]) TO anon;
GRANT EXECUTE ON FUNCTION get_adp_historical_trends(text, integer, integer[]) TO authenticated;

-- Add helpful comments
COMMENT ON FUNCTION get_latest_adp_data_flexible(integer, text, text, boolean) IS 'Flexible ADP data retrieval with filtering options and additional metadata. Supports position/team filtering and inactive players.';
COMMENT ON FUNCTION get_adp_historical_trends(text, integer, integer[]) IS 'Returns historical ADP trends for a specific player across platforms with rank changes over time. Perfect for trend visualization.';