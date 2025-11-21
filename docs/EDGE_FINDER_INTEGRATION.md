# Edge Finder / Best Odds Integration Guide

## Overview

The Edge Finder compares odds across all sportsbooks to find +EV opportunities.

## Data Flow

```
active_events:nba (SET)     →  Get all event IDs
        ↓
events:nba:{event_id}       →  Get matchup info (teams, time)
        ↓
odds:nba:{event_id}:{market}:* →  Get all books for market
        ↓
Compare prices              →  Find best odds & calculate edge
```

---

## API Implementation

### `/api/edges/[sport]/route.ts`

```typescript
import { redis } from '@/lib/redis';
import { normalizePlayerName } from '@/lib/odds/types';

interface EdgeResult {
  event_id: string;
  home_team: string;
  away_team: string;
  commence_time: string;
  is_live: boolean;
  player: string;
  player_id: string;
  market: string;
  market_display: string;
  line: number;
  side: 'over' | 'under';
  
  // Best odds
  best_book: string;
  best_price: string;
  best_decimal: number;
  best_link: string;
  best_sgp: string | null;
  
  // Comparison
  pinnacle_price: string | null;
  pinnacle_decimal: number | null;
  average_decimal: number;
  
  // Edge calculations
  edge_vs_pinnacle: number | null;     // Decimal difference
  edge_vs_pinnacle_pct: number | null; // Percentage
  edge_vs_average: number;
  edge_vs_average_pct: number;
  
  // All books for this line
  all_books: Array<{
    book: string;
    price: string;
    decimal: number;
    link: string;
  }>;
}

export async function GET(
  request: Request,
  { params }: { params: { sport: string } }
) {
  const sport = params.sport; // 'nba'
  const url = new URL(request.url);
  
  // Query params
  const market = url.searchParams.get('market') || 'player_points';
  const minEdge = parseFloat(url.searchParams.get('min_edge') || '0');
  const compareBook = url.searchParams.get('compare') || 'pinnacle'; // pinnacle, circa, average
  const limit = parseInt(url.searchParams.get('limit') || '50');
  
  // 1. Get all active events
  const eventIds = await redis.smembers(`active_events:${sport}`);
  
  if (eventIds.length === 0) {
    return Response.json({ edges: [], count: 0 });
  }
  
  // 2. Fetch event metadata
  const eventKeys = eventIds.map(id => `events:${sport}:${id}`);
  const eventData = await redis.mget<string[]>(...eventKeys);
  
  const events: Record<string, any> = {};
  eventIds.forEach((id, i) => {
    if (eventData[i]) {
      events[id] = JSON.parse(eventData[i]);
    }
  });
  
  // 3. Fetch odds for each event
  const allEdges: EdgeResult[] = [];
  
  for (const eventId of eventIds) {
    const event = events[eventId];
    if (!event) continue;
    
    // Get all books for this market
    const oddsPattern = `odds:${sport}:${eventId}:${market}:*`;
    const oddsKeys = await redis.keys(oddsPattern);
    
    if (oddsKeys.length === 0) continue;
    
    const oddsData = await redis.mget<string[]>(...oddsKeys);
    
    // Build book -> selections map
    const bookSelections: Record<string, Record<string, any>> = {};
    oddsKeys.forEach((key, i) => {
      const book = key.split(':').pop()!;
      if (oddsData[i]) {
        bookSelections[book] = JSON.parse(oddsData[i]);
      }
    });
    
    // Get all unique selection keys
    const allSelectionKeys = new Set<string>();
    Object.values(bookSelections).forEach(selections => {
      Object.keys(selections).forEach(key => allSelectionKeys.add(key));
    });
    
    // Find best odds for each selection
    for (const selectionKey of allSelectionKeys) {
      // Skip non-player selections for player props
      if (market.startsWith('player_') && selectionKey.startsWith('game_')) {
        continue;
      }
      
      // Gather all book prices for this selection
      const bookPrices: Array<{
        book: string;
        price: string;
        decimal: number;
        link: string;
        sgp: string | null;
        selection: any;
      }> = [];
      
      for (const [book, selections] of Object.entries(bookSelections)) {
        const sel = selections[selectionKey];
        if (sel && !sel.locked) {
          bookPrices.push({
            book,
            price: sel.price,
            decimal: sel.price_decimal,
            link: sel.link,
            sgp: sel.sgp,
            selection: sel,
          });
        }
      }
      
      if (bookPrices.length < 2) continue; // Need at least 2 books to compare
      
      // Sort by best price (highest decimal)
      bookPrices.sort((a, b) => b.decimal - a.decimal);
      
      const best = bookPrices[0];
      const pinnacle = bookPrices.find(b => b.book === 'pinnacle');
      const circa = bookPrices.find(b => b.book === 'circa');
      const sharp = pinnacle || circa;
      
      // Calculate average
      const avgDecimal = bookPrices.reduce((sum, b) => sum + b.decimal, 0) / bookPrices.length;
      
      // Calculate edges
      const edgeVsPinnacle = pinnacle ? best.decimal - pinnacle.decimal : null;
      const edgeVsPinnaclePct = pinnacle 
        ? ((best.decimal / pinnacle.decimal) - 1) * 100 
        : null;
      
      const edgeVsAverage = best.decimal - avgDecimal;
      const edgeVsAveragePct = ((best.decimal / avgDecimal) - 1) * 100;
      
      // Filter by minimum edge
      const relevantEdge = compareBook === 'average' 
        ? edgeVsAverage 
        : (edgeVsPinnacle || edgeVsAverage);
      
      if (relevantEdge < minEdge) continue;
      
      // Parse selection key
      const [player, side, lineStr] = selectionKey.split('|');
      
      allEdges.push({
        event_id: eventId,
        home_team: event.home_team,
        away_team: event.away_team,
        commence_time: event.commence_time,
        is_live: event.is_live,
        
        player: best.selection.player,
        player_id: best.selection.player_id,
        market,
        market_display: getMarketDisplay(market),
        line: parseFloat(lineStr),
        side: side as 'over' | 'under',
        
        best_book: best.book,
        best_price: best.price,
        best_decimal: best.decimal,
        best_link: best.link,
        best_sgp: best.sgp,
        
        pinnacle_price: pinnacle?.price || null,
        pinnacle_decimal: pinnacle?.decimal || null,
        average_decimal: avgDecimal,
        
        edge_vs_pinnacle: edgeVsPinnacle,
        edge_vs_pinnacle_pct: edgeVsPinnaclePct,
        edge_vs_average: edgeVsAverage,
        edge_vs_average_pct: edgeVsAveragePct,
        
        all_books: bookPrices.map(b => ({
          book: b.book,
          price: b.price,
          decimal: b.decimal,
          link: b.link,
        })),
      });
    }
  }
  
  // Sort by edge (highest first)
  allEdges.sort((a, b) => {
    const aEdge = compareBook === 'average' ? a.edge_vs_average : (a.edge_vs_pinnacle || 0);
    const bEdge = compareBook === 'average' ? b.edge_vs_average : (b.edge_vs_pinnacle || 0);
    return bEdge - aEdge;
  });
  
  return Response.json({
    edges: allEdges.slice(0, limit),
    count: allEdges.length,
    market,
    compare_book: compareBook,
  });
}

function getMarketDisplay(market: string): string {
  const displays: Record<string, string> = {
    player_points: 'Points',
    player_rebounds: 'Rebounds',
    player_assists: 'Assists',
    player_threes_made: '3-Pointers',
    player_pra: 'PTS+REB+AST',
    player_steals: 'Steals',
    player_blocks: 'Blocks',
  };
  return displays[market] || market;
}
```

