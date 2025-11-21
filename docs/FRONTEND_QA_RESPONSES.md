# Frontend Agent Q&A Responses

## 1. Market Key Mapping ✅ FIXED

**Issue:** SSE consumer was using `player_threes` but database uses `player_threes_made`.

**Resolution:** Updated SSE consumer to use `player_threes_made` for consistency.

### Canonical Market Keys (use these everywhere)

| Market Key | Display Name | Notes |
|------------|--------------|-------|
| `player_points` | Points | |
| `player_rebounds` | Rebounds | |
| `player_assists` | Assists | |
| `player_threes_made` | 3-Pointers Made | ⚠️ Note the `_made` suffix |
| `player_steals` | Steals | |
| `player_blocks` | Blocks | |
| `player_turnovers` | Turnovers | |
| `player_pra` | PTS+REB+AST | |
| `player_pr` | PTS+REB | |
| `player_pa` | PTS+AST | |
| `player_ra` | REB+AST | |
| `player_bs` | BLK+STL | |
| `player_double_double` | Double Double | |
| `player_fantasy` | Fantasy Points | |
| `game_spread` | Point Spread | Game-level |
| `game_total` | Game Total | Game-level |
| `team_total` | Team Total | |

### Import from types.ts
```typescript
import { MARKETS, MarketKey } from '@/lib/odds/types';

// Type-safe market usage
const market: MarketKey = 'player_threes_made';
const displayName = MARKETS[market]; // "3-Pointers Made"
```

---

## 2. Player Name Normalization ✅ SHARED FUNCTION

