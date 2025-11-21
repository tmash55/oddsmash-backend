# Hit Rate Data Source Analysis

## Question
Should we use `hitrate:nba:v2` (consolidated) or `odds:nba:{event_id}:{market}:{book}` (granular) keys for hit rate calculation?

---

## Current System (Using `hitrate:nba:v2`)

### Structure
```
Key: hitrate:nba:v2
Type: HASH
Fields: {stable_key: json_data}

Example:
HGET hitrate:nba:v2 "abc123def456..."
{
  "eid": "event-uuid",
  "ent": "giannis_antetokounmpo",
  "mkt": "player_points",
  "primary_ln": 14.5,           ← SSE consumer picks this
  "player": "Giannis Antetokounmpo",
  "team": "MIL",
  "live": false,
  "best": {
    "o": {"bk": "fanduel", "price": "-1500"},  ← BAD ODDS
    "u": {"bk": "fanduel", "price": "+800"}
  },
  "lines": [
    {
      "ln": 14.5,
      "books": {
        "fanduel": {"over": "-1500", "under": "+800"},
        "bet365": {"over": "-110", "under": "-110"}
      },
      "best": {...}
    },
    {
      "ln": 30.5,
      "books": {
        "fanduel": {"over": "-110", "under": "-110"},
        "draftkings": {"over": "-108", "under": "-112"}
      },
      "best": {...}
    }
  ]
}
```

### How SSE Consumer Picks `primary_ln`
From `sse_consumer_nba.py` line 1028-1034:
```python
# Find best line for hitrate (closest to -110 on both sides)
if best_over_price is not None and best_under_price is not None:
    balance = abs(best_over_price + 110) + abs(best_under_price + 110)
    if balance < best_balance_score:
        best_balance_score = balance
        best_primary_line = line_val
```

**Issue:** This picks the line with the BEST PRICE BALANCE, not necessarily the main line!
- If 14.5 has perfect -110/-110 odds but is an alternate
- And 30.5 has -150/+130 odds but is the main line
- It will pick 14.5! ❌

---

## Alternative System (Using Granular Keys)

### Structure
```
Key: odds:nba:{event_id}:player_points:fanduel
Type: STRING (JSON)
Value: {
  "giannis_antetokounmpo|over|30.5": {
    "odd_id": "123456",
    "player": "Giannis Antetokounmpo",
    "player_id": "uuid",
    "team": "MIL",
    "side": "over",
    "line": 30.5,
    "price": "-110",
    "price_decimal": 1.91,
    "main": true,              ← EXPLICIT MAIN FLAG
    "link": "https://...",
    "mobile_link": "https://...",
    "updated": "2026-01-19T..."
  },
  "giannis_antetokounmpo|over|14.5": {
    ...
    "line": 14.5,
    "price": "-1500",
    "main": false,             ← ALTERNATE LINE
    ...
  },
  "giannis_antetokounmpo|over|25.5": {
    ...
    "line": 25.5,
    "price": "-120",
    "main": false,
    ...
  }
}
```

### Hit Rate Script Logic (Proposed)
```python
def fetch_lines_from_granular_keys(redis_client, events, market):
    """
    Fetch lines directly from granular odds keys.
    
    Priority:
    1. FanDuel main=true
    2. DraftKings main=true
    3. Hard Rock main=true
    4. ... (book priority hierarchy)
    5. Fallback to last known line
    """
    lines = []
    
    for event_id in events:
        # Try each book in priority order
        for book in ["fanduel", "draftkings", "hard-rock", "fanatics", "bet365"]:
            key = f"odds:nba:{event_id}:{market}:{book}"
            data = redis_client.get(key)
            
            if data:
                selections = json.loads(data)
                
                # Find all main=true lines for this book
                for sel_key, sel_data in selections.items():
                    if sel_data.get("main") == True:
                        lines.append({
                            "player": sel_data["player"],
                            "line": sel_data["line"],
                            "side": sel_data["side"],
                            "price": sel_data["price"],
                            "source_book": book,
                            "event_id": event_id,
                            "main": True
                        })
                
                # Once we find data from a preferred book, stop searching
                if lines:
                    break
    
    return lines
```