---

## Frontend Component

```tsx
'use client';

import { useState, useEffect } from 'react';
import useSWR from 'swr';

const MARKETS = [
  { key: 'player_points', label: 'Points' },
  { key: 'player_rebounds', label: 'Rebounds' },
  { key: 'player_assists', label: 'Assists' },
  { key: 'player_threes_made', label: '3-Pointers' },
  { key: 'player_pra', label: 'PTS+REB+AST' },
];

const COMPARE_OPTIONS = [
  { key: 'pinnacle', label: 'vs Pinnacle' },
  { key: 'circa', label: 'vs Circa' },
  { key: 'average', label: 'vs Average' },
];

export function EdgeFinder() {
  const [market, setMarket] = useState('player_points');
  const [compareBook, setCompareBook] = useState('pinnacle');
  const [minEdge, setMinEdge] = useState(0);
  
  const { data, isLoading, error } = useSWR(
    `/api/edges/nba?market=${market}&compare=${compareBook}&min_edge=${minEdge}`,
    fetcher,
    { refreshInterval: 30000 } // Refresh every 30 seconds
  );
  
  return (
    <div className="space-y-4">
      {/* Filters */}
      <div className="flex gap-4 flex-wrap">
        <select 
          value={market} 
          onChange={(e) => setMarket(e.target.value)}
          className="px-3 py-2 border rounded"
        >
          {MARKETS.map(m => (
            <option key={m.key} value={m.key}>{m.label}</option>
          ))}
        </select>
        
        <select 
          value={compareBook} 
          onChange={(e) => setCompareBook(e.target.value)}
          className="px-3 py-2 border rounded"
        >
          {COMPARE_OPTIONS.map(o => (
            <option key={o.key} value={o.key}>{o.label}</option>
          ))}
        </select>
        
        <select 
          value={minEdge} 
          onChange={(e) => setMinEdge(parseFloat(e.target.value))}
          className="px-3 py-2 border rounded"
        >
          <option value={0}>All Edges</option>
          <option value={0.01}>Edge ≥ 0.01</option>
          <option value={0.02}>Edge ≥ 0.02</option>
          <option value={0.05}>Edge ≥ 0.05</option>
        </select>
      </div>
      
      {/* Results Count */}
      {data && (
        <div className="text-sm text-gray-500">
          Found {data.count} opportunities
        </div>
      )}
      
      {/* Table */}
      <table className="w-full border-collapse">
        <thead>
          <tr className="bg-gray-100">
            <th className="p-2 text-left">Game</th>
            <th className="p-2 text-left">Player</th>
            <th className="p-2 text-left">Line</th>
            <th className="p-2 text-left">Best Book</th>
            <th className="p-2 text-left">Best Price</th>
            <th className="p-2 text-left">Pinnacle</th>
            <th className="p-2 text-left">Edge</th>
            <th className="p-2 text-left">All Books</th>
          </tr>
        </thead>
        <tbody>
          {data?.edges?.map((edge, i) => (
            <EdgeRow key={i} edge={edge} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function EdgeRow({ edge }: { edge: EdgeResult }) {
  const [expanded, setExpanded] = useState(false);
  
  const edgeColor = edge.edge_vs_pinnacle > 0.03 
    ? 'text-green-600' 
    : edge.edge_vs_pinnacle > 0 
      ? 'text-green-500' 
      : 'text-gray-500';
  
  return (
    <>
      <tr className="border-b hover:bg-gray-50">
        <td className="p-2">
          <div className="text-sm font-medium">
            {edge.away_team} @ {edge.home_team}
          </div>
          <div className="text-xs text-gray-500">
            {new Date(edge.commence_time).toLocaleTimeString()}
            {edge.is_live && <span className="ml-2 text-red-500">LIVE</span>}
          </div>
        </td>
        
        <td className="p-2 font-medium">{edge.player}</td>
        
        <td className="p-2">
          <span className="capitalize">{edge.side}</span> {edge.line}
        </td>
        
        <td className="p-2">
          <a 
            href={edge.best_link} 
            target="_blank" 
            className="text-blue-600 hover:underline capitalize"
          >
            {edge.best_book}
          </a>
        </td>
        
        <td className="p-2 font-bold">{edge.best_price}</td>
        
        <td className="p-2 text-gray-600">
          {edge.pinnacle_price || '-'}
        </td>
        
        <td className={`p-2 font-bold ${edgeColor}`}>
          {edge.edge_vs_pinnacle 
            ? `+${edge.edge_vs_pinnacle.toFixed(3)} (${edge.edge_vs_pinnacle_pct?.toFixed(1)}%)`
            : `+${edge.edge_vs_average.toFixed(3)}`
          }
        </td>
        
        <td className="p-2">
          <button 
            onClick={() => setExpanded(!expanded)}
            className="text-blue-600 hover:underline text-sm"
          >
            {expanded ? 'Hide' : `${edge.all_books.length} books`}
          </button>
        </td>
      </tr>
      
      {expanded && (
        <tr className="bg-gray-50">
          <td colSpan={8} className="p-4">
            <div className="flex flex-wrap gap-2">
              {edge.all_books.map((book) => (
                <a
                  key={book.book}
                  href={book.link}
                  target="_blank"
                  className={`px-3 py-1 rounded text-sm ${
                    book.book === edge.best_book 
                      ? 'bg-green-100 text-green-800 font-bold' 
                      : 'bg-gray-100 text-gray-700'
                  }`}
                >
                  {book.book}: {book.price}
                </a>
              ))}
            </div>
          </td>
        </tr>
      )}
    </>
  );
}
```

