# Fetching Game Totals & Spreads - Frontend Guide

## Overview

You have **two options** for getting game totals and spreads:

1. **Static Data** from `nba_hit_rate_profiles` (fast, pre-calculated)
2. **Live Odds** from Redis via API (real-time, updates every 30s)

---

## Option 1: Static Data from Database (Recommended for Most Cases)

### What You Get

- **Game total** (over/under points)
- **Team spread**
- Pulled from `nba_games_hr` when hit rates are calculated

### How to Use

```typescript
// Get hit rate profile with game context
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select(`
    player_id,
    market,
    line,
    last_10_pct,
    spread,          -- Team spread (e.g., -5.5)
    total,           -- Game total (e.g., 225.5)
    home_away,
    opponent_team_name,
    game_date
  `)
  .eq('player_id', 201939)
  .eq('market', 'player_points')
  .single();

// Use the data
console.log(`Game Total: ${data.total}`);        // 225.5
console.log(`Team Spread: ${data.spread}`);      // -5.5
console.log(`Home/Away: ${data.home_away}`);     // "H"
```

### Pros & Cons

✅ **Pros:**
- Instant (no API call)
- Included with hit rate data
- No extra complexity

❌ **Cons:**
- Static (from when game was scheduled)
- Not real-time odds
- Might be slightly off from current betting lines

---

## Option 2: Live Odds from Redis (Real-Time)

### What You Get

- **Live game total** with over/under prices
- **Live spread** for both teams with prices
- **Live moneyline** for both teams
- Updates every 30 seconds

### Database Schema Addition

First, add `event_id` to hit rate profiles:

```sql
-- Run this migration
psql < nba/add_event_id_field.sql
```

This adds:
```sql
ALTER TABLE nba_hit_rate_profiles
ADD COLUMN event_id text;
```

### Frontend Usage

#### Step 1: Get Event ID from Hit Rate Profile

```typescript
const { data: profile } = await supabase
  .from('nba_hit_rate_profiles')
  .select('event_id, game_id')
  .eq('player_id', 201939)
  .eq('market', 'player_points')
  .single();

console.log(profile.event_id);  // "fb65d0c2-c484-5c1f-b4e0-a52ad34c461f"
```

#### Step 2: Fetch Live Game Odds via API

```typescript
// Call your backend API
const response = await fetch('/api/nba/game-odds', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    event_id: profile.event_id
  })
});

const gameOdds = await response.json();

console.log(gameOdds);
// {
//   "event_id": "fb65d0c2-c484-5c1f-b4e0-a52ad34c461f",
//   "game_id": "0022500291",
//   "total": {
//     "line": 225.5,
//     "over_price": "-110",
//     "under_price": "-110"
//   },
//   "spread": {
//     "IND": {
//       "team": "IND",
//       "line": -5.5,
//       "price": "-110"
//     },
//     "DET": {
//       "team": "DET",
//       "line": +5.5,
//       "price": "-110"
//     }
//   },
//   "moneyline": {
//     "IND": "-220",
//     "DET": "+180"
//   }
// }
```

### Backend API Implementation

Create a Next.js API route:

**File:** `/pages/api/nba/game-odds.ts`

```typescript
import { NextRequest, NextResponse } from 'next/server';
import Redis from 'ioredis';

const redis = new Redis(process.env.UPSTASH_REDIS_REST_URL!);

const REDIS_KEY_PRIMARY = 'props:nba:rows:prim';

export async function POST(req: NextRequest) {
  const { event_id } = await req.json();
  
  if (!event_id) {
    return NextResponse.json(
      { error: 'event_id is required' },
      { status: 400 }
    );
  }
  
  try {
    // Fetch all primary lines from Redis
    const allLines = await redis.hgetall(REDIS_KEY_PRIMARY);
    
    const gameOdds = {
      total: null,
      spread: {},
      moneyline: {},
    };
    
    // Parse lines for this event
    for (const [sid, jsonStr] of Object.entries(allLines)) {
      const line = JSON.parse(jsonStr as string);
      
      // Only process lines for this event
      if (line.eid !== event_id) continue;
      
      const market = line.mkt;
      
      // Total
      if (market === 'game_total' || market === 'total_points') {
        gameOdds.total = {
          line: line.ln,
          over_price: line.best?.o?.price,
          under_price: line.best?.u?.price,
        };
      }
      
      // Spread
      if (market === 'spread' || market === 'point_spread') {
        gameOdds.spread[line.team] = {
          team: line.team,
          line: line.ln,
          price: line.best?.o?.price,
        };
      }
      
      // Moneyline
      if (market === 'moneyline' || market === 'h2h') {
        gameOdds.moneyline[line.team] = line.best?.o?.price;
      }
    }
    
    return NextResponse.json({
      event_id,
      ...gameOdds,
      status: 200,
    });
  } catch (error) {
    console.error('Error fetching game odds:', error);
    return NextResponse.json(
      { error: 'Failed to fetch game odds' },
      { status: 500 }
    );
  }
}
```

---

## Combined Strategy (Recommended)

Use **both** for the best UX:

