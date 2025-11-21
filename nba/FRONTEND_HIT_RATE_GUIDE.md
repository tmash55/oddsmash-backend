# NBA Hit Rate System - Frontend Integration Guide

## 📋 Table of Contents
1. [System Overview](#system-overview)
2. [Database Schema](#database-schema)
3. [Pre-Calculated Data](#pre-calculated-data)
4. [Querying Hit Rates](#querying-hit-rates)
5. [On-Demand Calculations](#on-demand-calculations)
6. [Caching Strategy](#caching-strategy)
7. [Frontend Workflows](#frontend-workflows)
8. [Data Relationships](#data-relationships)

---

## System Overview

The NBA Hit Rate system provides **player prop betting analytics** by comparing historical player performance against betting lines.

### Two-Tier Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                        TIER 1: Pre-Calculated                   │
│  • Runs hourly on VPS                                          │
│  • Uses PRIMARY betting lines from Redis                       │
│  • Stores in nba_hit_rate_profiles table                       │
│  • Use for: Main table view, sorting, filtering               │
└─────────────────────────────────────────────────────────────────┘
                                ↓
┌─────────────────────────────────────────────────────────────────┐
│                        TIER 2: On-Demand                        │
│  • Server-side API endpoint                                    │
│  • Calculates hit rates for ALTERNATE lines                    │
│  • Cached in Redis (1 hour TTL)                                │
│  • Use for: Custom line adjustments, drill-down views          │
└─────────────────────────────────────────────────────────────────┘
```

### What is a "Hit Rate"?

**Definition:** The percentage of time a player's actual performance exceeded the betting line (Over bet would win).

**Example:**
- Line: LeBron James Points Over 25.5
- Last 10 games: 28, 31, 24, 27, 30, 22, 26, 29, 25, 27
- Games Over 25.5: 7 out of 10
- **Hit Rate: 70%**

---

## Database Schema

### Table: `nba_hit_rate_profiles`

```sql
CREATE TABLE nba_hit_rate_profiles (
    id                     uuid PRIMARY KEY,
    
    -- Player / Market Context
    player_id              integer REFERENCES nba_players_hr(nba_player_id),
    team_id                integer REFERENCES nba_teams(team_id),
    market                 text,              -- e.g., 'player_points'
    line                   numeric,           -- betting line (e.g., 25.5)
    
    -- Upcoming Game Context
    opponent_team_id       integer REFERENCES nba_teams(team_id),
    game_id                text REFERENCES nba_games_hr(game_id),
    game_date              date,
    home_away              text,              -- 'H' or 'A'
    national_broadcast     text,              -- 'ESPN', 'TNT', 'ABC', etc.
    is_primetime           boolean,           -- True for national broadcasts
    
    -- Odds Quality Metrics (to filter out trap lines)
    event_id               text,              -- OddsBlaze event ID (for fetching game totals/spreads)
    odds_selection_id      text,              -- Redis SID for fetching alternate lines
    over_price             text,              -- e.g., "-150", "+120"
    under_price            text,              -- e.g., "+130", "-140"
    over_price_decimal     numeric,           -- Over price in decimal (1.67, 2.20, etc.)
    under_price_decimal    numeric,           -- Under price in decimal (higher = better odds)
    book_count             integer,           -- Number of books offering this line
    line_quality           text,              -- 'sharp', 'soft', 'trap'
    is_back_to_back        boolean,           -- True if player played yesterday
    
    -- Hit Rate Metrics (CORE DATA)
    last_5_pct             numeric,           -- Hit rate last 5 games
    last_10_pct            numeric,           -- Hit rate last 10 games
    last_20_pct            numeric,           -- Hit rate last 20 games
    season_pct             numeric,           -- Season-long hit rate
    hit_streak             integer,           -- Consecutive hits
    
    -- Statistical Averages
    last_5_avg             numeric,
    last_10_avg            numeric,
    last_20_avg            numeric,
    season_avg             numeric,
    
    -- Game Context
    spread                 numeric,           -- Point spread for upcoming game
    total                  numeric,           -- Over/Under total
    
    -- Player Info (denormalized for fast queries)
    injury_status          text,
    injury_notes           text,
    team_name              text,
    team_abbr              text,
    opponent_team_name     text,
    opponent_team_abbr     text,
    position               text,
    jersey_number          integer,
    
    -- Game Logs (last 20 games)
    game_logs              jsonb,
    
    -- Timestamps
    created_at             timestamptz DEFAULT now(),
    updated_at             timestamptz DEFAULT now()
);

-- Indexes for fast queries
CREATE INDEX idx_hit_rate_player_market ON nba_hit_rate_profiles (player_id, market);
CREATE INDEX idx_hit_rate_game ON nba_hit_rate_profiles (game_id);
CREATE INDEX idx_hit_rate_market ON nba_hit_rate_profiles (market);
CREATE INDEX idx_hit_rate_game_date ON nba_hit_rate_profiles (game_date);
CREATE UNIQUE INDEX uniq_player_market_game ON nba_hit_rate_profiles (player_id, market, game_id);
```

---

## Pre-Calculated Data

### What's Included

✅ **Markets Supported:**
- `player_points`
- `player_rebounds`
- `player_assists`
- `player_threes_made`
- `player_blocks`
- `player_steals`
- `player_points_rebounds_assists` (PRA combo)
- `player_points_rebounds` (PR combo)
- `player_points_assists` (PA combo)
- `player_rebounds_assists` (RA combo)
- `player_blocks_steals` (BS combo)

✅ **Data Freshness:**
- Updates **every hour** (runs on VPS cron/systemd)
- Uses **most recent box scores** (updated daily at 10 AM)
- Uses **current betting lines** from Redis

✅ **Hit Rate Windows:**
- `last_5_pct` - Last 5 games
- `last_10_pct` - Last 10 games
- `last_20_pct` - Last 20 games
- `season_pct` - All games this season

⚠️ **Exclusions:**
- Preseason games are **NOT** included in calculations
- Only includes players with **active odds** in Redis
- Only includes players with **at least 1 game** this season

### Game Logs Structure

The `game_logs` field contains a JSON array of the last 20 games.

**All markets now include:**
- ✅ Market stat value
- ✅ Minutes played
- ✅ Market-specific supporting stats
- ✅ Teammates out with **market-specific averages**
- ✅ Win/loss and margin

#### player_points

```json
[
  {
    "game_id": "0022500123",
    "date": "2024-11-20",
    "opponent_team_id": 1610612744,
    "home_away": "H",
    "market_stat": 32,
    "supporting_stats": {
      "minutes": "35:24",
      "fgm": 12,
      "fga": 22,
      "fg3m": 4,
      "fg3a": 10,
      "ftm": 4,
      "fta": 5,
      "usage": 31.2
    },
    "teammates_out": [
      { "player_id": 203110, "name": "Draymond Green", "avg": 8.5 }
    ],
    "win_loss": "W",
    "margin": "+12"
  }
]
```

#### Simple Format (all other markets)

```json
[
  {
    "game_id": "0022500123",
    "date": "2024-11-20",
    "opponent_team_id": 1610612744,
    "home_away": "A",
    "market_stat": 9,
    "min": "35:24"
  }
]
```

**Why the difference?**
- Points is the most popular market
- Shooting efficiency matters for points but not rebounds
- Teammates out affects usage/shot volume
- Keeps storage lean for less critical markets

---

## Querying Hit Rates

### Basic Queries

#### 1. Get All Props for a Specific Market

```typescript
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('market', 'player_points')
  .order('last_10_pct', { ascending: false });

// Returns all player_points props, sorted by L10 hit rate (highest first)
```

#### 2. Get All Props for Today's Games

```typescript
const today = new Date().toISOString().split('T')[0];

const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('game_date', today)
  .order('last_10_pct', { ascending: false });

// Returns all props for today, sorted by hit rate
```

#### 3. Get Hot Props (>70% Hit Rate) - Sharp Lines Only

```typescript
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('market', 'player_points')
  .gte('last_10_pct', 70)
  .eq('line_quality', 'sharp')  // Only competitive odds
  .order('last_10_pct', { ascending: false })
  .limit(20);

// Returns top 20 "hot" props with 70%+ hit rate AND sharp lines
// Filters out -1100 trap lines!
```

#### 3b. Get Hot Props with Multiple Books (Market Consensus)

```typescript
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('market', 'player_points')
  .gte('last_10_pct', 70)
  .gte('book_count', 3)  // At least 3 books offering this line
  .order('last_10_pct', { ascending: false })
  .limit(20);

// Returns props with 70%+ hit rate AND offered by 3+ books
// Multiple books = market consensus = more reliable line
```

#### 4. Get Specific Player's Props for Upcoming Game

```typescript
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('player_id', 201939)  // Stephen Curry
  .not('game_id', 'is', null)  // Only props with upcoming games
  .order('market');

// Returns all available markets for this player's next game
```

#### 5. Get Props by Team

```typescript
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('team_id', 1610612744)  // Golden State Warriors
  .order('last_10_pct', { ascending: false });

// Returns all props for GSW players
```

#### 6. Get Prime Time Games Only

```typescript
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('is_primetime', true)
  .order('last_10_pct', { ascending: false });

// Returns props for games with national broadcast (ESPN, TNT, ABC, etc.)
```

#### 7. Get Home vs Away Performance

```typescript
// Filter by home games only
const { data: homeGames, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('player_id', 201939)  // Stephen Curry
  .eq('home_away', 'H')
  .order('last_10_pct', { ascending: false });

// Compare home vs away for a player
const { data: awayGames } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('player_id', 201939)
  .eq('home_away', 'A')
  .order('last_10_pct', { ascending: false });

// Returns all home or away props for a specific player
```

#### 8. Get Props by Broadcast Network

```typescript
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('national_broadcast', 'ESPN')
  .gte('last_10_pct', 65)
  .order('last_10_pct', { ascending: false });

// Returns props for ESPN games with 65%+ hit rate
```

#### 9. Get Back-to-Back Games (Fatigue Factor)

```typescript
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('is_back_to_back', true)
  .eq('market', 'player_points')
  .order('last_10_pct', { ascending: false });

// Returns props where player played yesterday (fatigue analysis)
```

#### 10. Get Best Value Overs (Sort by Over Odds)

```typescript
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('line_quality', 'sharp')
  .gte('last_10_pct', 70)                          // High hit rate on overs
  .order('over_price_decimal', { ascending: false })  // Best over odds first
  .limit(25);

// Returns top 25 sharp props with 70%+ hit rate, sorted by best OVER odds
// Higher decimal = better odds (e.g., 2.20 is better than 1.90)
```

#### 11. Get Best Value Unders (Sort by Under Odds)

```typescript
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('line_quality', 'sharp')
  .lte('last_10_pct', 35)                           // Low over hit rate = good under
  .order('under_price_decimal', { ascending: false })  // Best under odds first
  .limit(25);

// Returns top 25 sharp props with <35% over hit rate (good unders), sorted by best UNDER odds
```

#### 12. Filter by Plus Money Only (Either Side)

```typescript
// Find props where EITHER over OR under is plus money
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .or('over_price_decimal.gte.2.0,under_price_decimal.gte.2.0')  // At least one side is +100 or better
  .gte('last_10_pct', 65)
  .order('last_10_pct', { ascending: false });

// Returns props where at least one side has plus money odds
```

### Advanced Filtering

#### Multi-Criteria Filter (Sharp Lines Only)

```typescript
const { data, error} = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('market', 'player_points')
  .gte('last_10_pct', 65)            // At least 65% hit rate
  .lte('line', 30)                    // Line under 30 points
  .is('injury_status', null)          // Not injured
  .eq('line_quality', 'sharp')        // ⭐ Sharp lines only (no -1100 trap lines)
  .gte('book_count', 2)               // ⭐ At least 2 books (market consensus)
  .order('last_10_pct', { ascending: false });

// Returns healthy players with good hit rates on sharp, reliable lines
// Filters out trap lines with extreme juice
```

#### Filter Out Trap Lines

```typescript
// Exclude trap lines entirely
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('market', 'player_points')
  .neq('line_quality', 'trap')       // Exclude trap lines
  .gte('last_10_pct', 60)
  .order('last_10_pct', { ascending: false });

// Or only show sharp + soft (exclude trap)
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .in('line_quality', ['sharp', 'soft'])
  .gte('last_10_pct', 60)
  .order('last_10_pct', { ascending: false });
```

#### Game Context Filters

```typescript
// Prime time + home games with high hit rates
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('is_primetime', true)          // National TV games only
  .eq('home_away', 'H')              // Home games only
  .gte('last_10_pct', 70)            // 70%+ hit rate
  .order('last_10_pct', { ascending: false });

// Returns props that historically perform well in prime time home games
```

```typescript
// Back-to-back away games (fatigue + travel)
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('is_back_to_back', true)       // Played yesterday
  .eq('home_away', 'A')              // Away game
  .eq('line_quality', 'sharp')       // Sharp lines only
  .order('last_10_pct', { ascending: true })  // Lowest hit rates (bet under?)
  .limit(25);

// Returns fatigued players on road back-to-backs (potential unders)
```

```typescript
// Best value sharp OVERS (high hit rate + good over odds)
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('line_quality', 'sharp')
  .gte('last_10_pct', 70)                // High over hit rate
  .gte('over_price_decimal', 1.95)       // Decent over odds
  .order('over_price_decimal', { ascending: false });

// Returns sharp overs with high hit rates AND good odds value
```

```typescript
// Best value sharp UNDERS (low hit rate + good under odds)
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('line_quality', 'sharp')
  .lte('last_10_pct', 35)                 // Low over hit rate (good for unders)
  .gte('under_price_decimal', 1.95)       // Decent under odds
  .order('under_price_decimal', { ascending: false });

// Returns sharp unders with low over hit rates AND good odds value
```

```typescript
// ESPN games with specific market
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('national_broadcast', 'ESPN')
  .eq('market', 'player_points')
  .gte('season_pct', 60)
  .order('season_pct', { ascending: false });

// Returns top point props for ESPN games
```

```typescript
// Away games with high hit rates (road warriors)
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('home_away', 'A')
  .gte('last_10_pct', 65)
  .order('last_10_pct', { ascending: false })
  .limit(25);

// Returns top 25 props for away games
```

#### Sample Size Warning

```typescript
const { data, error } = await supabase
  .from('nba_hit_rate_profiles')
  .select(`
    *,
    nba_player_box_scores!inner(count)
  `)
  .eq('player_id', playerId)
  .eq('season', '2025-26');

// Check total_games from hit rate calculation to show confidence
// Frontend can display warning if total_games < 10
```

---

## On-Demand Calculations

### When to Use On-Demand

Use on-demand calculations when:
1. ✅ User **adjusts line** from primary to alternate (e.g., 25.5 → 27.5)
2. ✅ User wants to explore **custom scenarios** (e.g., "What if line was 30?")
3. ✅ User is on **player drill-down** page with alternate lines displayed
4. ❌ **NOT for table views** (too slow, use pre-calculated)

### API Endpoint Design

Create a Next.js API route or separate backend endpoint:

**File:** `/api/nba/calculate-hit-rate.ts`

```typescript
import { NextRequest, NextResponse } from 'next/server';
import { createClient } from '@supabase/supabase-js';
import Redis from 'ioredis';

// Initialize Redis for caching
const redis = new Redis(process.env.UPSTASH_REDIS_REST_URL);

interface HitRateRequest {
  player_id: number;
  market: string;
  line: number;
  windows?: number[];  // Default [5, 10, 20]
}

interface HitRateResponse {
  player_id: number;
  player_name: string;
  market: string;
  line: number;
  last_5_pct: number | null;
  last_10_pct: number | null;
  last_20_pct: number | null;
  season_pct: number | null;
  last_5_avg: number | null;
  last_10_avg: number | null;
  last_20_avg: number | null;
  season_avg: number | null;
  hit_streak: number;
  total_games: number;
  cached: boolean;
}

const MARKET_TO_COLUMN: Record<string, string> = {
  'player_points': 'pts',
  'player_rebounds': 'reb',
  'player_assists': 'ast',
  'player_threes_made': 'fg3m',
  'player_blocks': 'blk',
  'player_steals': 'stl',
  'player_turnovers': 'tov',
};

function calculateHitRates(
  boxScores: any[],
  statColumn: string,
  line: number,
  windows: number[] = [5, 10, 20]
): Partial<HitRateResponse> {
  if (boxScores.length === 0) {
    return {
      last_5_pct: null,
      last_10_pct: null,
      last_20_pct: null,
      season_pct: null,
      last_5_avg: null,
      last_10_avg: null,
      last_20_avg: null,
      season_avg: null,
      hit_streak: 0,
      total_games: 0,
    };
  }

  // Filter out null values
  const validScores = boxScores
    .map(game => game[statColumn])
    .filter(val => val !== null && val !== undefined);

  if (validScores.length === 0) {
    return { /* all null */ };
  }

  const hits = validScores.map(score => score > line ? 1 : 0);
  const results: any = {};

  // Calculate for each window
  windows.forEach(window => {
    const windowScores = validScores.slice(0, window);
    const windowHits = hits.slice(0, window);

    if (windowScores.length > 0) {
      results[`last_${window}_pct`] = Math.round(
        (windowHits.reduce((a, b) => a + b, 0) / windowHits.length) * 100 * 10
      ) / 10;
      results[`last_${window}_avg`] = Math.round(
        (windowScores.reduce((a, b) => a + b, 0) / windowScores.length) * 100
      ) / 100;
    } else {
      results[`last_${window}_pct`] = null;
      results[`last_${window}_avg`] = null;
    }
  });

  // Season totals
  results.season_pct = Math.round(
    (hits.reduce((a, b) => a + b, 0) / hits.length) * 100 * 10
  ) / 10;
  results.season_avg = Math.round(
    (validScores.reduce((a, b) => a + b, 0) / validScores.length) * 100
  ) / 100;
  results.total_games = validScores.length;

  // Hit streak
  let streak = 0;
  for (const hit of hits) {
    if (hit === 1) streak++;
    else break;
  }
  results.hit_streak = streak;

  return results;
}

export async function POST(req: NextRequest) {
  const body: HitRateRequest = await req.json();
  const { player_id, market, line, windows = [5, 10, 20] } = body;

  // Validate inputs
  if (!player_id || !market || line === undefined) {
    return NextResponse.json(
      { error: 'player_id, market, and line are required' },
      { status: 400 }
    );
  }

  const statColumn = MARKET_TO_COLUMN[market];
  if (!statColumn) {
    return NextResponse.json(
      { error: `Unsupported market: ${market}` },
      { status: 400 }
    );
  }

  // Check cache first
  const cacheKey = `hit_rate_calc:${player_id}:${market}:${line}`;
  const cached = await redis.get(cacheKey);
  
  if (cached) {
    const data = JSON.parse(cached);
    return NextResponse.json({ ...data, cached: true });
  }

  // Fetch box scores from Supabase
  const supabase = createClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.SUPABASE_SERVICE_ROLE_KEY!
  );

  const { data: boxScores, error } = await supabase
    .from('nba_player_box_scores')
    .select('*')
    .eq('player_id', player_id)
    .eq('season', '2025-26')
    .neq('season_type', 'Preseason')
    .order('game_date', { ascending: false })
    .limit(100);

  if (error || !boxScores) {
    return NextResponse.json(
      { error: 'Failed to fetch box scores' },
      { status: 500 }
    );
  }

  // Get player name
  const { data: player } = await supabase
    .from('nba_players_hr')
    .select('name')
    .eq('nba_player_id', player_id)
    .single();

  // Calculate hit rates
  const hitRates = calculateHitRates(boxScores, statColumn, line, windows);

  const response: HitRateResponse = {
    player_id,
    player_name: player?.name || 'Unknown',
    market,
    line,
    ...hitRates,
    cached: false,
  };

  // Cache for 1 hour
  await redis.setex(cacheKey, 3600, JSON.stringify(response));

  return NextResponse.json(response);
}
```

---

## Querying Hit Rates

### Main Table View

**Use Case:** Display sortable/filterable table of all props with hit rates

```typescript
interface HitRateTableRow {
  player_name: string;
  team_abbr: string;
  market: string;
  line: number;
  last_10_pct: number;
  season_pct: number;
  season_avg: number;
  opponent_team_abbr: string;
  game_date: string;
  injury_status: string | null;
}

async function fetchHitRateTable(
  market: string = 'player_points',
  minHitRate: number = 0,
  maxResults: number = 100
): Promise<HitRateTableRow[]> {
  const { data, error } = await supabase
    .from('nba_hit_rate_profiles')
    .select(`
      player_id,
      team_abbr,
      market,
      line,
      last_10_pct,
      season_pct,
      season_avg,
      opponent_team_abbr,
      game_date,
      injury_status,
      nba_players_hr!inner(name)
    `)
    .eq('market', market)
    .gte('last_10_pct', minHitRate)
    .order('last_10_pct', { ascending: false })
    .limit(maxResults);

  if (error) throw error;

  return data.map(row => ({
    player_name: row.nba_players_hr.name,
    team_abbr: row.team_abbr,
    market: row.market,
    line: row.line,
    last_10_pct: row.last_10_pct,
    season_pct: row.season_pct,
    season_avg: row.season_avg,
    opponent_team_abbr: row.opponent_team_abbr,
    game_date: row.game_date,
    injury_status: row.injury_status,
  }));
}
```

### Player Drill-Down View

**Use Case:** User clicks on a player to see detailed breakdown

```typescript
async function fetchPlayerHitRateProfile(
  playerId: number,
  gameId: string
): Promise<any> {
  const { data, error } = await supabase
    .from('nba_hit_rate_profiles')
    .select('*')
    .eq('player_id', playerId)
    .eq('game_id', gameId);

  if (error) throw error;

  // Parse game_logs JSON
  return data.map(profile => ({
    ...profile,
    game_logs: typeof profile.game_logs === 'string' 
      ? JSON.parse(profile.game_logs) 
      : profile.game_logs
  }));
}
```

### Today's Games

```typescript
async function fetchTodaysProps(): Promise<any[]> {
  const today = new Date().toISOString().split('T')[0];

  const { data, error } = await supabase
    .from('nba_hit_rate_profiles')
    .select('*')
    .eq('game_date', today)
    .order('last_10_pct', { ascending: false });

  return data || [];
}
```

### Filter by Team Matchup

```typescript
async function fetchPropsForMatchup(
  homeTeamId: number,
  awayTeamId: number
): Promise<any[]> {
  const { data, error } = await supabase
    .from('nba_hit_rate_profiles')
    .select('*')
    .or(`team_id.eq.${homeTeamId},team_id.eq.${awayTeamId}`)
    .order('last_10_pct', { ascending: false });

  return data || [];
}
```

---

## On-Demand Calculations

### When User Adjusts Line

**Scenario:** User is viewing "Stephen Curry Points" with primary line of 25.5, but wants to see hit rate for alternate line of 27.5.

```typescript
// Component example
function AlternateLineSelector({ 
  profile, 
  alternateLines 
}: { 
  profile: HitRateProfile;
  alternateLines: number[];
}) {
  const [selectedLine, setSelectedLine] = useState(profile.line);
  const [customHitRate, setCustomHitRate] = useState(null);
  const [loading, setLoading] = useState(false);

  async function handleLineChange(newLine: number) {
    setSelectedLine(newLine);
    
    // If it's the primary line, use pre-calculated data
    if (newLine === profile.line) {
      setCustomHitRate(null);
      return;
    }

    // Otherwise, calculate on-demand
    setLoading(true);
    try {
      const response = await fetch('/api/nba/calculate-hit-rate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          player_id: profile.player_id,
          market: profile.market,
          line: newLine,
        }),
      });

      const data = await response.json();
      setCustomHitRate(data);
    } catch (error) {
      console.error('Failed to calculate hit rate:', error);
    } finally {
      setLoading(false);
    }
  }

  const displayData = customHitRate || profile;

  return (
    <div>
      <LineSelector 
        lines={[profile.line, ...alternateLines]}
        selected={selectedLine}
        onChange={handleLineChange}
      />
      
      {loading ? (
        <Spinner />
      ) : (
        <HitRateDisplay 
          last5={displayData.last_5_pct}
          last10={displayData.last_10_pct}
          season={displayData.season_pct}
          cached={customHitRate?.cached}
        />
      )}
    </div>
  );
}
```

### Fetching Alternate Lines

You can get alternate lines from Redis (from the `props:nba:rows:alt:*` keys mentioned earlier):

```typescript
async function fetchAlternateLines(
  playerId: string,  // OddsBlaze player ID
  market: string,
  eventId: string
): Promise<number[]> {
  // This would be a separate API endpoint that queries Redis
  // for the alt lines key: props:nba:rows:alt:{primary_sid}
  
  const response = await fetch('/api/nba/alternate-lines', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ playerId, market, eventId }),
  });

  const data = await response.json();
  return data.lines; // e.g., [23.5, 24.5, 25.5, 26.5, 27.5]
}
```

---

## Caching Strategy

### Why Cache On-Demand Calculations?

**Without caching:**
- 100 users adjust line to 27.5 → 100 identical DB queries + calculations
- Each calculation takes 50-200ms
- Database gets hammered

**With caching:**
- 1st user: Calculates and caches
- Next 99 users: Instant response from cache
- Cache expires after 1 hour (when new games might be played)

### Redis Cache Implementation

**Cache Key Format:**
```
hit_rate_calc:{player_id}:{market}:{line}

Example:
hit_rate_calc:201939:player_points:27.5
```

**TTL:** 3600 seconds (1 hour)

**Why 1 hour?**
- Box scores update daily (10 AM)
- Hit rates don't change during the day
- Expires before next day's data arrives

### Cache Invalidation

**When to clear cache:**
1. ✅ After daily box score ingestion (10 AM daily)
2. ✅ Automatically via TTL (every hour)
3. ⚠️ **NOT needed** when odds change (hit rates based on history, not current odds)

**Manual invalidation:**
```typescript
// Clear all hit rate calculations for a player
await redis.del(`hit_rate_calc:${playerId}:*`);

// Or use a pattern delete
const keys = await redis.keys(`hit_rate_calc:${playerId}:*`);
if (keys.length > 0) {
  await redis.del(...keys);
}
```

---

## Frontend Workflows

### Workflow 1: Main Table View

```
User lands on page
    ↓
Query nba_hit_rate_profiles (pre-calculated)
    ↓
Display table with sorting/filtering
    ↓
User clicks "Show only >70% hit rate"
    ↓
Filter client-side OR re-query with .gte('last_10_pct', 70)
```

**Performance:** ⚡ **Instant** (indexed DB query, ~10-50ms)

### Workflow 2: Player Drill-Down

```
User clicks on "Stephen Curry - Points 25.5"
    ↓
Fetch profile from nba_hit_rate_profiles
    ↓
Parse game_logs JSON (last 20 games)
    ↓
Display:
  • Hit rates (L5, L10, L20, Season)
  • Game logs with shooting stats
  • Teammates out for each game
    ↓
Fetch alternate lines from Redis (via API)
    ↓
Display alternate line selector (23.5, 24.5, 25.5*, 26.5, 27.5)
    ↓
User clicks alternate line (27.5)
    ↓
Call /api/nba/calculate-hit-rate (on-demand)
    ↓
Display updated hit rates for 27.5 line
```

**Performance:** 
- Initial load: ⚡ **Instant** (pre-calculated)
- Alternate line: 🔄 **Fast** (cached) or ⏱️ **200ms** (first time)

### Workflow 3: Game-Specific View

```
User navigates to "Lakers vs Warriors - Nov 25"
    ↓
Fetch game_id from nba_games_hr
    ↓
Query nba_hit_rate_profiles WHERE game_id = {gameId}
    ↓
Display all props for both teams
    ↓
Group by market (Points, Rebounds, Assists, etc.)
    ↓
Sort by hit rate within each market
```

**Performance:** ⚡ **Instant** (indexed on game_id)

---

## Data Relationships

### Primary Tables

```
nba_players_hr (Player Master Data)
    ↓ player_id
nba_player_box_scores (Historical Performance)
    ↓ game_id
nba_games_hr (Game Schedule)
    ↓
nba_hit_rate_profiles (Pre-Calculated Hit Rates)
```

### Join Examples

#### Get Hit Rates with Full Player Info

```typescript
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select(`
    *,
    nba_players_hr!inner (
      name,
      position,
      jersey_number,
      height_feet,
      height_inches
    )
  `)
  .eq('market', 'player_points')
  .gte('last_10_pct', 70);
```

#### Get Hit Rates with Headshot URL

```typescript
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select(`
    *,
    nba_players_hr!inner (
      nba_player_id,
      name
    )
  `)
  .eq('market', 'player_points');

// Add headshot URL on frontend
const enriched = data.map(profile => ({
  ...profile,
  headshot_url: `https://cdn.nba.com/headshots/nba/latest/260x190/${profile.nba_players_hr.nba_player_id}.png`
}));
```

#### Get Hit Rates with Game Info

```typescript
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select(`
    *,
    nba_games_hr!inner (
      game_date,
      game_time,
      home_team_name,
      away_team_name,
      game_status
    )
  `)
  .eq('game_date', today);
```

---

## Important Notes

### Sample Size Warnings

**Always check `total_games`** before displaying hit rates:

```typescript
function HitRateDisplay({ profile }: { profile: HitRateProfile }) {
  const getConfidence = (games: number, window: number) => {
    if (games >= window) return 'high';
    if (games >= window * 0.5) return 'medium';
    return 'low';
  };

  return (
    <div>
      <div>
        L5: {profile.last_5_pct}%
        {profile.total_games < 5 && (
          <Badge variant="warning">
            Only {profile.total_games} games
          </Badge>
        )}
      </div>
      <div>
        L10: {profile.last_10_pct}%
        {profile.total_games < 10 && (
          <Badge variant="warning">
            Only {profile.total_games} games
          </Badge>
        )}
      </div>
      <div>
        L20: {profile.last_20_pct}%
        {profile.total_games < 20 && (
          <Badge variant="warning">
            Only {profile.total_games} games
          </Badge>
        )}
      </div>
    </div>
  );
}
```

### Null Values

Hit rate percentages can be `null` if:
- Player has 0 valid games for that stat
- Stat column doesn't exist in box scores
- Player hasn't played this season

**Handle gracefully:**
```typescript
const displayPct = profile.last_10_pct ?? '—';  // Show dash for null
```

### Game Logs Parsing

```typescript
// game_logs is already parsed by Supabase (jsonb column)
const gameLogs = profile.game_logs; // Array of objects

// If for some reason it's a string (shouldn't happen with jsonb)
const gameLogs = typeof profile.game_logs === 'string'
  ? JSON.parse(profile.game_logs)
  : profile.game_logs;

// Display game logs
gameLogs?.map(game => (
  <div key={game.game_id}>
    <span>{game.date} vs {game.opponent_team_id}</span>
    <span>Stat: {game.market_stat}</span>
    
    {/* Enhanced data for player_points */}
    {game.supporting_stats && (
      <div>
        <span>Shooting: {game.supporting_stats.fgm}/{game.supporting_stats.fga}</span>
        <span>3PT: {game.supporting_stats.fg3m}/{game.supporting_stats.fg3a}</span>
        <span>FT: {game.supporting_stats.ftm}/{game.supporting_stats.fta}</span>
      </div>
    )}
    
    {game.teammates_out?.length > 0 && (
      <div>
        Teammates Out: {game.teammates_out.map(p => p.name).join(', ')}
      </div>
    )}
  </div>
))
```

---

## Performance Optimization

### Use Indexes

The table has these indexes - structure your queries to use them:

1. `(player_id, market)` - Use when filtering by specific player
2. `(game_id)` - Use when showing all props for a game
3. `(market)` - Use when filtering by market type
4. `(game_date)` - Use when filtering by date range

### Pagination

For large result sets:

```typescript
const PAGE_SIZE = 50;

const { data, count } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*', { count: 'exact' })
  .eq('market', 'player_points')
  .range(page * PAGE_SIZE, (page + 1) * PAGE_SIZE - 1)
  .order('last_10_pct', { ascending: false });
```

### Client-Side Filtering vs Server-Side

**Use client-side filtering when:**
- ✅ Data set is small (<100 rows)
- ✅ Multiple filters applied in quick succession
- ✅ User is typing in search box

**Use server-side filtering when:**
- ✅ Data set is large (>100 rows)
- ✅ Need to enforce row limits
- ✅ Sorting by complex calculations

---

## Example UI Components

### Hit Rate Badge

```typescript
function HitRateBadge({ pct, label }: { pct: number | null; label: string }) {
  if (pct === null) return <span>—</span>;
  
  const color = 
    pct >= 70 ? 'green' :
    pct >= 60 ? 'blue' :
    pct >= 50 ? 'yellow' :
    'red';
  
  return (
    <Badge color={color}>
      {label}: {pct}%
    </Badge>
  );
}

// Usage
<HitRateBadge pct={profile.last_10_pct} label="L10" />
```

### Streak Indicator

```typescript
function StreakIndicator({ streak }: { streak: number }) {
  if (streak === 0) return null;
  
  return (
    <div className="flex items-center gap-1">
      🔥 <span className="font-bold">{streak} game streak</span>
    </div>
  );
}
```

### Injury Status Badge

```typescript
function InjuryBadge({ status, notes }: { status: string | null; notes: string | null }) {
  if (!status || status === 'available') return null;
  
  const colors = {
    out: 'red',
    doubtful: 'orange',
    questionable: 'yellow',
    day_to_day: 'yellow',
  };
  
  return (
    <Badge color={colors[status] || 'gray'}>
      {status.toUpperCase()} {notes && `- ${notes}`}
    </Badge>
  );
}
```

### Prime Time Badge

```typescript
function PrimeTimeBadge({ 
  isPrimetime, 
  broadcast 
}: { 
  isPrimetime: boolean; 
  broadcast: string | null;
}) {
  if (!isPrimetime || !broadcast) return null;
  
  const networkColors = {
    'ESPN': 'red',
    'TNT': 'blue',
    'ABC': 'yellow',
    'NBA TV': 'purple',
  };
  
  return (
    <Badge color={networkColors[broadcast] || 'gray'}>
      📺 {broadcast}
    </Badge>
  );
}
```

### Home/Away Indicator

```typescript
function HomeAwayBadge({ homeAway }: { homeAway: string | null }) {
  if (!homeAway) return null;
  
  return (
    <Badge variant={homeAway === 'H' ? 'success' : 'info'}>
      {homeAway === 'H' ? '🏠 Home' : '✈️ Away'}
    </Badge>
  );
}

// Usage in a table row
<div className="flex gap-2">
  <HomeAwayBadge homeAway={profile.home_away} />
  <PrimeTimeBadge 
    isPrimetime={profile.is_primetime} 
    broadcast={profile.national_broadcast} 
  />
</div>
```

### Line Quality Badge

```typescript
function LineQualityBadge({ 
  quality, 
  bookCount,
  overPrice,
  underPrice
}: { 
  quality: string; 
  bookCount: number;
  overPrice: string | null;
  underPrice: string | null;
}) {
  const config = {
    sharp: { color: 'green', icon: '✓', label: 'Sharp Line' },
    soft: { color: 'yellow', icon: '⚠', label: 'Soft Line' },
    trap: { color: 'red', icon: '⚠', label: 'Trap Line' },
  };
  
  const { color, icon, label } = config[quality] || config.soft;
  
  return (
    <div className="flex items-center gap-2">
      <Badge color={color}>
        {icon} {label}
      </Badge>
      
      {/* Show book count */}
      <span className="text-sm text-gray-500">
        {bookCount} book{bookCount > 1 ? 's' : ''}
      </span>
      
      {/* Show odds for transparency */}
      {overPrice && underPrice && (
        <span className="text-xs text-gray-400">
          {overPrice}/{underPrice}
        </span>
      )}
    </div>
  );
}

// Usage
<LineQualityBadge 
  quality={profile.line_quality}
  bookCount={profile.book_count}
  overPrice={profile.over_price}
  underPrice={profile.under_price}
/>
```

### Back-to-Back Badge

```typescript
function BackToBackBadge({ isBackToBack }: { isBackToBack: boolean }) {
  if (!isBackToBack) return null;
  
  return (
    <Badge color="orange" size="sm">
      ⚠️ B2B
    </Badge>
  );
}

// With tooltip for more context
function BackToBackBadgeWithTooltip({ 
  isBackToBack, 
  playerName 
}: { 
  isBackToBack: boolean;
  playerName: string;
}) {
  if (!isBackToBack) return null;
  
  return (
    <Tooltip content={`${playerName} played yesterday. Fatigue risk.`}>
      <Badge color="orange" size="sm">
        ⚠️ B2B
      </Badge>
    </Tooltip>
  );
}
```

### Odds Display (Both Sides)

```typescript
function OddsDisplay({ 
  overPrice,
  underPrice,
  overPriceDecimal,
  underPriceDecimal,
  last10Pct
}: { 
  overPrice: string | null;
  underPrice: string | null;
  overPriceDecimal: number | null;
  underPriceDecimal: number | null;
  last10Pct: number;
}) {
  // Determine which side has better value
  const overValue = overPriceDecimal || 0;
  const underValue = underPriceDecimal || 0;
  const overIsBetter = overValue > underValue;
  
  // Plus money = decimal >= 2.0
  const overPlusMoney = overPriceDecimal && overPriceDecimal >= 2.0;
  const underPlusMoney = underPriceDecimal && underPriceDecimal >= 2.0;
  
  return (
    <div className="flex items-center gap-3">
      {/* Over Side */}
      <div className="flex items-center gap-1">
        <Badge color={last10Pct >= 65 ? 'green' : 'gray'} size="sm">
          O
        </Badge>
        <span className={`text-sm font-mono ${overPlusMoney ? 'text-green-600 font-bold' : 'text-gray-600'}`}>
          {overPrice || '—'}
        </span>
        {overIsBetter && overPriceDecimal && <span className="text-xs">✨</span>}
      </div>
      
      <span className="text-gray-300">/</span>
      
      {/* Under Side */}
      <div className="flex items-center gap-1">
        <Badge color={last10Pct <= 35 ? 'blue' : 'gray'} size="sm">
          U
        </Badge>
        <span className={`text-sm font-mono ${underPlusMoney ? 'text-green-600 font-bold' : 'text-gray-600'}`}>
          {underPrice || '—'}
        </span>
        {!overIsBetter && underPriceDecimal && <span className="text-xs">✨</span>}
      </div>
    </div>
  );
}

// Usage
<OddsDisplay 
  overPrice={profile.over_price}
  underPrice={profile.under_price}
  overPriceDecimal={profile.over_price_decimal}
  underPriceDecimal={profile.under_price_decimal}
  last10Pct={profile.last_10_pct}
/>
```

### Best Value Indicator

```typescript
function BestValueIndicator({ 
  overPriceDecimal,
  underPriceDecimal,
  last10Pct
}: { 
  overPriceDecimal: number | null;
  underPriceDecimal: number | null;
  last10Pct: number;
}) {
  // Calculate which side has better expected value
  const overValue = overPriceDecimal || 0;
  const underValue = underPriceDecimal || 0;
  
  // Simple EV approximation: (hit rate * decimal odds) - 1
  const overEV = last10Pct && overValue ? ((last10Pct / 100) * overValue) - 1 : null;
  const underEV = last10Pct && underValue ? (((100 - last10Pct) / 100) * underValue) - 1 : null;
  
  if (!overEV && !underEV) return null;
  
  const bestSide = (overEV || 0) > (underEV || 0) ? 'over' : 'under';
  const bestEV = Math.max(overEV || 0, underEV || 0);
  
  if (bestEV < 0) return null;  // Don't show negative EV
  
  return (
    <Tooltip content={`Expected Value: ${(bestEV * 100).toFixed(1)}%`}>
      <Badge color={bestEV > 0.1 ? 'green' : 'yellow'} size="sm">
        {bestSide === 'over' ? '↑' : '↓'} +{(bestEV * 100).toFixed(0)}%
      </Badge>
    </Tooltip>
  );
}
```

### Table Filtering UI (Enhanced)

```typescript
function HitRateTable() {
  const [lineQualityFilter, setLineQualityFilter] = useState<string[]>(['sharp']);
  const [minBookCount, setMinBookCount] = useState(2);
  const [includeBackToBack, setIncludeBackToBack] = useState(true);
  const [preferredSide, setPreferredSide] = useState<'overs' | 'unders' | 'both'>('both');
  const [sortBy, setSortBy] = useState<'hit_rate' | 'over_value' | 'under_value'>('hit_rate');
  
  const { data, loading } = useQuery(async () => {
    let query = supabase
      .from('nba_hit_rate_profiles')
      .select('*');
    
    // Apply line quality filter
    if (lineQualityFilter.length > 0) {
      query = query.in('line_quality', lineQualityFilter);
    }
    
    // Apply book count filter
    if (minBookCount > 1) {
      query = query.gte('book_count', minBookCount);
    }
    
    // Back-to-back filter
    if (!includeBackToBack) {
      query = query.eq('is_back_to_back', false);
    }
    
    // Preferred side filter
    if (preferredSide === 'overs') {
      query = query.gte('last_10_pct', 65);  // High over hit rate
    } else if (preferredSide === 'unders') {
      query = query.lte('last_10_pct', 35);  // Low over hit rate (good for unders)
    } else {
      // Both: include everything, sort will determine display
      query = query.gte('last_10_pct', 0);
    }
    
    // Sorting
    if (sortBy === 'over_value') {
      query = query.order('over_price_decimal', { ascending: false });
    } else if (sortBy === 'under_value') {
      query = query.order('under_price_decimal', { ascending: false });
    } else {
      query = query.order('last_10_pct', { ascending: false });
    }
    
    return query;
  });
  
  return (
    <div>
      {/* Filters */}
      <div className="filters grid grid-cols-2 md:grid-cols-5 gap-4">
        <label>
          Line Quality:
          <MultiSelect
            options={[
              { value: 'sharp', label: '✓ Sharp' },
              { value: 'soft', label: '⚠ Soft' },
            ]}
            value={lineQualityFilter}
            onChange={setLineQualityFilter}
          />
        </label>
        
        <label>
          Min Books:
          <select value={minBookCount} onChange={e => setMinBookCount(+e.target.value)}>
            <option value="1">Any (1+)</option>
            <option value="2">2+ books</option>
            <option value="3">3+ books</option>
            <option value="5">5+ books</option>
          </select>
        </label>
        
        <label>
          Back-to-Back:
          <select 
            value={includeBackToBack ? 'all' : 'exclude'} 
            onChange={e => setIncludeBackToBack(e.target.value === 'all')}
          >
            <option value="all">Include All</option>
            <option value="exclude">Exclude B2B</option>
          </select>
        </label>
        
        <label>
          Preferred Side:
          <select value={preferredSide} onChange={e => setPreferredSide(e.target.value as any)}>
            <option value="both">Both Sides</option>
            <option value="overs">Overs (65%+)</option>
            <option value="unders">Unders (35%-)</option>
          </select>
        </label>
        
        <label>
          Sort By:
          <select value={sortBy} onChange={e => setSortBy(e.target.value as any)}>
            <option value="hit_rate">Hit Rate %</option>
            <option value="over_value">Best Over Odds</option>
            <option value="under_value">Best Under Odds</option>
          </select>
        </label>
      </div>
      
      {/* Table */}
      <table className="w-full">
        <thead>
          <tr>
            <th>Player</th>
            <th>Market</th>
            <th>Line</th>
            <th>L10%</th>
            <th>Odds (O/U)</th>
            <th>Quality</th>
            <th>Context</th>
          </tr>
        </thead>
        <tbody>
          {data?.map(profile => (
            <tr key={profile.id}>
              <td>{profile.team_abbr} {/* player name */}</td>
              <td>{profile.market}</td>
              <td>{profile.line}</td>
              <td>{profile.last_10_pct}%</td>
              <td>
                <OddsDisplay 
                  overPrice={profile.over_price}
                  underPrice={profile.under_price}
                  overPriceDecimal={profile.over_price_decimal}
                  underPriceDecimal={profile.under_price_decimal}
                  last10Pct={profile.last_10_pct}
                />
              </td>
              <td>
                <LineQualityBadge 
                  quality={profile.line_quality}
                  bookCount={profile.book_count}
                />
              </td>
              <td className="flex gap-2">
                <HomeAwayBadge homeAway={profile.home_away} />
                <BackToBackBadge isBackToBack={profile.is_back_to_back} />
                {profile.is_primetime && <PrimeTimeBadge broadcast={profile.national_broadcast} />}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
```

---

## FAQs

### Q: How often is data updated?

**A:** 
- **Hit rate profiles:** Every hour (via cron/systemd)
- **Box scores:** Daily at 10 AM (previous day's games)
- **Injury status:** Daily at 11 AM
- **Odds (Redis):** Every 5-15 minutes (via OddsBlaze ingestor)

### Q: What if a player gets traded mid-season?

**A:**
- `team_id` and `team_abbr` in hit_rate_profiles reflect **current** team
- Box scores retain **historical** team_id for each game
- Hit rates use **all games** regardless of team

### Q: Can I filter by opponent?

**A:** Yes!
```typescript
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('opponent_team_id', 1610612747);  // vs Lakers
```

### Q: How do I know if a game is nationally televised?

**A:** Use the `national_broadcast` and `is_primetime` fields:
```typescript
// Get all prime time games (national broadcasts)
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('is_primetime', true);

// Get ESPN games specifically
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('national_broadcast', 'ESPN');

// National broadcast values include: ESPN, TNT, ABC, NBA TV, etc.
// If null, it's a local broadcast only
```

### Q: Can I analyze home vs away performance?

**A:** Yes! Use the `home_away` field:
```typescript
// Compare a player's home vs away hit rates
const { data: homeStats } = await supabase
  .from('nba_hit_rate_profiles')
  .select('last_10_pct, season_pct, season_avg')
  .eq('player_id', 201939)
  .eq('market', 'player_points')
  .eq('home_away', 'H');

const { data: awayStats } = await supabase
  .from('nba_hit_rate_profiles')
  .select('last_10_pct, season_pct, season_avg')
  .eq('player_id', 201939)
  .eq('market', 'player_points')
  .eq('home_away', 'A');

// home_away values: 'H' for home, 'A' for away
```

### Q: What are "trap lines" and how do I avoid them?

**A:** Trap lines have extreme juice (e.g., -1100 odds) that inflate hit rates artificially. Use `line_quality` to filter:

```typescript
// PROBLEM: Without filtering, top of list is -1100 gimme bets
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .gte('last_10_pct', 70)
  .order('last_10_pct', { ascending: false });
// Result: Full of 95% hit rates on -1100 lines (not valuable!)

// SOLUTION: Filter by line_quality
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('line_quality', 'sharp')  // Only sharp lines
  .gte('last_10_pct', 70)
  .order('last_10_pct', { ascending: false });
// Result: Meaningful 70%+ hit rates on competitive lines

// Line quality values:
// - 'sharp': Competitive odds around -110/-110 (standard vig)
// - 'soft': Higher juice but reasonable (e.g., -150/+130)
// - 'trap': Extreme juice (e.g., -1100) or single-book-only lines
```

### Q: What does `book_count` mean?

**A:** It's the number of sportsbooks offering this specific line. More books = more reliable.

```typescript
// High book count = market consensus
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .gte('book_count', 3)  // 3+ books agree on this line
  .gte('last_10_pct', 65)
  .order('book_count', { ascending: false });

// Low book count might be a trap or outlier
// Book count 1 + extreme juice = definitely a trap
```

### Q: How do I use `over_price_decimal` and `under_price_decimal`?

**A:** These fields let you sort/filter by odds value for each side independently:

```typescript
// Find best value OVERS (high hit rate + good over odds)
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .gte('last_10_pct', 70)                          // High over hit rate
  .gte('over_price_decimal', 1.90)                  // Decent over odds (-110 or better)
  .order('over_price_decimal', { ascending: false }); // Best over odds first

// Find best value UNDERS (low over hit rate + good under odds)
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .lte('last_10_pct', 35)                           // Low over hit rate
  .gte('under_price_decimal', 1.90)                 // Decent under odds
  .order('under_price_decimal', { ascending: false }); // Best under odds first

// Decimal conversion:
// +120 = 2.20 decimal
// Even (+100) = 2.00 decimal
// -110 = 1.909 decimal
// -150 = 1.667 decimal
```

### Q: What's the significance of `is_back_to_back`?

**A:** Back-to-back games can impact player performance due to fatigue:

```typescript
// Strategy 1: Avoid back-to-backs (fatigue risk)
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('is_back_to_back', false)  // Well-rested players only
  .gte('last_10_pct', 70)
  .gte('over_price_decimal', 1.90);

// Strategy 2: Target back-to-back UNDERs (fatigue play)
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('is_back_to_back', true)
  .lte('last_10_pct', 40)                           // Low over hit rate
  .gte('under_price_decimal', 1.90)                 // Good under odds
  .order('under_price_decimal', { ascending: false });  // Best under value

// Back-to-back + travel (away) = even more fatigue
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('is_back_to_back', true)
  .eq('home_away', 'A')  // Away game
  .lte('last_10_pct', 35)
  .order('under_price_decimal', { ascending: false });  // Best under opportunities
```

### Q: How do combo stats work (PRA, PR, PA)?

**A:** They're calculated by **adding the individual stats** for each game:
- PRA = Points + Rebounds + Assists (per game)
- PR = Points + Rebounds (per game)
- Then hit rates calculated the same way as individual stats

### Q: What happens during All-Star break / off-season?

**A:**
- Odds disappear from Redis
- Hit rate calculator runs but finds nothing to process
- Existing profiles remain in database (can be queried for historical analysis)
- No new profiles created until games resume

### Q: Can I see historical hit rates (not just upcoming games)?

**A:** The table is designed for **upcoming games** (future bets). For historical analysis:
- Query `nba_player_box_scores` directly
- Calculate on-demand using the same logic
- Or add a `--historical` mode to the hit rate calculator

---

## Quick Reference

### Key Environment Variables Needed

```bash
# Supabase
NEXT_PUBLIC_SUPABASE_URL=https://your-project.supabase.co
NEXT_PUBLIC_SUPABASE_ANON_KEY=your-anon-key
SUPABASE_SERVICE_ROLE_KEY=your-service-key  # For API routes

# Redis (for caching on-demand calculations)
UPSTASH_REDIS_REST_URL=https://your-redis.upstash.io
UPSTASH_REDIS_REST_TOKEN=your-token
```

### Common Markets Reference

| Market Code | Description | DB Column |
|------------|-------------|-----------|
| `player_points` | Points scored | `pts` |
| `player_rebounds` | Total rebounds | `reb` |
| `player_assists` | Assists | `ast` |
| `player_threes_made` | 3-pointers made | `fg3m` |
| `player_blocks` | Blocks | `blk` |
| `player_steals` | Steals | `stl` |
| `player_turnovers` | Turnovers | `tov` |
| `player_points_rebounds_assists` | PRA combo | Calculated |
| `player_points_rebounds` | PR combo | Calculated |
| `player_points_assists` | PA combo | Calculated |
| `player_rebounds_assists` | RA combo | Calculated |
| `player_blocks_steals` | BS combo | Calculated |

### Typical Query Response Times

| Query Type | Expected Time | Notes |
|-----------|---------------|-------|
| Main table (pre-calculated) | 10-50ms | Indexed |
| Player drill-down | 10-30ms | Indexed by player_id |
| Today's games | 20-50ms | Indexed by game_date |
| On-demand calculation (cached) | 5-10ms | Redis cache hit |
| On-demand calculation (uncached) | 100-300ms | DB query + calculation |

---

## Support & Troubleshooting

### No Data Showing

**Check:**
1. Is `nba_hit_rate_profiles` table populated?
   ```sql
   SELECT COUNT(*) FROM nba_hit_rate_profiles;
   ```

2. Is hit rate calculator running?
   ```bash
   systemctl status nba-hit-rates.timer  # If scheduled
   ```

3. Are there active odds in Redis?
   ```bash
   redis-cli -u $UPSTASH_REDIS_REST_URL HLEN props:nba:rows:prim
   ```

### High NULL Percentage

If many records have NULL hit rates:
- Check if box scores are being ingested properly
- Verify season filter matches (2025-26 vs 2024-25)
- Ensure preseason games are excluded

### Stale Data

If hit rates seem outdated:
- Check when `updated_at` timestamp was last modified
- Verify hit rate calculator is running hourly
- Check box score ingestor ran successfully (daily 10 AM)

---

## Next Steps

1. **Build main table view** - Display all props sorted by hit rate
2. **Implement filtering** - By market, team, min hit rate, sample size
3. **Create player drill-down** - Show game logs and alternate lines
4. **Add on-demand endpoint** - For custom line calculations with caching
5. **Set up monitoring** - Track when data was last updated
6. **Add sample size badges** - Warn users about small sample sizes (<10 games)

---

**Questions?** Contact backend team or check the following files:
- `nba/calculate_hit_rates.py` - Main hit rate calculator
- `nba/HIT_RATE_GUIDE.md` - Technical documentation
- `nba/ingest_daily_boxscores.py` - Box score data source
- `Hostinger/ProphetX/ingestor_nba_oddsblaze_v2.py` - Odds data source