---

## Comparison Filters (Edge Calculation Methods)

The Edge Finder supports multiple ways to calculate "fair value" and edge:

### 1. vs Pinnacle (Default - Free)
Compare best available odds to Pinnacle's line. Pinnacle is considered the sharpest book.

```typescript
// ?compare=pinnacle (default)
const pinnacle = bookPrices.find(b => b.book === 'pinnacle');
const edge = best.decimal - pinnacle.decimal;
const edgePct = ((best.decimal / pinnacle.decimal) - 1) * 100;
```

**Example:**
- Best: BetRivers `-105` (1.952)
- Pinnacle: `-112` (1.893)
- Edge: `+0.059` (+3.1%)

### 2. vs Circa
Same as Pinnacle but using Circa as the sharp reference.

```typescript
// ?compare=circa
const circa = bookPrices.find(b => b.book === 'circa');
const edge = best.decimal - circa.decimal;
```

### 3. vs Average
Compare best odds to the market average across all books.

```typescript
// ?compare=average
const avgDecimal = bookPrices.reduce((sum, b) => sum + b.decimal, 0) / bookPrices.length;
const edge = best.decimal - avgDecimal;
const edgePct = ((best.decimal / avgDecimal) - 1) * 100;
```

**Example:**
- Best: BetRivers `-105` (1.952)
- Average: (1.952 + 1.893 + 1.869 + 1.833) / 4 = 1.887
- Edge: `+0.065` (+3.4%)

