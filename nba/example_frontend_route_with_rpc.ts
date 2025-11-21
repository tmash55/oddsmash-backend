// Example: Updated frontend route using RPC function
// This is much simpler and handles large datasets better

"use server";

import { NextResponse } from "next/server";
import { z } from "zod";
import { createServerSupabaseClient } from "@/lib/supabase-server";
import type { MatchupRank } from "@/lib/hit-rates-schema";

const QuerySchema = z.object({
  date: z
    .string()
    .optional()
    .refine(
      (value) => !value || /^\d{4}-\d{2}-\d{2}$/.test(value),
      "date must be YYYY-MM-DD"
    ),
  market: z.string().optional(),
  minHitRate: z.coerce.number().min(0).max(100).optional(),
  limit: z.coerce.number().min(1).max(15000).optional(),
  offset: z.coerce.number().min(0).optional(),
  search: z.string().optional(),
  includePreview: z.enum(["true", "false"]).optional(),
});

const DEFAULT_LIMIT = 5000;

export async function GET(request: Request) {
  const url = new URL(request.url);
  const query = QuerySchema.safeParse({
    date: url.searchParams.get("date") ?? undefined,
    market: url.searchParams.get("market") ?? undefined,
    minHitRate: url.searchParams.get("minHitRate") ?? undefined,
    limit: url.searchParams.get("limit") ?? undefined,
    offset: url.searchParams.get("offset") ?? undefined,
    search: url.searchParams.get("search") ?? undefined,
    includePreview: url.searchParams.get("includePreview") ?? undefined,
  });

  if (!query.success) {
    return NextResponse.json(
      { error: "Invalid query params", details: query.error.flatten() },
      { status: 400 }
    );
  }

  const { date, market, minHitRate, limit, offset, search } = query.data;

  const supabase = createServerSupabaseClient();

  // Use Eastern Time for dates
  const now = new Date();
  const etFormatter = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'America/New_York',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  });
  const todayET = etFormatter.format(now);
  
  const tomorrowDate = new Date(now);
  tomorrowDate.setDate(tomorrowDate.getDate() + 1);
  const tomorrowET = etFormatter.format(tomorrowDate);

  // Determine dates to fetch
  const targetDates = date ? [date] : [todayET, tomorrowET];

  // Single RPC call gets everything - no batching needed!
  const { data, error } = await supabase.rpc("get_hit_rate_profiles", {
    p_dates: targetDates,
    p_market: market || null,
    p_min_hit_rate: minHitRate || null,
    p_search: search || null,
    p_limit: limit ?? DEFAULT_LIMIT,
    p_offset: offset ?? 0,
  });

  if (error) {
    console.error("[Hit Rates API] RPC error:", error.message);
    return NextResponse.json(
      { error: "Failed to load hit rates", details: error.message },
      { status: 500 }
    );
  }

  if (!data || data.length === 0) {
    return NextResponse.json({
      data: [],
      count: 0,
      meta: {
        date: targetDates[0],
        availableDates: targetDates,
        market: market ?? null,
        minHitRate: minHitRate ?? null,
        limit: limit ?? DEFAULT_LIMIT,
        offset: offset ?? 0,
      },
    });
  }

  // Total count is included in each row from the RPC
  const totalCount = data[0]?.total_profiles ?? data.length;

  // Get unique dates from the data
  const availableDates = [...new Set(data.map((d: any) => d.game_date))].sort();

  // Build arrays for matchup RPC (if you still want matchups separately)
  const playerIds = data.map((hr: any) => hr.player_id);
  const markets = data.map((hr: any) => hr.market);
  const opponentIds = data.map((hr: any) => hr.opponent_team_id);

  // Fetch matchup ranks
  const { data: matchups, error: matchupError } = await supabase.rpc(
    "get_matchup_ranks_batch",
    {
      p_player_ids: playerIds,
      p_markets: markets,
      p_opponent_team_ids: opponentIds,
    }
  );

  if (matchupError) {
    console.error("[Hit Rates API] Matchup RPC error:", matchupError.message);
  }

  // Create lookup map
  const matchupMap = new Map<string, MatchupRank>();
  if (matchups && Array.isArray(matchups)) {
    for (const m of matchups as MatchupRank[]) {
      matchupMap.set(`${m.player_id}-${m.market}`, m);
    }
  }

  // Transform data to match expected frontend format
  const enrichedData = data.map((hr: any) => ({
    ...hr,
    // Nest player data to match existing frontend expectations
    nba_players_hr: {
      nba_player_id: hr.player_id,
      name: hr.player_name,
      position: hr.player_full_position,
      depth_chart_pos: hr.player_depth_chart_pos,
      jersey_number: hr.player_jersey_number,
    },
    // Nest game data
    nba_games_hr: {
      game_date: hr.game_date,
      home_team_name: hr.home_team_name,
      away_team_name: hr.away_team_name,
      game_status: hr.game_status,
    },
    // Nest team colors
    nba_teams: {
      primary_color: hr.primary_color,
      secondary_color: hr.secondary_color,
      accent_color: hr.accent_color,
    },
    // Add matchup data
    matchup: matchupMap.get(`${hr.player_id}-${hr.market}`) ?? null,
  }));

  return NextResponse.json(
    {
      data: enrichedData,
      count: totalCount,
      meta: {
        date: targetDates[0],
        availableDates,
        market: market ?? null,
        minHitRate: minHitRate ?? null,
        limit: limit ?? DEFAULT_LIMIT,
        offset: offset ?? 0,
      },
    },
    {
      headers: {
        "Cache-Control": "no-store, no-cache, must-revalidate",
      },
    }
  );
}






