# Frontend Odds Screen Integration Guide

## Overview

This guide explains how to integrate the new SSE-powered odds system into your frontend.

## Architecture

```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│  SSE Consumer   │────▶│     Redis       │────▶│   WebSocket     │
│  (Python)       │     │   (Upstash)     │     │   Server (Node) │
└─────────────────┘     └─────────────────┘     └────────┬────────┘
                                                         │
                                                         ▼
                                                ┌─────────────────┐
                                                │    Frontend     │
                                                │    (React)      │
                                                └─────────────────┘
```

## Redis Key Structure

### Odds Keys
```
odds:nba:{event_id}:{market}:{book}
```

Example:
```
odds:nba:60062acc-2946-5a21-b99d-9f3503331800:player_points:draftkings
```

Contains JSON hash of all selections:
```json
{
  "lebron_james|over|25.5": {
    "player": "LeBron James",
    "player_id": "2544",
    "jersey_number": "23",
    "position": "SF",
    "team": "LAL",
    "team_name": "Los Angeles Lakers",
    "side": "over",
    "line": 25.5,
    "price": "-115",
    "price_decimal": 1.8696,
    "main": true,
    "locked": false,
    "link": "https://...",
    "sgp": "abc123...",
    "raw_market": "Player Points",
    "updated": "2025-12-21T04:25:25.167Z"
  },
  "lebron_james|under|25.5": { ... },
  "anthony_davis|over|22.5": { ... }
}
```

### Event Keys
```
events:nba:{event_id}
```

Contains:
```json
{
  "event_id": "60062acc-2946-5a21-b99d-9f3503331800",
  "is_live": false,
  "commence_time": "2025-12-21T01:30:00.000Z",
  "home_team_id": "5f382525-5eb7-5506-b54c-0446ef5076d9",
  "home_team": "GSW",
  "home_team_name": "Golden State Warriors",
  "away_team_id": "0596eab9-f8fc-503a-9626-527c17365b5b",
  "away_team": "PHX",
  "away_team_name": "Phoenix Suns",
  "updated": "2025-12-21T04:25:25.167Z"
}
```

### Market Types

| Market Key | Display Name |
|------------|--------------|
| `player_points` | Points |
| `player_rebounds` | Rebounds |
| `player_assists` | Assists |
| `player_threes` | 3-Pointers Made |
| `player_pra` | PTS+REB+AST |
| `player_pr` | PTS+REB |
| `player_pa` | PTS+AST |
| `player_ra` | REB+AST |
| `player_steals` | Steals |
| `player_blocks` | Blocks |
| `player_bs` | BLK+STL |
| `player_turnovers` | Turnovers |
| `game_spread` | Point Spread |
| `game_total` | Game Total |
| `game_moneyline` | Moneyline |
| `1st_half_total_points` | 1H Total |
| `team_total` | Team Total |

---

## Environment Variables

```env
# Frontend .env.local
NEXT_PUBLIC_WS_URL=wss://your-vps:8080
NEXT_PUBLIC_REDIS_REST_URL=https://xxx.upstash.io
NEXT_PUBLIC_REDIS_REST_TOKEN=xxx
```

---

## Option 1: Direct Redis (Upstash REST API)

For simpler setups without WebSocket server:

```typescript
// lib/redis.ts
import { Redis } from '@upstash/redis';

export const redis = new Redis({
  url: process.env.NEXT_PUBLIC_REDIS_REST_URL!,
  token: process.env.NEXT_PUBLIC_REDIS_REST_TOKEN!,
});
```

### Fetch All Events
```typescript
async function getTodaysEvents(): Promise<Event[]> {
  const keys = await redis.keys('events:nba:*');
  if (keys.length === 0) return [];
  
  const values = await redis.mget<string[]>(...keys);
  
  return values
    .filter(Boolean)
    .map(v => JSON.parse(v))
    .filter(e => isToday(e.commence_time))
    .sort((a, b) => new Date(a.commence_time).getTime() - new Date(b.commence_time).getTime());
}
```