```typescript
function GameContext({ profile }) {
  const [liveOdds, setLiveOdds] = useState(null);
  const [loading, setLoading] = useState(false);
  
  // Show static odds immediately
  const staticTotal = profile.total;
  const staticSpread = profile.spread;
  
  // Fetch live odds in background
  useEffect(() => {
    if (!profile.event_id) return;
    
    async function fetchLive() {
      setLoading(true);
      try {
        const response = await fetch('/api/nba/game-odds', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ event_id: profile.event_id }),
        });
        const data = await response.json();
        setLiveOdds(data);
      } catch (error) {
        console.error('Failed to fetch live odds:', error);
      } finally {
        setLoading(false);
      }
    }
    
    fetchLive();
  }, [profile.event_id]);
  
  return (
    <div className="game-context">
      <div className="total">
        <span>Game Total:</span>
        <span className="font-bold">
          {liveOdds?.total?.line || staticTotal}
        </span>
        {liveOdds && (
          <span className="text-xs text-gray-500">
            O: {liveOdds.total.over_price} / U: {liveOdds.total.under_price}
          </span>
        )}
        {loading && <Spinner size="sm" />}
      </div>
      
      <div className="spread">
        <span>Spread:</span>
        <span className="font-bold">
          {profile.home_away === 'H' 
            ? (liveOdds?.spread?.[profile.team_abbr]?.line || staticSpread)
            : staticSpread
          }
        </span>
        {liveOdds && (
          <span className="text-xs text-gray-500">
            {liveOdds.spread[profile.team_abbr]?.price}
          </span>
        )}
      </div>
    </div>
  );
}
```

---

## Redis Data Structure

For reference, here's what the Redis data looks like:

### Player Props (Already Using)

```json
{
  "eid": "fb65d0c2-c484-5c1f-b4e0-a52ad34c461f",
  "ent": "pid:player-uuid",
  "player": "LeBron James",
  "team": "LAL",
  "mkt": "player_points",
  "ln": 25.5,
  "best": {
    "o": { "price": "-110" },
    "u": { "price": "-110" }
  }
}
```

### Game Total

```json
{
  "eid": "fb65d0c2-c484-5c1f-b4e0-a52ad34c461f",
  "mkt": "game_total",
  "ln": 225.5,
  "best": {
    "o": { "price": "-110" },
    "u": { "price": "-110" }
  }
}
```

### Spread

```json
{
  "eid": "fb65d0c2-c484-5c1f-b4e0-a52ad34c461f",
  "mkt": "spread",
  "team": "IND",
  "ln": -5.5,
  "best": {
    "o": { "price": "-110" }
  }
}
```

### Moneyline

```json
{
  "eid": "fb65d0c2-c484-5c1f-b4e0-a52ad34c461f",
  "mkt": "moneyline",
  "team": "IND",
  "best": {
    "o": { "price": "-220" }
  }
}
```

---

## Key Points

### Event ID

- **Same for all props in a game** (players, totals, spreads, etc.)
- Stored in `nba_hit_rate_profiles.event_id`
- Use it to query Redis for game-level markets

### Market Names

Different odds providers use different names:
- **Total:** `game_total`, `total_points`, `total`
- **Spread:** `spread`, `point_spread`, `game_spread`
- **Moneyline:** `moneyline`, `money_line`, `h2h`

Your backend API should check all variants.

### Caching

```typescript
// Cache game odds for 30 seconds (since Redis updates every 30s)
const cache = new Map();

async function getCachedGameOdds(eventId: string) {
  const cached = cache.get(eventId);
  if (cached && Date.now() - cached.timestamp < 30000) {
    return cached.data;
  }
  
  const data = await fetchGameOdds(eventId);
  cache.set(eventId, { data, timestamp: Date.now() });
  return data;
}
```

---

## Deployment Checklist

### 1. Add event_id to Database

```bash
psql < nba/add_event_id_field.sql
```

### 2. Deploy Updated Calculator

```bash
scp nba/calculate_hit_rates.py root@vps:/opt/oddsmash/ingestors/
```

### 3. Run Calculator

```bash
PYTHONPATH=/opt/oddsmash /opt/oddsmash/.venv/bin/python \
  /opt/oddsmash/ingestors/calculate_hit_rates.py
```

### 4. Verify Event IDs

```sql
SELECT 
  COUNT(*) as total,
  COUNT(event_id) as has_event_id
FROM nba_hit_rate_profiles;
```

### 5. Create API Route

- Create `/api/nba/game-odds.ts` in your Next.js app
- Or deploy `nba/api_game_odds.py` as a separate service

### 6. Test

```typescript
// Fetch a profile
const { data: profile } = await supabase
  .from('nba_hit_rate_profiles')
  .select('event_id')
  .limit(1)
  .single();

// Fetch game odds
const response = await fetch('/api/nba/game-odds', {
  method: 'POST',
  body: JSON.stringify({ event_id: profile.event_id }),
});

console.log(await response.json());
```

---

## Recommendation

**For MVP:** Use **Option 1** (static data from `nba_hit_rate_profiles`)
- Instant
- No extra API calls
- Good enough for most use cases

**For Enhanced UX:** Add **Option 2** (live odds) later
- Real-time betting lines
- More accurate game context
- Better for serious bettors

---

**Files:**
- Backend API: `nba/api_game_odds.py`
- SQL Migration: `nba/add_event_id_field.sql`
- Calculator: `nba/calculate_hit_rates.py` (updated to store event_id)









