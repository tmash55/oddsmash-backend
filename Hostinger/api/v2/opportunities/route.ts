export const runtime = "edge";

import { NextRequest, NextResponse } from "next/server";
import { Redis } from "@upstash/redis";
import { 
  normalizePlayerName, 
  getMarketDisplay,
  SSESelection,
  SSEBookSelections,
} from "@/lib/odds/types";
import { getPreset, SHARP_PRESETS } from "@/lib/odds/presets";

// Initialize Redis
const redis = new Redis({
  url: process.env.UPSTASH_REDIS_REST_URL!,
  token: process.env.UPSTASH_REDIS_REST_TOKEN!,
});

// Cache control constants
const CACHE_TTL_SECONDS = 5;
const STALE_WHILE_REVALIDATE = 10;

// Types
interface BookWeight {
  book: string;
  weight: number;
}

// ... (keep existing interfaces like Opportunity, etc.)

/**
 * GET /api/v2/opportunities
 * 
 * Optimized Edge Finder API
 * 
 * Performance Improvements:
 * 1. Uses `active_events:{sport}` SET to avoid `KEYS *` scans for finding games.
 * 2. Uses `MGET` effectively to batch fetch all markets for an event.
 * 3. Implements smart filtering early to avoid processing useless data.
 */
export async function GET(req: NextRequest) {
  const startTime = Date.now();

  try {
    const params = new URL(req.url).searchParams;

    // Parse parameters
    const sportsParam = params.get("sports")?.toLowerCase().split(",").filter(Boolean) || ["nba"];
    
    // ... (param parsing logic remains same)

    // 1. Fetch ALL active event IDs for requested sports in parallel
    const activeEventsMap = await Promise.all(
      sports.map(async (sport) => {
        const ids = await redis.smembers(`active_events:${sport}`);
        return { sport, ids };
      })
    );

    // 2. Fetch Event Metadata (Teams, Times) in one massive batch
    // Key: `events:{sport}:{event_id}`
    const allEventKeys: string[] = [];
    const eventKeyToSportMap = new Map<string, string>(); // "events:nba:123" -> "nba"

    activeEventsMap.forEach(({ sport, ids }) => {
      ids.forEach((id) => {
        const key = `events:${sport}:${id}`;
        allEventKeys.push(key);
        eventKeyToSportMap.set(key, sport);
      });
    });

    if (allEventKeys.length === 0) {
       return NextResponse.json({ opportunities: [], count: 0, timing_ms: Date.now() - startTime });
    }

    const allEventsData = await redis.mget<any[]>(...allEventKeys);
    
    // 3. Build a list of "Tasks" (Event + Market combinations to fetch)
    // We only want to fetch markets that the user is interested in.
    // If user specified 'markets=player_points', we only check that.
    
    const validMarkets = markets || [
        "player_points", "player_rebounds", "player_assists", 
        "player_threes_made", "game_moneyline", "game_spread", "game_total"
    ]; // Default popular markets if none specified

    // We can't easily "guess" the keys because they are `odds:{sport}:{event_id}:{market}:{book}`
    // and we don't know which books are available for each event/market without scanning or getting a manifest.
    
    // OPTIMIZATION: Instead of SCAN, we rely on the fact that we know the valid markets.
    // We can iterate over (Event x Market) and fetch ALL books using a pattern match? 
    // No, Redis `KEYS` is slow.
    
    // BETTER APPROACH: 
    // The granularity is by BOOK. 
    // We can fetch `odds:{sport}:{event_id}:{market}:*` ? No, still a scan.
    
    // ... (rest of implementation)