### Fetch Odds for a Market
```typescript
async function getMarketOdds(eventId: string, market: string) {
  const pattern = `odds:nba:${eventId}:${market}:*`;
  const keys = await redis.keys(pattern);
  
  if (keys.length === 0) return {};
  
  const values = await redis.mget<string[]>(...keys);
  
  const result: Record<string, Record<string, Selection>> = {};
  
  keys.forEach((key, i) => {
    const book = key.split(':').pop()!;
    result[book] = JSON.parse(values[i] || '{}');
  });
  
  return result;
}
```

### Get Best Odds for a Player
```typescript
async function getPlayerBestOdds(
  eventId: string,
  market: string,
  playerName: string,
  line: number,
  side: 'over' | 'under' = 'over'
) {
  const allBooks = await getMarketOdds(eventId, market);
  
  // Normalize player name to match key format
  const normalizedPlayer = playerName
    .toLowerCase()
    .replace(/ /g, '_')
    .replace(/\./g, '')
    .replace(/'/g, '');
  
  const selectionKey = `${normalizedPlayer}|${side}|${line}`;
  
  const odds: { book: string; price: string; decimal: number; link: string }[] = [];
  
  for (const [book, selections] of Object.entries(allBooks)) {
    const sel = selections[selectionKey];
    if (sel && !sel.locked) {
      odds.push({
        book,
        price: sel.price,
        decimal: sel.price_decimal,
        link: sel.link,
      });
    }
  }
  
  // Sort by best price (highest decimal = best for bettor)
  odds.sort((a, b) => b.decimal - a.decimal);
  
  return {
    best: odds[0] || null,
    all: odds,
    pinnacle: odds.find(o => o.book === 'pinnacle'),
  };
}
```

---

## Option 2: WebSocket for Real-Time Updates

### Connect to WebSocket Server

```typescript
// hooks/useOddsSocket.ts
import { useEffect, useRef, useState, useCallback } from 'react';

const WS_URL = process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8080';

interface OddsUpdate {
  type: 'odds_update' | 'market_data' | 'connected';
  keys?: string[];
  count?: number;
  books?: Record<string, Record<string, Selection>>;
  event_id?: string;
  market?: string;
}

export function useOddsSocket(sport: string = 'nba') {
  const [isConnected, setIsConnected] = useState(false);
  const [lastUpdate, setLastUpdate] = useState<OddsUpdate | null>(null);
  const wsRef = useRef<WebSocket | null>(null);

  const connect = useCallback(() => {
    const ws = new WebSocket(WS_URL);
    wsRef.current = ws;

    ws.onopen = () => {
      setIsConnected(true);
      ws.send(JSON.stringify({ type: 'subscribe', sports: [sport] }));
    };

    ws.onmessage = (event) => {
      const data = JSON.parse(event.data);
      setLastUpdate(data);
    };

    ws.onclose = () => {
      setIsConnected(false);
      setTimeout(connect, 3000); // Reconnect
    };
  }, [sport]);

  useEffect(() => {
    connect();
    return () => wsRef.current?.close();
  }, [connect]);

  const fetchMarket = useCallback((eventId: string, market: string) => {
    wsRef.current?.send(JSON.stringify({
      type: 'fetch_market',
      sport,
      event_id: eventId,
      market,
    }));
  }, [sport]);

  return { isConnected, lastUpdate, fetchMarket };
}
```

### Usage in Component