### 4. vs Next Best
Compare best odds to the second-best available.

```typescript
// ?compare=next_best
const sorted = bookPrices.sort((a, b) => b.decimal - a.decimal);
const best = sorted[0];
const nextBest = sorted[1];
const edge = best.decimal - nextBest.decimal;
```

**Example:**
- Best: BetRivers `-105` (1.952)
- Next Best: Pinnacle `-112` (1.893)
- Edge: `+0.059`

### 5. vs Sharp Blend (Pinnacle + Circa)
Average of Pinnacle and Circa for a more stable sharp reference.

```typescript
// ?compare=sharp_blend
const pinnacle = bookPrices.find(b => b.book === 'pinnacle');
const circa = bookPrices.find(b => b.book === 'circa');

let sharpValue: number;
if (pinnacle && circa) {
  sharpValue = (pinnacle.decimal + circa.decimal) / 2;
} else {
  sharpValue = pinnacle?.decimal || circa?.decimal || avgDecimal;
}

const edge = best.decimal - sharpValue;
```

---

## Filter Query Parameters

| Parameter | Type | Default | Options |
|-----------|------|---------|---------|
| `market` | string | `player_points` | Any market key |
| `compare` | string | `pinnacle` | `pinnacle`, `circa`, `average`, `next_best`, `sharp_blend` |
| `min_edge` | number | `0` | Minimum edge to include (e.g., `0.02`) |
| `min_edge_pct` | number | `0` | Minimum edge % (e.g., `2` for 2%) |
| `limit` | number | `50` | Max results |
| `sort` | string | `edge` | `edge`, `edge_pct`, `line` |
| `books` | string | all | Comma-separated list of books to compare |

