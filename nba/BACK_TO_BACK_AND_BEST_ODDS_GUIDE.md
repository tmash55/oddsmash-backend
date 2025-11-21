# Back-to-Back & Best Odds Fields - Feature Guide

## Overview

Added two powerful filtering capabilities to `nba_hit_rate_profiles`:

1. **Back-to-Back Detection** - Identify players on fatigue risk (played yesterday)
2. **Best Odds Tracking** - Find which side (over/under) has better value

---

## New Database Fields

```sql
-- Back-to-back indicator
is_back_to_back        boolean DEFAULT false

-- Best odds tracking
best_bet_side          text     -- 'over' or 'under'
best_price             text     -- e.g., "+120", "-105"
best_price_decimal     numeric  -- For sorting (e.g., 2.20, 1.95)
```

---

## 1. Back-to-Back Detection (`is_back_to_back`)

### What It Does

Checks if a player has a game in `nba_player_box_scores` from the day before their next game.

```
Today: Nov 26
Player: LeBron James
Upcoming Game: Nov 27 vs Lakers

Query: Does LeBron have a box score from Nov 26?
  YES → is_back_to_back = true
  NO  → is_back_to_back = false
```

### Why It Matters

**Fatigue Impact:**
- Players on back-to-backs often have reduced:
  - Minutes played
  - Shooting efficiency
  - Overall energy/performance
  
**Back-to-Back + Travel = Worse:**
- Home → Away back-to-back = minimal impact
- Away → Away back-to-back (different cities) = maximum fatigue

### Use Cases

#### 1. Avoid Back-to-Backs (Conservative)
```typescript
// Only show well-rested players
.eq('is_back_to_back', false)
.gte('last_10_pct', 70)
```

#### 2. Target Back-to-Back Unders (Contrarian)
```typescript
// Find fatigued players for under bets
.eq('is_back_to_back', true)
.eq('best_bet_side', 'under')
.eq('home_away', 'A')  // Away game = even more fatigue
```

#### 3. Analyze Impact
```typescript
// Compare hit rates: rested vs back-to-back
const rested = await supabase
  .from('nba_hit_rate_profiles')
  .select('last_10_pct')
  .eq('player_id', 201939)
  .eq('is_back_to_back', false);

const backToBack = await supabase
  .from('nba_hit_rate_profiles')
  .select('last_10_pct')
  .eq('player_id', 201939)
  .eq('is_back_to_back', true);

// Calculate the difference
```

---

## 2. Best Odds Tracking

### What It Does

Compares `over_price` and `under_price` to determine which side has better value.

**Logic:**
```python
over_price = "-150"    # 1.67 decimal
under_price = "+130"   # 2.30 decimal

# Higher decimal = better odds
best_bet_side = 'under'
best_price = '+130'
best_price_decimal = 2.30
```

### Why It Matters

**Value Betting:**
- High hit rate alone doesn't mean profit
- Need to consider odds to find true +EV bets
- Sort by `best_price_decimal` to find best value

**Example:**
```
Prop A:
- Hit Rate: 75%
- Best Price: -200 (1.50 decimal)
- EV: -12.5% (bad bet!)

Prop B:
- Hit Rate: 65%
- Best Price: +150 (2.50 decimal)
- EV: +27.5% (great bet!)
```

### Use Cases

#### 1. Sort by Best Odds Value
```typescript
// Find highest value bets
.eq('line_quality', 'sharp')
.gte('last_10_pct', 65)
.order('best_price_decimal', { ascending: false })  // Best odds first
```

#### 2. Plus Money Only
```typescript
// Only show + odds (underdog pricing)
.gte('best_price_decimal', 2.0)  // At least even money (+100)
.gte('last_10_pct', 60)
```

#### 3. Filter by Preferred Side
```typescript
// Only show overs with good value
.eq('best_bet_side', 'over')
.gte('best_price_decimal', 1.90)  // At least -110ish
.gte('last_10_pct', 70)
```

---

## Combined Strategies

### Strategy 1: Value Plays on Rested Players