```tsx
function OddsScreen() {
  const { isConnected, lastUpdate, fetchMarket } = useOddsSocket('nba');
  const [events, setEvents] = useState<Event[]>([]);
  const [selectedEvent, setSelectedEvent] = useState<string | null>(null);
  const [selectedMarket, setSelectedMarket] = useState('player_points');
  const [odds, setOdds] = useState<Record<string, Record<string, Selection>>>({});

  // Fetch initial events
  useEffect(() => {
    getTodaysEvents().then(setEvents);
  }, []);

  // Fetch odds when event/market changes
  useEffect(() => {
    if (selectedEvent) {
      fetchMarket(selectedEvent, selectedMarket);
    }
  }, [selectedEvent, selectedMarket, fetchMarket]);

  // Handle WebSocket updates
  useEffect(() => {
    if (!lastUpdate) return;

    if (lastUpdate.type === 'market_data' && lastUpdate.books) {
      setOdds(lastUpdate.books);
    }

    if (lastUpdate.type === 'odds_update') {
      // Check if our current view was updated
      const isRelevant = lastUpdate.keys?.some(key =>
        key.includes(selectedEvent!) && key.includes(selectedMarket)
      );
      if (isRelevant) {
        fetchMarket(selectedEvent!, selectedMarket);
      }
    }
  }, [lastUpdate, selectedEvent, selectedMarket, fetchMarket]);

  return (
    <div>
      {/* Connection Status */}
      <div className="flex items-center gap-2 mb-4">
        <span className={`w-2 h-2 rounded-full ${isConnected ? 'bg-green-500' : 'bg-red-500'}`} />
        <span className="text-sm text-gray-500">
          {isConnected ? 'Live' : 'Reconnecting...'}
        </span>
      </div>

      {/* Event Selector */}
      <select onChange={(e) => setSelectedEvent(e.target.value)}>
        <option value="">Select Game</option>
        {events.map(event => (
          <option key={event.event_id} value={event.event_id}>
            {event.away_team} @ {event.home_team}
          </option>
        ))}
      </select>

      {/* Market Selector */}
      <select value={selectedMarket} onChange={(e) => setSelectedMarket(e.target.value)}>
        <option value="player_points">Points</option>
        <option value="player_rebounds">Rebounds</option>
        <option value="player_assists">Assists</option>
        <option value="player_threes">3-Pointers</option>
        <option value="player_pra">PTS+REB+AST</option>
      </select>

      {/* Odds Table */}
      <OddsTable odds={odds} />
    </div>
  );
}
```

---

## Odds Table Component

```tsx
interface OddsTableProps {
  odds: Record<string, Record<string, Selection>>;
}

function OddsTable({ odds }: OddsTableProps) {
  // Get all unique players from all books
  const allPlayers = useMemo(() => {
    const players = new Map<string, { name: string; line: number; side: string }>();
    
    Object.values(odds).forEach(bookData => {
      Object.entries(bookData).forEach(([key, sel]) => {
        if (!players.has(key)) {
          players.set(key, {
            name: sel.player,
            line: sel.line,
            side: sel.side,
          });
        }
      });
    });
    
    // Sort by player name, then line
    return Array.from(players.entries())
      .filter(([key]) => key.includes('|over|')) // Only show "over" rows
      .sort((a, b) => a[1].name.localeCompare(b[1].name));
  }, [odds]);

  const books = Object.keys(odds);

  return (
    <table className="w-full">
      <thead>
        <tr>
          <th>Player</th>
          <th>Line</th>
          {books.map(book => (
            <th key={book} className="capitalize">{book}</th>
          ))}
          <th>Best</th>
        </tr>
      </thead>
      <tbody>
        {allPlayers.map(([selectionKey, player]) => {
          // Get this player's odds from each book
          const playerOdds = books.map(book => ({
            book,
            ...odds[book]?.[selectionKey],
          })).filter(o => o.price);

          // Find best
          const best = playerOdds.reduce((best, curr) => 
            curr.price_decimal > (best?.price_decimal || 0) ? curr : best
          , null as any);

          return (
            <tr key={selectionKey}>
              <td>{player.name}</td>
              <td>O {player.line}</td>
              {books.map(book => {
                const sel = odds[book]?.[selectionKey];
                const isBest = sel?.price === best?.price;
                return (
                  <td key={book} className={isBest ? 'bg-green-100 font-bold' : ''}>
                    {sel?.locked ? '🔒' : sel?.price || '-'}
                  </td>
                );
              })}
              <td className="font-bold text-green-600">
                {best?.price} ({best?.book})
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
```

---

## Hit Rate Integration

For the hit rate cheatsheet, add `event_id` to your RPC and use it to fetch live odds:

