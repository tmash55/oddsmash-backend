# Hit Rate Book Priority System

## Overview

The hit rate calculation now uses a **book priority hierarchy** to select which line to use for hit rate calculations. This ensures consistency and prioritizes the most reliable sportsbooks.

## Book Priority (in order)

1. **FanDuel** - Primary source
2. **DraftKings** - First fallback
3. **Hard Rock** - Second fallback
4. **Fanatics** - Third fallback
5. **Bet365** - Fourth fallback
6. **Last Known Line** - If none of the above books have data, use the line from the previous calculation
7. **Primary Line Fallback** - Use the SSE consumer's "best balanced" line (closest to -110 both sides)
8. **First Available** - Use whatever line is available

## How It Works

### 1. Data Source
The hit rate script reads from `hitrate:nba:v2` (Redis key) which contains:
```json
{
  "eid": "event-uuid",
  "ent": "player-name",
  "mkt": "player_points",
  "primary_ln": 25.5,
  "lines": [
    {
      "ln": 24.5,
      "books": {
        "fanduel": {"over": "+100", "under": "-120"},
        "draftkings": {"over": "+105", "under": "-125"}
      },
      "best": {"over": {...}, "under": {...}}
    },
    {
      "ln": 25.5,
      "books": {
        "bet365": {"over": "-110", "under": "-110"},
        "hard-rock": {"over": "-108", "under": "-112"}
      },
      "best": {"over": {...}, "under": {...}}
    }
  ]
}
```

### 2. Line Selection Logic

```python
def select_line_by_book_priority(hitrate_data, last_known_line):
    lines_array = hitrate_data["lines"]
    
    # Try each preferred book in priority order
    for preferred_book in ["fanduel", "draftkings", "hard-rock", "fanatics", "bet365"]:
        for line_entry in lines_array:
            if preferred_book in line_entry["books"]:
                return line_entry["ln"], preferred_book
    
    # Fallback to last known line from database
    if last_known_line:
        return last_known_line, "last_known"
    
    # Final fallbacks...
```

### 3. Example Scenarios

#### Scenario A: FanDuel has a line
```
Lines available: 24.5 (DK, BetMGM), 25.5 (FanDuel, Bet365)
Selected: 25.5 from FanDuel
```

#### Scenario B: FanDuel not available, DK is
```
Lines available: 24.5 (DK, BetMGM), 25.5 (Bet365, Hard Rock)
Selected: 24.5 from DraftKings
```

#### Scenario C: No preferred books, use last known
```
Lines available: 24.5 (BetMGM, Caesars), 25.5 (ESPN Bet)
Last known line: 25.5
Selected: 25.5 from last_known
```

## Benefits

1. **Consistency**: Always use the same book when available, reducing line variance
2. **Sharp Lines**: FanDuel and DraftKings are known for sharp, accurate lines
3. **Continuity**: When preferred books don't have data, we use the last known line instead of switching to a random sportsbook
4. **Tracking**: The `source_book` field in profiles tracks which source was used

## Database Schema

The `nba_hit_rate_profiles` table stores:
- `line`: The selected line value
- `odds_selection_id`: Stable key (SHA1 hash of event|player|market) - always populated
- `source_book`: Which book/source provided the line (e.g., "fanduel", "draftkings", "last_known")
- `has_live_odds`: Boolean indicating if we have current odds (false when using fallback line)
- `over_price`: American odds for over (null if using last_known and line not in Redis)
- `under_price`: American odds for under (null if using last_known and line not in Redis)

### Frontend Detection of Stale Odds

The frontend can check `has_live_odds` to determine if odds are current:

```javascript
// Example: Filter out profiles with stale odds
const profiles = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('has_live_odds', true)  // Only profiles with fresh odds

// Example: Show warning for stale odds
if (!profile.has_live_odds) {
  showWarning("Using last known line - odds not currently available")
}

// Example: Check source book
if (profile.source_book === 'last_known') {
  // This profile is using a fallback line from previous calculation
  // over_price and under_price will likely be null
}
```

### Field Values

**`source_book` values:**
- `"fanduel"` - Line from FanDuel
- `"draftkings"` - Line from DraftKings
- `"hard-rock"` - Line from Hard Rock
- `"fanatics"` - Line from Fanatics
- `"bet365"` - Line from Bet365
- `"last_known"` - Using line from previous calculation (no current odds)
- `"primary_fallback"` - Using SSE consumer's best balanced line
- `"first_line(...)"` - Using first available line with list of books

