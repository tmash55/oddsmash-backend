# Line Quality Solution - Filtering Trap Lines

## Problem Statement

When sorting hit rates by L10%, the top of the list was filled with inflated hit rates from "trap lines" with extreme juice like -1100 odds. These are essentially "gimme bets" that aren't valuable for analysis.

**Example:**
```
Player: Random Bench Player
Market: player_points
Line: 0.5 (over 0.5 points)
Odds: -1100 (single book offering)
L10 Hit Rate: 100%  ← Of course he scores 1+ point every game!
```

This clutters the UI with useless props instead of showing valuable, competitive lines.

---

## Solution: Multi-Layered Line Quality System

### 1. Line Quality Classification

Every hit rate profile now includes a `line_quality` field with 3 values:

| Quality | Definition | Example |
|---------|-----------|---------|
| `sharp` | Competitive odds around -110/-110 (standard vig) | -110/-110, -115/-105 |
| `soft` | Higher juice but reasonable | -150/+130, -180/+160 |
| `trap` | Extreme juice or single-book-only | -1100, -2000 (avoid!) |

### 2. Book Count

We count how many sportsbooks offer each line:
- **1 book** = Might be outlier or trap
- **2-3 books** = Some consensus
- **5+ books** = Strong market consensus (very reliable)

### 3. Odds Transparency

Store the actual odds (`over_price`, `under_price`) so users can see:
```
Line: 25.5
Odds: -150/+130
Books: 5
Quality: Sharp
```

---

## Database Changes

```sql
-- Added to nba_hit_rate_profiles
ALTER TABLE nba_hit_rate_profiles
ADD COLUMN over_price text,           -- e.g., "-150"
ADD COLUMN under_price text,          -- e.g., "+130"
ADD COLUMN line_quality text,         -- 'sharp', 'soft', 'trap'
ADD COLUMN book_count integer,        -- Number of books
ADD COLUMN odds_selection_id text;    -- For fetching alternate lines

-- Indexes for fast filtering
CREATE INDEX idx_hit_rate_line_quality 
ON nba_hit_rate_profiles (line_quality) 
WHERE line_quality = 'sharp';

CREATE INDEX idx_hit_rate_book_count 
ON nba_hit_rate_profiles (book_count) 
WHERE book_count >= 2;
```

---

## Backend Logic

### Line Quality Calculation

```python
def calculate_line_quality(
    over_price: str,
    under_price: str,
    book_count: int
) -> str:
    # If single book with extreme juice, it's a trap
    if book_count == 1:
        if extreme_juice(over_price) or extreme_juice(under_price):
            return 'trap'
        return 'soft'
    
    # Multiple books - check odds quality
    # Sharp range: -130 to +110 (1.769 to 2.10 decimal)
    if both_in_sharp_range(over_price, under_price):
        return 'sharp'
    
    # If either side < -1000, it's a trap
    if extreme_juice(over_price) or extreme_juice(under_price):
        return 'trap'
    
    return 'soft'
```

**Extreme Juice Definition:** Worse than -1000 odds (< 1.10 decimal)

**Sharp Range:** Both sides between -130 and +110

---

## Frontend Usage

### ✅ BEFORE (Problem)

```typescript
// Top of list: 95%+ hit rates on -1100 gimme bets
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .gte('last_10_pct', 70)
  .order('last_10_pct', { ascending: false });
```

**Result:** Cluttered with trap lines

### ✅ AFTER (Solution)

```typescript
// Only sharp lines with market consensus
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('line_quality', 'sharp')
  .gte('book_count', 2)
  .gte('last_10_pct', 70)
  .order('last_10_pct', { ascending: false });
```

**Result:** Clean list of valuable, competitive props

---

## Recommended Default Filters

### Conservative (Safest)
```typescript
.eq('line_quality', 'sharp')
.gte('book_count', 3)
```
- Only competitive odds
- At least 3 books agree
- Highest confidence

### Moderate (Balanced)
```typescript
.in('line_quality', ['sharp', 'soft'])
.gte('book_count', 2)
```
- Allows some juice
- At least 2 books
- Good balance