```tsx
function HitRateCheatsheet() {
  const [data, setData] = useState([]);

  useEffect(() => {
    // Fetch hit rate data with event_id
    supabase.rpc('get_hit_rate_cheatsheet', {
      p_dates: [formatDate(new Date())],
      p_markets: ['player_points'],
    }).then(({ data }) => setData(data));
  }, []);

  return (
    <table>
      <thead>
        <tr>
          <th>Player</th>
          <th>Line</th>
          <th>Hit Rate</th>
          <th>DvP</th>
          <th>Live Odds</th>
          <th>Best Book</th>
        </tr>
      </thead>
      <tbody>
        {data.map(row => (
          <HitRateRow key={row.player_id} row={row} />
        ))}
      </tbody>
    </table>
  );
}

function HitRateRow({ row }) {
  const [liveOdds, setLiveOdds] = useState(null);

  useEffect(() => {
    // Fetch live odds for this player's line
    getPlayerBestOdds(
      row.event_id,
      row.market,
      row.player_name,
      row.line,
      'over'
    ).then(setLiveOdds);
  }, [row]);

  return (
    <tr>
      <td>{row.player_name}</td>
      <td>O {row.line}</td>
      <td>{(row.hit_rate * 100).toFixed(0)}%</td>
      <td>#{row.dvp_rank}</td>
      <td>
        {liveOdds?.all.slice(0, 3).map(o => (
          <span key={o.book} className="mr-2">
            {o.book}: {o.price}
          </span>
        ))}
      </td>
      <td className="font-bold text-green-600">
        {liveOdds?.best?.book}: {liveOdds?.best?.price}
      </td>
    </tr>
  );
}
```

---

## Edge Calculation Examples

```typescript
// Compare to Pinnacle (sharp book)
function calculateEdge(best: Selection, pinnacle: Selection | undefined) {
  if (!pinnacle) return null;
  
  const edge = best.price_decimal - pinnacle.price_decimal;
  const edgePct = ((best.price_decimal / pinnacle.price_decimal) - 1) * 100;
  
  return {
    edge: edge.toFixed(3),
    edgePct: edgePct.toFixed(2) + '%',
    hasValue: edge > 0,
  };
}

// Compare to market average
function calculateAvgEdge(best: Selection, allBooks: Selection[]) {
  const avg = allBooks.reduce((sum, b) => sum + b.price_decimal, 0) / allBooks.length;
  const edge = best.price_decimal - avg;
  
  return {
    edge: edge.toFixed(3),
    avgOdds: avg.toFixed(3),
  };
}

// Custom weighted fair value
function calculateWeightedEdge(
  best: Selection,
  allBooks: Selection[],
  weights: Record<string, number> // e.g., { pinnacle: 0.5, circa: 0.5 }
) {
  let totalWeight = 0;
  let weightedSum = 0;
  
  for (const [book, weight] of Object.entries(weights)) {
    const sel = allBooks.find(b => b.book === book);
    if (sel) {
      weightedSum += sel.price_decimal * weight;
      totalWeight += weight;
    }
  }
  
  const fairValue = totalWeight > 0 ? weightedSum / totalWeight : best.price_decimal;
  const edge = best.price_decimal - fairValue;
  
  return {
    fairValue: fairValue.toFixed(3),
    edge: edge.toFixed(3),
    hasValue: edge > 0,
  };
}
```

---

## Summary

| Component | How to Access |
|-----------|---------------|
| All events | `redis.keys('events:nba:*')` |
| Event details | `redis.get('events:nba:{event_id}')` |
| All books for a market | `redis.keys('odds:nba:{event_id}:{market}:*')` |
| Specific book's odds | `redis.get('odds:nba:{event_id}:{market}:{book}')` |
| Player's odds across books | Iterate all book keys, extract by selection key |
| Real-time updates | WebSocket subscription to `odds_updates:nba` |

---

## Files Reference

- WebSocket Server: `Hostinger/websocket/odds_ws_server.js`
- React Hook: `Hostinger/websocket/useOddsSocket.ts`
- SSE Consumer: `Hostinger/ProphetX/sse_consumer_nba.py`
- Service File: `Hostinger/services/odds-websocket.service`