---

## Comparison

### 1. **Accuracy**

| Aspect | hitrate:nba:v2 | Granular Keys |
|--------|----------------|---------------|
| Line selection | Picks "best balanced" line (can be wrong) | Picks explicit `main=true` line |
| Odds quality | Can get juiced alternate lines | Gets actual main line odds |
| Data freshness | Same | Same |
| Book control | Limited (SSE consumer decides) | Full control (we choose book) |

**Winner:** ✅ **Granular Keys** - Direct access to `main=true` flag

---

### 2. **Redis Usage**

#### Typical NBA Slate (12 games)
- ~240 players (20 per team × 24 teams)
- 8 markets (points, rebounds, assists, 3PM, PRA, PA, PR, RA)
- 5 books (fanduel, draftkings, hard-rock, fanatics, bet365)

#### Current System (hitrate:nba:v2)
```
Keys: 1 HASH key (hitrate:nba:v2)
Operations: 1 HGETALL (fetches all ~1,920 player props)
Data size: ~1,920 entries × ~1KB each = ~2MB
```

#### Granular System
```
Keys: 12 events × 8 markets × 5 books = 480 keys
Operations: 12 events × 8 markets = 96 GETs (try FanDuel first)
            If FanDuel missing: +96 GETs for DraftKings
            Worst case: 480 GETs (try all books)
Data size: Similar per-selection, but need to filter main=true
```

**Winner:** ✅ **hitrate:nba:v2** - Much fewer Redis operations (1 vs 96-480)

---

### 3. **Memory Efficiency**

#### Current System
- Stores **BOTH** granular keys AND hitrate key (duplicate data)
- Granular: 480 keys × ~50KB each = ~24MB
- Hitrate: 1 key × ~2MB = ~2MB
- **Total: ~26MB**

#### Granular Only
- Stores only granular keys (no duplication)
- **Total: ~24MB**

**Winner:** ✅ **Granular Keys** - Saves ~2MB by removing hitrate key

---

### 4. **Complexity**

#### Current System
```python
# Simple: One HGETALL
all_hitrate = redis_client.hgetall("hitrate:nba:v2")
for stable_key, data in all_hitrate.items():
    # Already aggregated by player
    line = select_line_by_book_priority(data)
```

#### Granular System
```python
# Complex: Multiple GETs, filtering
events = get_all_event_ids()  # Need to fetch from active_events:nba
for event_id in events:
    for market in MARKETS:
        for book in BOOK_PRIORITY:
            key = f"odds:nba:{event_id}:{market}:{book}"
            data = redis_client.get(key)
            if data:
                # Parse JSON, filter main=true, aggregate by player
                ...
                break  # Found data for this book
```

**Winner:** ✅ **hitrate:nba:v2** - Much simpler code

---

### 5. **Cost Analysis**

#### Upstash Redis Pricing (Pay-per-request)
- Read: $0.00002 per command
- Write: $0.00004 per command

#### Current System (hitrate:nba:v2)
```
Hit rate script runs: 1x per hour (24x/day)
Redis reads per run: 1 HGETALL

Daily cost: 24 × $0.00002 = $0.00048/day = $0.35/month
```

#### Granular System
```
Hit rate script runs: 1x per hour (24x/day)
Redis reads per run: ~96 GETs (assuming FanDuel has 80% coverage)
                     + ~20 GETs for DraftKings fallback
                     = ~116 GETs

Daily cost: 24 × 116 × $0.00002 = $0.056/day = $1.68/month
```

**Winner:** ✅ **hitrate:nba:v2** - 5x cheaper ($0.35 vs $1.68/month)

---

### 6. **Frontend Impact**

#### Does Frontend Need `odds_selection_id`?

**Current Usage:**
```javascript
// api_alternate_lines.py uses it to fetch alternate lines
const selectionId = profile.odds_selection_id;  // stable_key
const hitrate = await redis.hget('hitrate:nba:v2', selectionId);
// Returns: { primary_ln, lines: [...all lines...], best: {...} }
```