### Aggressive (Most Props)
```typescript
.neq('line_quality', 'trap')
.gte('book_count', 1)
```
- Excludes only extreme cases
- Shows more options
- Less conservative

---

## UI Recommendations

### 1. Default Filter
**Always default to `sharp` lines only**
```typescript
const [lineQuality, setLineQuality] = useState(['sharp']);
```

### 2. Visual Indicators
Show line quality badges:
- 🟢 Sharp = Green badge
- 🟡 Soft = Yellow badge
- 🔴 Trap = Red badge (or hide entirely)

### 3. Tooltips
Explain what each quality means:
```
Sharp Line (✓)
Competitive odds around -110/-110
Best for analysis and betting
5 books offering this line
```

### 4. Sorting
Sort by a combination of hit rate + quality:
```typescript
// Option 1: Filter out trap, then sort by hit rate
.neq('line_quality', 'trap')
.order('last_10_pct', desc)

// Option 2: Sort by quality first, then hit rate
.order('line_quality', desc)  // sharp > soft > trap
.order('last_10_pct', desc)
```

---

## Examples

### ❌ Trap Line (Filtered Out)
```
Player: Nikola Jokic
Market: player_points
Line: 0.5
Odds: -5000 (single book)
Books: 1
Quality: TRAP
L10: 100%
```

### ⚠️ Soft Line (Show with Warning)
```
Player: LeBron James
Market: player_points
Line: 28.5
Odds: -180/+160
Books: 2
Quality: SOFT
L10: 70%
```

### ✅ Sharp Line (Featured)
```
Player: Stephen Curry
Market: player_points
Line: 25.5
Odds: -110/-110
Books: 8
Quality: SHARP
L10: 70%
```

---

## Deployment Steps

### 1. Run SQL Migration
```bash
psql < nba/add_line_quality_fields.sql
```

### 2. Deploy Updated Script
```bash
scp nba/calculate_hit_rates.py root@vps:/opt/oddsmash/ingestors/
```

### 3. Run Hit Rate Calculator
```bash
PYTHONPATH=/opt/oddsmash /opt/oddsmash/.venv/bin/python \
  /opt/oddsmash/ingestors/calculate_hit_rates.py
```

### 4. Verify Data
```sql
SELECT 
  line_quality, 
  COUNT(*) as count,
  AVG(book_count) as avg_books
FROM nba_hit_rate_profiles
GROUP BY line_quality;
```

Expected output:
```
line_quality | count | avg_books
-------------+-------+-----------
sharp        |  450  |   5.2
soft         |  300  |   2.8
trap         |   50  |   1.1
```

### 5. Frontend Implementation
Update table queries to default to `line_quality = 'sharp'`

---

## Monitoring

### Queries to Check Quality Distribution

```sql
-- How many props by quality?
SELECT line_quality, COUNT(*) 
FROM nba_hit_rate_profiles 
GROUP BY line_quality;

-- Average hit rate by quality (trap should be highest)
SELECT 
  line_quality,
  AVG(last_10_pct) as avg_hit_rate,
  AVG(book_count) as avg_books
FROM nba_hit_rate_profiles
GROUP BY line_quality;

-- Find potential trap lines that slipped through
SELECT player_id, market, line, over_price, under_price, book_count, line_quality
FROM nba_hit_rate_profiles
WHERE last_10_pct > 90 
  AND line_quality != 'trap'
ORDER BY last_10_pct DESC;
```

---

## Benefits

1. **Cleaner UI** - No more -1100 gimme bets cluttering the top
2. **Better Analysis** - Focus on competitive, valuable lines
3. **User Trust** - Transparency about odds quality
4. **Flexibility** - Users can adjust filters based on their risk tolerance
5. **Market Consensus** - Book count shows how widely accepted a line is

---

## Future Enhancements

1. **Dynamic Quality Threshold** - Adjust sharp/soft thresholds based on market
2. **Closing Line Value** - Track how lines move and compare to closing
3. **Book Reputation** - Weight quality by which books are offering the line
4. **Historical Quality Trends** - Track if a player's lines are consistently sharp/trap

---

**Documentation:** See `FRONTEND_HIT_RATE_GUIDE.md` for complete query examples and UI components.