### Example Requests

```bash
# Best edges vs Pinnacle for points
GET /api/edges/nba?market=player_points&compare=pinnacle

# Edges vs market average, minimum 2%
GET /api/edges/nba?compare=average&min_edge_pct=2

# Only compare against specific books
GET /api/edges/nba?books=pinnacle,circa,fanduel,draftkings

# Rebounds market, sharp blend comparison
GET /api/edges/nba?market=player_rebounds&compare=sharp_blend
```

---

## Custom Weighted Edge (Premium Feature)

Premium users can create their own "fair value" calculation by weighting multiple sharp books.

### How It Works

Instead of comparing to a single book, the user sets weights for multiple books:

```
Fair Value = (Pinnacle × 60%) + (Circa × 40%)
Edge = Best Available - Fair Value
```

### User Interface

```tsx
function CustomWeightEditor({ weights, onChange }) {
  const sharpBooks = ['pinnacle', 'circa', 'betcris', 'bookmaker'];
  
  return (
    <div className="space-y-2">
      <h3>Custom Sharp Blend</h3>
      {sharpBooks.map(book => (
        <div key={book} className="flex items-center gap-2">
          <label className="w-24 capitalize">{book}</label>
          <input
            type="range"
            min="0"
            max="100"
            value={(weights[book] || 0) * 100}
            onChange={(e) => onChange({
              ...weights,
              [book]: parseInt(e.target.value) / 100
            })}
            className="flex-1"
          />
          <span className="w-12 text-right">
            {((weights[book] || 0) * 100).toFixed(0)}%
          </span>
        </div>
      ))}
      <div className="text-sm text-gray-500">
        Total: {(Object.values(weights).reduce((a, b) => a + b, 0) * 100).toFixed(0)}%
      </div>
    </div>
  );
}
```

### API Endpoint

```typescript
// POST /api/edges/custom
// Body: { 
//   sport: "nba",
//   market: "player_points",
//   weights: { pinnacle: 0.6, circa: 0.4 },
//   min_edge: 0.02
// }

export async function POST(request: Request) {
  const body = await request.json();
  const { sport, market, weights, min_edge = 0 } = body;
  
  // Validate weights sum to ~1.0
  const totalWeight = Object.values(weights).reduce((a: number, b: number) => a + b, 0);
  if (totalWeight < 0.9 || totalWeight > 1.1) {
    return Response.json({ error: 'Weights must sum to approximately 100%' }, { status: 400 });
  }
  
  const eventIds = await redis.smembers(`active_events:${sport}`);
  const edges = [];
  
  for (const eventId of eventIds) {
    const oddsKeys = await redis.keys(`odds:${sport}:${eventId}:${market}:*`);
    const oddsData = await redis.mget<string[]>(...oddsKeys);
    
    // Build book selections map
    const bookSelections: Record<string, Record<string, any>> = {};
    oddsKeys.forEach((key, i) => {
      const book = key.split(':').pop()!;
      if (oddsData[i]) {
        bookSelections[book] = JSON.parse(oddsData[i]);
      }
    });
    
    // Get all unique selections
    const allSelections = new Set<string>();
    Object.values(bookSelections).forEach(selections => {
      Object.keys(selections).forEach(k => allSelections.add(k));
    });
    
    // Calculate custom edge for each selection
    for (const selectionKey of allSelections) {
      const bookPrices: Array<{ book: string; decimal: number; selection: any }> = [];
      
      for (const [book, selections] of Object.entries(bookSelections)) {
        const sel = selections[selectionKey];
        if (sel && !sel.locked) {
          bookPrices.push({ book, decimal: sel.price_decimal, selection: sel });
        }
      }
      
      if (bookPrices.length < 2) continue;
      
      // Sort by best price
      bookPrices.sort((a, b) => b.decimal - a.decimal);
      const best = bookPrices[0];
      
      // Calculate weighted fair value
      let weightedSum = 0;
      let appliedWeight = 0;
      
      for (const [book, weight] of Object.entries(weights)) {
        const bookData = bookPrices.find(b => b.book === book);
        if (bookData) {
          weightedSum += bookData.decimal * (weight as number);
          appliedWeight += weight as number;
        }
      }
      
      // If we couldn't find any of the weighted books, skip
      if (appliedWeight === 0) continue;
      
      // Normalize if not all weighted books available
      const fairValue = weightedSum / appliedWeight;
      const edge = best.decimal - fairValue;
      const edgePct = ((best.decimal / fairValue) - 1) * 100;
      
      if (edge < min_edge) continue;
      
      const [player, side, lineStr] = selectionKey.split('|');
      
      edges.push({
        event_id: eventId,
        player: best.selection.player,
        line: parseFloat(lineStr),
        side,
        best_book: best.book,
        best_price: best.selection.price,
        best_decimal: best.decimal,
        fair_value: fairValue.toFixed(4),
        edge: edge.toFixed(4),
        edge_pct: edgePct.toFixed(2),
        weights_applied: appliedWeight.toFixed(2),
      });
    }
  }
  
  // Sort by edge descending
  edges.sort((a, b) => parseFloat(b.edge) - parseFloat(a.edge));
  
  return Response.json({
    edges,
    count: edges.length,
    weights_used: weights,
  });
}
```