**`has_live_odds` values:**
- `true` - Fresh odds from Redis (source_book is a real sportsbook)
- `false` - Using fallback (source_book is "last_known", "primary_fallback", or "none")

## Monitoring

The script logs source statistics:
```
📊 Lines by source:
  - fanduel: 1,245 (65.3%)
  - draftkings: 412 (21.6%)
  - last_known: 156 (8.2%)
  - hard-rock: 78 (4.1%)
  - bet365: 15 (0.8%)
```

## Future Enhancements

1. **Store Source Book**: Add `source_book` column to track which book was used historically
2. **Book Availability Alerts**: Alert if FanDuel/DK availability drops below threshold
3. **Sport-Specific Priority**: Different book priorities for different sports
4. **Line Movement Tracking**: Compare selected line to previous line to track movement

## Migration Notes

### Before (Old System)
- Used `primary_ln` from SSE consumer (best balanced line by book coverage)
- Read from `props:nba:hitrate` (polling ingestor key)
- No consistency guarantee

### After (New System)
- Uses book priority hierarchy
- Reads from `hitrate:nba:v2` (SSE consumer key)
- Consistent book selection
- Fallback to last known line for continuity

## Frontend Implementation Examples

### Example 1: Display Warning for Stale Odds
```typescript
function OddsDisplay({ profile }) {
  const hasStaleOdds = !profile.has_live_odds;
  
  return (
    <div>
      {hasStaleOdds && (
        <div className="warning">
          ⚠️ Using last known line - fresh odds not available
        </div>
      )}
      
      <div>
        Line: {profile.line}
        {profile.over_price ? (
          <span>Over: {profile.over_price} / Under: {profile.under_price}</span>
        ) : (
          <span>Prices unavailable</span>
        )}
      </div>
      
      <div className="text-sm text-gray-500">
        Source: {profile.source_book}
      </div>
    </div>
  );
}
```

### Example 2: Filter Query for Fresh Odds Only
```sql
-- Get only profiles with current odds from preferred books
SELECT * FROM nba_hit_rate_profiles
WHERE has_live_odds = true
  AND source_book IN ('fanduel', 'draftkings', 'hard-rock')
  AND game_date = '2026-01-19'
ORDER BY last_5_pct DESC;
```

### Example 3: Fetch Live Odds from Redis for Stale Profiles
```javascript
// If profile has stale odds, try fetching fresh odds from Redis
async function enrichProfileWithLiveOdds(profile) {
  if (profile.has_live_odds) {
    return profile; // Already has fresh odds
  }
  
  // Try fetching from Redis hitrate key
  const liveOdds = await redis.hget(
    'hitrate:nba:v2',
    profile.odds_selection_id
  );
  
  if (liveOdds) {
    const oddsData = JSON.parse(liveOdds);
    // Update profile with fresh odds
    return {
      ...profile,
      line: oddsData.primary_ln,
      has_live_odds: true,
      source_book: 'redis_realtime'
    };
  }
  
  return profile; // Still no odds available
}
```

### Example 4: Analytics Query
```sql
-- See breakdown of odds sources
SELECT 
  source_book,
  has_live_odds,
  COUNT(*) as count,
  ROUND(AVG(book_count), 1) as avg_books
FROM nba_hit_rate_profiles
WHERE game_date = CURRENT_DATE
GROUP BY source_book, has_live_odds
ORDER BY count DESC;

-- Expected output:
-- source_book    | has_live_odds | count | avg_books
-- fanduel        | true          | 1245  | 8.2
-- draftkings     | true          | 412   | 7.8
-- last_known     | false         | 156   | 0.0
-- hard-rock      | true          | 78    | 6.5
```

## Files Modified

- `nba/calculate_hit_rates_optimized.py` - Main hit rate script (✅ UPDATED)
- `nba/calculate_hit_rates.py` - Legacy script (⚠️ DEPRECATED - use optimized version)
- `nba/migrations/add_odds_tracking_columns.sql` - Database migration (✅ NEW)

## Configuration

To change book priority, modify `BOOK_PRIORITY` in `calculate_hit_rates_optimized.py`:
```python
BOOK_PRIORITY = [
    "fanduel",
    "draftkings",
    "hard-rock",
    "fanatics",
    "bet365",
]
```