**The normalization rules are:**
1. Lowercase
2. Spaces → underscores
3. Remove periods (.)
4. Remove apostrophes (')
5. Hyphens → underscores

### Examples
| Original | Normalized |
|----------|------------|
| LeBron James | `lebron_james` |
| De'Aaron Fox | `deaaron_fox` |
| P.J. Washington | `pj_washington` |
| Karl-Anthony Towns | `karl_anthony_towns` |
| Shai Gilgeous-Alexander | `shai_gilgeous_alexander` |

### Shared Function (from types.ts)
```typescript
/**
 * Normalize player name to match Redis selection key format.
 * MUST match SSE consumer's normalization exactly.
 */
export function normalizePlayerName(name: string): string {
  return name
    .toLowerCase()
    .replace(/ /g, '_')
    .replace(/\./g, '')
    .replace(/'/g, '')
    .replace(/-/g, '_');
}

// Usage
const selectionKey = `${normalizePlayerName('De\'Aaron Fox')}|over|25.5`;
// → "deaaron_fox|over|25.5"
```

### Selection Key Format
```
{normalized_name}|{side}|{line}

Examples:
lebron_james|over|25.5
deaaron_fox|under|19.5
game_total|over|225.5
golden_state_warriors|spread|-6
```

---

## 3. Performance Consideration ✅ RECOMMENDATIONS

**You're right that `KEYS` can be slow.** Here are the recommended approaches:

### Option A: Query Per-Event (RECOMMENDED for odds screen)

When showing odds for a specific game, query only that event:

```typescript
// ✅ GOOD - Specific event query
async function getEventOdds(eventId: string, market: string) {
  const pattern = `odds:nba:${eventId}:${market}:*`;
  const keys = await redis.keys(pattern);
  // Only returns ~15-20 keys (one per book)
}
```

**Why this is fine:**
- Typical: 10-15 books per market
- ~15 `KEYS` results, not thousands
- Fast enough for real-time

### Option B: Maintain Active Events Index (for global queries)

If you need to query across ALL events, add an index:

```typescript
// SSE consumer would also maintain:
// SET active_events:nba → [event_id1, event_id2, ...]

async function getAllActiveEvents(): Promise<string[]> {
  return await redis.smembers('active_events:nba');
  // Returns ~10-15 event IDs for today's games
}

async function getAllOddsForMarket(market: string) {
  const events = await getAllActiveEvents();
  
  // Parallel fetch per event
  const allOdds = await Promise.all(
    events.map(eventId => getEventOdds(eventId, market))
  );
  
  return allOdds.flat();
}
```

### Option C: Use SCAN (if you must query globally)

```typescript
async function scanAllOdds(market: string) {
  const pattern = `odds:nba:*:${market}:*`;
  const keys: string[] = [];
  
  let cursor = '0';
  do {
    const [nextCursor, batch] = await redis.scan(cursor, {
      match: pattern,
      count: 100,
    });
    cursor = nextCursor;
    keys.push(...batch);
  } while (cursor !== '0');
  
  return keys;
}
```

### Recommendation Summary

| Use Case | Approach |
|----------|----------|
| Single game odds screen | Query per-event (Option A) |
| Hit rate cheatsheet | Query per-event using event_id from DB |
| "Best odds across all games" | Active events index (Option B) |
| Admin/debugging | SCAN (Option C) |

---

## 4. WebSocket vs Direct Redis ✅ PHASED APPROACH

**Agreed!** Here's the recommended phasing:

### Phase 1: Direct Redis (Start Here)

Use Upstash REST API for all initial implementation:

```typescript
// lib/redis.ts
import { Redis } from '@upstash/redis';

export const redis = new Redis({
  url: process.env.NEXT_PUBLIC_REDIS_REST_URL!,
  token: process.env.NEXT_PUBLIC_REDIS_REST_TOKEN!,
});
```

**Use for:**
- Page load / initial data fetch
- API routes (server-side)
- Hit rate cheatsheet
- Player drill-down

**Example API route:**
```typescript
// app/api/odds/[eventId]/[market]/route.ts
import { redis } from '@/lib/redis';

export async function GET(
  request: Request,
  { params }: { params: { eventId: string; market: string } }
) {
  const { eventId, market } = params;
  
  const pattern = `odds:nba:${eventId}:${market}:*`;
  const keys = await redis.keys(pattern);
  
  if (keys.length === 0) {
    return Response.json({ books: {} });
  }
  
  const values = await redis.mget<string[]>(...keys);
  
  const books: Record<string, any> = {};
  keys.forEach((key, i) => {
    const book = key.split(':').pop()!;
    books[book] = JSON.parse(values[i] || '{}');
  });
  
  return Response.json({ books });
}
```

### Phase 2: WebSocket (Add Later)

Add real-time updates after Phase 1 is working:

```typescript
// Only needed for live odds updates
const { isConnected, lastUpdate } = useOddsSocket('nba');

useEffect(() => {
  if (lastUpdate?.type === 'odds_update') {
    // Trigger refetch via SWR or React Query
    mutate(`/api/odds/${eventId}/${market}`);
  }
}, [lastUpdate]);
```

### Phase 2.5: Polling Fallback

Before WebSocket, simple polling works:

```typescript
// Poll every 10 seconds for live games
const { data } = useSWR(
  `/api/odds/${eventId}/${market}`,
  fetcher,
  { refreshInterval: isLive ? 10000 : 60000 }
);
```

---

## Quick Start Checklist

### Frontend Setup

1. **Install Upstash Redis client:**
   ```bash
   npm install @upstash/redis
   ```

2. **Add env vars:**
   ```env
   NEXT_PUBLIC_REDIS_REST_URL=https://xxx.upstash.io
   NEXT_PUBLIC_REDIS_REST_TOKEN=xxx
   ```

3. **Copy types file:**
   ```
   Hostinger/websocket/types.ts → your-frontend/lib/odds/types.ts
   ```

4. **Create Redis client:**
   ```typescript
   // lib/redis.ts
   import { Redis } from '@upstash/redis';
   
   export const redis = new Redis({
     url: process.env.NEXT_PUBLIC_REDIS_REST_URL!,
     token: process.env.NEXT_PUBLIC_REDIS_REST_TOKEN!,
   });
   ```

5. **Create API route for odds:**
   See example above.

6. **Test with known event:**
   ```typescript
   const eventId = 'your-known-event-id';
   const data = await fetch(`/api/odds/${eventId}/player_points`);
   ```

---

## Testing Queries

### Get All Events
```bash
# Via Upstash CLI or Redis CLI
KEYS events:nba:*
```

### Get Specific Event
```bash
GET events:nba:60062acc-2946-5a21-b99d-9f3503331800
```

### Get All Books for a Market
```bash
KEYS odds:nba:60062acc-2946-5a21-b99d-9f3503331800:player_points:*
```

### Get Specific Book's Data
```bash
GET odds:nba:60062acc-2946-5a21-b99d-9f3503331800:player_points:draftkings
```

---

## Files Updated

| File | Change |
|------|--------|
| `Hostinger/ProphetX/sse_consumer_nba.py` | Fixed `player_threes` → `player_threes_made` |
| `Hostinger/websocket/types.ts` | Updated MARKETS constant |
| `docs/FRONTEND_ODDS_INTEGRATION.md` | Full integration guide |
| `docs/FRONTEND_QA_RESPONSES.md` | This file |