### Preset Weight Configurations

Offer users some presets:

```typescript
const WEIGHT_PRESETS = {
  pinnacle_only: { pinnacle: 1.0 },
  circa_only: { circa: 1.0 },
  sharp_blend: { pinnacle: 0.5, circa: 0.5 },
  pinnacle_heavy: { pinnacle: 0.7, circa: 0.3 },
  three_sharp: { pinnacle: 0.4, circa: 0.4, betcris: 0.2 },
};

// Usage in UI
<select onChange={(e) => setWeights(WEIGHT_PRESETS[e.target.value])}>
  <option value="pinnacle_only">Pinnacle Only</option>
  <option value="sharp_blend">Sharp Blend (50/50)</option>
  <option value="pinnacle_heavy">Pinnacle Heavy (70/30)</option>
  <option value="three_sharp">Three Sharp Books</option>
  <option value="custom">Custom...</option>
</select>
```

### Storing User Preferences

```typescript
// Save to user profile or localStorage
interface UserEdgePreferences {
  default_compare: 'pinnacle' | 'circa' | 'average' | 'custom';
  custom_weights?: Record<string, number>;
  min_edge: number;
  favorite_markets: string[];
}
```

---

## Performance Tips

1. **Use `active_events:nba`** for fast event lookup (SET, O(1) membership check)

2. **Parallel fetches** for multiple events:
   ```typescript
   const allOdds = await Promise.all(
     eventIds.map(id => redis.keys(`odds:nba:${id}:${market}:*`))
   );
   ```

3. **Cache at API level** with short TTL:
   ```typescript
   // In API route
   return Response.json(data, {
     headers: {
       'Cache-Control': 'public, s-maxage=10, stale-while-revalidate=30',
     },
   });
   ```

4. **Use SWR/React Query** for client-side caching and background refresh

---

## Testing

### 1. Check Active Events
```bash
redis-cli SMEMBERS active_events:nba
# Returns: ["event1", "event2", ...]
```

### 2. Get Event Details
```bash
redis-cli GET events:nba:EVENT_ID_HERE
```

### 3. Get All Books for a Market
```bash
redis-cli KEYS "odds:nba:EVENT_ID:player_points:*"
```

### 4. Get Specific Book Data
```bash
redis-cli GET "odds:nba:EVENT_ID:player_points:pinnacle"
```

---

## Ready Checklist

- [ ] Deploy updated SSE consumer with `active_events:nba`
- [ ] Create `/api/edges/[sport]/route.ts`
- [ ] Copy `types.ts` to frontend
- [ ] Build EdgeFinder component
- [ ] Add market/filter selectors
- [ ] Test with live data

