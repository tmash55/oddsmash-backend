# Spread Market Primary Line Fix

## Problem Description

For spread markets where books don't mark `main=true` (like BetRivers, BetMGM, ESPN, Caesars), the ingestor was correctly identifying one side of the spread (e.g., Steelers -5.5 @ -110) but was **not including the opposite side** (Bengals +5.5 @ -110) in the primary row.

### Example Issue:

**Before Fix:**
- API has: Steelers -5.5 @ -110, Bengals +5.5 @ -110
- Ingestor identified: -5.5 as primary (closest to -110) ✓
- Primary row stored: Only books at **-5.5** ❌
- Missing: Books at **+5.5** ❌

**After Fix:**
- API has: Steelers -5.5 @ -110, Bengals +5.5 @ -110
- Ingestor identifies: 5.5 as primary spread magnitude ✓
- Primary row stores: Books at **both -5.5 AND +5.5** ✓
- Result: Complete spread data for both sides ✓

## Root Cause

The primary line determination logic treated spread markets the same as player props, selecting a single line value (e.g., `-5.5`) without accounting for the fact that spreads have **paired opposite-signed lines** representing the same market.

### Code Locations:

1. **Lines 481-541**: Primary line determination
   - Picked one line (e.g., `-5.5`) without considering its pair (`+5.5`)
   
2. **Lines 621-642**: Primary row construction
   - Only included books where `ln == primary_ln`
   - For spreads with `primary_ln = -5.5`, this missed books at `+5.5`

## Solution Implemented

### Change 1: Enhanced Primary Line Detection (Lines 482-541)

```python
# Special handling for spread markets: need to consider paired lines
is_spread = (mkt == "spread")

# When tracking main=true candidates
for bk, bk_data in books.items():
    if bk_data.get("_over_is_main") or bk_data.get("_under_is_main"):
        main_line_candidates.add(ln)
        # For spreads, also add the opposite-signed line as a candidate
        if is_spread:
            main_line_candidates.add(-ln)  # ← NEW

# When tracking closest to -110
if min_dist != float('inf'):
    closest_to_even_by_line[ln] = min_dist
    # For spreads, also track the paired line
    if is_spread and -ln in bucket["lines"]:
        closest_to_even_by_line[-ln] = min_dist  # ← NEW

# Normalize spread to positive value (magnitude)
if is_spread:
    primary_ln = abs(primary_ln)  # ← NEW: Store as 5.5, not -5.5 or +5.5
```

**Key improvement:** When a spread line is identified as primary (either by `main=true` or closest to -110), the logic now automatically considers **both the positive and negative versions** of that line.

### Change 2: Inclusive Primary Row Construction (Lines 619-642)

```python
# Collect books at ALL their primary lines (if main=true anywhere)
books_with_lines = {}
is_spread = (mkt == "spread")  # ← NEW

for ln, ln_data in bucket["lines"].items():
    for bk, bk_data in ln_data.get("books", {}).items():
        is_main_here = bk_data.get("_over_is_main") or bk_data.get("_under_is_main")
        
        # For spreads, check if this line matches the primary_ln OR its opposite
        if is_spread:
            is_consensus_primary = (abs(ln) == primary_ln)  # ← NEW: Check magnitude
        else:
            is_consensus_primary = (ln == primary_ln)
        
        if is_main_here or is_consensus_primary:
            # Include this book with its actual line value
            books_with_lines[bk][side_key] = {
                "price": bk_data[side_key]["price"],
                "u": bk_data[side_key].get("u", ""),
                "line": ln  # ← Actual line (-5.5 or +5.5)
            }
```

**Key improvement:** For spread markets, the consensus primary check now uses `abs(ln) == primary_ln`, which matches **both -5.5 and +5.5** when `primary_ln = 5.5`.

## How It Works Now

### Example: Steelers vs Bengals Spread

**API Data:**
```
BetRivers (no main flags):
  - Steelers -5.5 @ -110
  - Bengals +5.5 @ -110
```

**Processing Flow:**

1. **Primary Line Detection (Lines 491-518):**
   ```
   - ln = -5.5: finds price -110, distance = 0
   - ln = +5.5: finds price -110, distance = 0
   - Both tracked in closest_to_even_by_line
   - Picks -5.5 as primary (first found)
   - Normalizes to primary_ln = 5.5 (abs value)
   ```

2. **Primary Row Construction (Lines 621-642):**
   ```
   - Iterates ln = -5.5:
     - abs(-5.5) == 5.5? YES → Include BetRivers at -5.5
   - Iterates ln = +5.5:
     - abs(+5.5) == 5.5? YES → Include BetRivers at +5.5
   ```

3. **Stored Primary Row:**
   ```json
   {
     "eid": "...",
     "ent": "game",
     "mkt": "spread",
     "ln": 5.5,  // Spread magnitude
     "books": {
       "betrivers": {
         "over": {"price": -110, "u": "...", "line": -5.5},  // Home favorite
         "under": {"price": -110, "u": "...", "line": 5.5}   // Away underdog
       }
     },
     "best": { ... },
     "avg": { ... }
   }
   ```

## Benefits

### 1. Complete Spread Data
- **Before:** Only one side of spread visible (e.g., -5.5)
- **After:** Both sides included (-5.5 and +5.5)

### 2. Consistent with Books That Mark `main=true`
- Books like DraftKings/FanDuel that mark `main=true` on both sides already worked
- Now BetMGM, BetRivers, ESPN, Caesars work the same way

### 3. Accurate Best Odds Calculation
- `best` and `avg` calculations now include all books on both sides
- Frontend can display complete spread market data

### 4. EV Calculation Unaffected
- EV logic (lines 698-763) already used `abs(line)` pairing
- This fix brings primary row logic in line with EV logic

## Testing Checklist

After deploying, verify:

- [ ] Spread markets show books on **both** sides (home/away)
- [ ] BetRivers spreads include both -X and +X in primary row
- [ ] BetMGM, ESPN, Caesars spreads work correctly
- [ ] Books with `main=true` still work (DraftKings, FanDuel)
- [ ] Primary line magnitude is stored as positive (e.g., `5.5` not `-5.5`)
- [ ] Individual book entries include their actual `line` value
- [ ] `best` odds calculation includes all books from both sides

## Example Query to Verify

```bash
# Get a spread market primary row
redis-cli -u "$REDIS_URL" --raw ZRANGE props:nfl:sort:roi:pregame:spread 0 0 | \
  xargs -I {} redis-cli -u "$REDIS_URL" HGET props:nfl:rows:prim {} | jq '.'

# Check that:
# 1. ln is positive (e.g., 5.5)
# 2. books have entries with line: -5.5 and line: 5.5
# 3. All expected books are present
```

## Related Code Sections

This fix complements the existing spread handling in:
- **EV Calculation (lines 698-763):** Already pairs spreads by `abs(line)`
- **Spread Pairing (lines 721-722):** Uses paired lines for metrics
- **Build SID (line 313-315):** SID is based on line value

The fix ensures **primary row storage** uses the same pairing logic as **EV calculation**.