**If We Remove hitrate:nba:v2:**
```javascript
// Frontend would need to fetch from granular keys instead
const eventId = profile.event_id;
const market = profile.market;

// Fetch all available books for this event/market
const books = ['fanduel', 'draftkings', 'hard-rock', 'fanatics', 'bet365'];
const allLines = [];

for (const book of books) {
  const key = `odds:nba:${eventId}:${market}:${book}`;
  const data = await redis.get(key);
  if (data) {
    const selections = JSON.parse(data);
    // Filter for this player, extract all lines
    allLines.push(...extractPlayerLines(selections, playerName));
  }
}
```

**Impact:** ❌ Frontend would need to make multiple Redis calls or we'd need a new API endpoint

---

## Issue with Giannis Example

### Why is Giannis showing 14.5 with -1500 odds?

The SSE consumer's line selection picks the "best balanced" line (closest to -110/-110), not the main line:

```python
# sse_consumer_nba.py line 1028-1034
for line_val, books_data in sorted(lines_data.items()):
    if best_over_price is not None and best_under_price is not None:
        balance = abs(best_over_price + 110) + abs(best_under_price + 110)
        if balance < best_balance_score:
            best_balance_score = balance
            best_primary_line = line_val  # ← Picks balanced line, not main!
```

If Giannis has:
- 14.5 with -110/-110 odds (perfect balance, but alternate)
- 30.5 with -150/+130 odds (unbalanced, but MAIN)

The algorithm picks 14.5 because it's more balanced! ❌

---

## Solutions

### Option A: Fix hitrate:nba:v2 Selection Logic ✅ RECOMMENDED
Keep using `hitrate:nba:v2` but fix the line selection in SSE consumer:

```python
# sse_consumer_nba.py - New logic
def _build_hitrate_record(...):
    # FIRST: Try to find any main=true line
    main_line = None
    for line_val, books_data in sorted(lines_data.items()):
        for book, sides in books_data.items():
            # Check if this book has main=true for this line
            # (Need to pass main flag through hitrate_data)
            if is_main_line(line_val, book):
                main_line = line_val
                break
        if main_line:
            break
    
    # SECOND: If no main line, fall back to best balanced
    if main_line is None:
        # Existing balance logic
        ...
    
    return {
        "primary_ln": main_line or best_balanced_line,
        ...
    }
```

**Pro:** Simple fix, keeps existing architecture
**Con:** SSE consumer needs to track main flag in hitrate data

---

### Option B: Use Granular Keys for Hit Rate Script
Switch hit rate script to read from `odds:nba:*` keys directly:

**Pro:** 
- Guaranteed accurate main lines
- Full control over book priority
- Simpler SSE consumer (no hitrate key needed)

**Con:**
- 5x more expensive in Redis costs
- More complex hit rate script
- Need to update frontend alternate lines API
- More Redis operations (96-480 vs 1)

---

### Option C: Hybrid Approach ⚠️ COMPLEX
Keep `hitrate:nba:v2` for frontend but use granular keys for hit rate calculation:

**Pro:** 
- Accurate hit rates
- Frontend unchanged

**Con:**
- Most complex
- Still paying for both sets of keys

---

## Recommendation

### ✅ **Option A: Fix hitrate:nba:v2 Selection Logic**

**Reasons:**
1. **Cost:** $0.35/month vs $1.68/month (5x savings)
2. **Performance:** 1 Redis operation vs 96-480
3. **Simplicity:** Simple fix to existing system
4. **Frontend:** No changes needed
5. **Memory:** Only ~2MB overhead for hitrate key

**Implementation:**
1. Update SSE consumer to track main flag in hitrate data
2. Update line selection to prefer main=true lines
3. Keep book priority hierarchy in hit rate script as fallback

**Fix the root cause (SSE consumer) rather than working around it (hit rate script).**

---

## Next Steps

**If going with Option A:**
1. Update `update_hitrate_data()` to pass main flag
2. Update `_build_hitrate_record()` to prefer main lines
3. Test with Giannis example
4. No hit rate script changes needed

**If going with Option B:**
1. Rewrite `fetch_primary_lines_from_redis()` to use granular keys
2. Remove hitrate key from SSE consumer
3. Update frontend alternate lines API
4. Accept 5x cost increase