```typescript
// High hit rate + good odds + well-rested
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('line_quality', 'sharp')
  .eq('is_back_to_back', false)      // Well-rested
  .gte('last_10_pct', 70)             // High hit rate
  .gte('best_price_decimal', 1.95)    // Good odds (-105 or better)
  .order('best_price_decimal', { ascending: false });

// Result: Sharp, high-probability, +EV bets
```

### Strategy 2: Contrarian Back-to-Back Unders

```typescript
// Fade fatigued players on the road
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('is_back_to_back', true)
  .eq('home_away', 'A')               // Away game
  .eq('best_bet_side', 'under')       // Under has better odds
  .lte('last_10_pct', 45)             // Low over hit rate
  .gte('best_price_decimal', 1.90)    // Reasonable odds
  .order('best_price_decimal', { ascending: false });

// Result: Fatigued players likely to underperform
```

### Strategy 3: Prime Time Value

```typescript
// Prime time games with sharp lines and value
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('is_primetime', true)
  .eq('line_quality', 'sharp')
  .gte('last_10_pct', 65)
  .gte('best_price_decimal', 2.0)     // Plus money only
  .order('best_price_decimal', { ascending: false });

// Result: High-visibility games with profitable opportunities
```

---

## UI Recommendations

### 1. Visual Indicators

**Back-to-Back:**
```tsx
{isBackToBack && (
  <Badge color="orange" size="sm">
    ⚠️ B2B
  </Badge>
)}
```

**Best Bet Side:**
```tsx
<div className="flex items-center gap-2">
  <Badge color={bestSide === 'over' ? 'green' : 'blue'}>
    {bestSide.toUpperCase()}
  </Badge>
  <span className={isPlusMoney ? 'text-green-600 font-bold' : ''}>
    {bestPrice}
  </span>
</div>
```

### 2. Filters

Add these to your filter UI:
- **Back-to-Back Toggle:** Include All | Exclude B2B | Only B2B
- **Best Bet Side:** Any | Over Only | Under Only
- **Min Odds Value:** Slider for `best_price_decimal` (1.5 to 3.0)
- **Sort By:** Hit Rate | Odds Value | Combined Score

### 3. Table Columns

Recommended columns:
```
Player | Market | Line | L10% | Best Bet | Quality | Context
                              (side+price) (sharp/soft) (H/A, B2B, TV)
```

---

## Backend Implementation

### Back-to-Back Check

```python
def check_back_to_back(
    sb_client: Client,
    player_id: int,
    upcoming_game_date: str
) -> bool:
    """Check if player played yesterday."""
    yesterday = (datetime.fromisoformat(upcoming_game_date).date() - timedelta(days=1)).isoformat()
    
    response = sb_client.table("nba_player_box_scores") \
        .select("game_id") \
        .eq("player_id", player_id) \
        .eq("game_date", yesterday) \
        .limit(1) \
        .execute()
    
    return len(response.data) > 0
```

### Best Odds Calculation

```python
def determine_best_bet_side(
    over_price: str,
    under_price: str
) -> tuple[str, str, float]:
    """Determine which side has better odds."""
    over_decimal = american_odds_to_decimal(over_price)
    under_decimal = american_odds_to_decimal(under_price)
    
    # Higher decimal = better odds
    if over_decimal >= under_decimal:
        return 'over', over_price, over_decimal
    else:
        return 'under', under_price, under_decimal
```

---

## Deployment Checklist

### 1. Database Migration
```bash
psql < nba/add_back_to_back_and_best_odds.sql
```

Verify:
```sql
SELECT column_name, data_type 
FROM information_schema.columns 
WHERE table_name = 'nba_hit_rate_profiles'
  AND column_name IN ('is_back_to_back', 'best_bet_side', 'best_price', 'best_price_decimal');
```

### 2. Deploy Updated Script
```bash
scp nba/calculate_hit_rates.py root@vps:/opt/oddsmash/ingestors/
```

### 3. Run Calculator
```bash
PYTHONPATH=/opt/oddsmash /opt/oddsmash/.venv/bin/python \
  /opt/oddsmash/ingestors/calculate_hit_rates.py
```

### 4. Verify Data
```sql
-- Check distribution
SELECT 
  is_back_to_back,
  COUNT(*) as count,
  AVG(last_10_pct) as avg_hit_rate
FROM nba_hit_rate_profiles
GROUP BY is_back_to_back;

-- Check best bet sides
SELECT 
  best_bet_side,
  COUNT(*) as count,
  AVG(best_price_decimal) as avg_decimal
FROM nba_hit_rate_profiles
GROUP BY best_bet_side;

-- Find plus money opportunities
SELECT 
  player_id,
  market,
  line,
  best_bet_side,
  best_price,
  last_10_pct
FROM nba_hit_rate_profiles
WHERE best_price_decimal >= 2.0  -- Plus money
  AND last_10_pct >= 65
ORDER BY best_price_decimal DESC
LIMIT 10;
```

---

## Performance Considerations

### Indexes Created

```sql
-- Fast filtering by back-to-back
CREATE INDEX idx_hit_rate_back_to_back 
ON nba_hit_rate_profiles (is_back_to_back) 
WHERE is_back_to_back = true;

-- Fast sorting by odds value
CREATE INDEX idx_hit_rate_best_price 
ON nba_hit_rate_profiles (best_price_decimal) 
WHERE best_price_decimal IS NOT NULL;

-- Fast filtering by bet side
CREATE INDEX idx_hit_rate_best_side 
ON nba_hit_rate_profiles (best_bet_side);
```

### Query Performance

**Before (without indexes):**
```sql
-- Slow: Full table scan
SELECT * FROM nba_hit_rate_profiles 
WHERE is_back_to_back = true;
-- ~500ms for 10,000 rows
```

**After (with indexes):**
```sql
-- Fast: Index scan
SELECT * FROM nba_hit_rate_profiles 
WHERE is_back_to_back = true;
-- ~10ms for 10,000 rows
```

---

## Analytics Opportunities

### 1. Back-to-Back Impact Study

```sql
-- Compare hit rates: rested vs back-to-back
SELECT 
  is_back_to_back,
  COUNT(*) as samples,
  AVG(last_10_pct) as avg_hit_rate,
  AVG(season_avg) as avg_stat_value
FROM nba_hit_rate_profiles
WHERE market = 'player_points'
GROUP BY is_back_to_back;
```

### 2. Odds Value Distribution

```sql
-- Find the sweet spot (high hit rate + good odds)
SELECT 
  CASE 
    WHEN last_10_pct >= 70 THEN '70%+'
    WHEN last_10_pct >= 60 THEN '60-70%'
    ELSE '<60%'
  END as hit_rate_bucket,
  CASE 
    WHEN best_price_decimal >= 2.0 THEN 'Plus Money'
    WHEN best_price_decimal >= 1.9 THEN 'Near Even'
    ELSE 'Minus Money'
  END as odds_bucket,
  COUNT(*) as count
FROM nba_hit_rate_profiles
GROUP BY 1, 2
ORDER BY 1, 2;
```

### 3. Player-Specific Patterns

```sql
-- Does LeBron perform worse on back-to-backs?
SELECT 
  is_back_to_back,
  AVG(last_10_pct) as avg_hit_rate,
  AVG(season_avg) as avg_points
FROM nba_hit_rate_profiles
WHERE player_id = 2544  -- LeBron
  AND market = 'player_points'
GROUP BY is_back_to_back;
```

---

## Next Steps

1. **Run migration** - Add the 4 new columns
2. **Deploy calculator** - Populate fields for all profiles
3. **Frontend integration** - Add filters and sorting
4. **Monitor performance** - Track query times and user engagement
5. **Iterate** - Adjust filters based on user feedback

---

**Files:**
- SQL: `nba/add_back_to_back_and_best_odds.sql`
- Backend: `nba/calculate_hit_rates.py` (updated)
- Frontend Guide: `nba/FRONTEND_HIT_RATE_GUIDE.md` (updated)









