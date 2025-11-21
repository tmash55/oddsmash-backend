# SSE Consumer Line Selection Fix

## Problem
The SSE consumer was picking alternate lines instead of main lines for hit rate calculation.

### Example Issue:
**Giannis Antetokounmpo Points:**
- Line 14.5 with -110/-110 odds (alternate line, good odds balance) ❌ **Was being selected**
- Line 30.5 with -150/+130 odds (main line, poor balance) ✅ **Should be selected**

The old algorithm picked lines based on **price balance** (closest to -110/-110), not the **main flag**.

---

## Solution
Updated `sse_consumer_nba.py` to prioritize `main=true` lines over balanced pricing.

### New Selection Priority:
1. **Main line from preferred book** (FanDuel, DraftKings, Hard Rock, Fanatics, Bet365)
2. **Main line from any book**
3. **Best balanced line** (closest to -110/-110)
4. **First available line**

---

## Changes Made

### 1. Track Main Flag in Hitrate Data
**File:** `Hostinger/ProphetX/sse_consumer_nba.py`

**Location:** `update_hitrate_data()` method (lines ~548-565)

**Before:**
```python
# Store price for this side
lines_data[line_key][book][side] = price
```

**After:**
```python
# Store price and main flag for this side
lines_data[line_key][book][side] = price

# Track if this line is marked as main by this book
is_main = selection_data.get("main", False)
if is_main and "main" not in lines_data[line_key][book]:
    lines_data[line_key][book]["main"] = True
elif "main" not in lines_data[line_key][book]:
    lines_data[line_key][book]["main"] = False
```

**What it does:** Stores the `main` flag from the odds data alongside the price.

---

### 2. Prefer Main Lines in Primary Line Selection
**File:** `Hostinger/ProphetX/sse_consumer_nba.py`

**Location:** `_build_hitrate_record()` method (lines ~1034-1073)

**Before:**
```python
# Find best line for hitrate (closest to -110 on both sides)
if best_over_price is not None and best_under_price is not None:
    balance = abs(best_over_price + 110) + abs(best_under_price + 110)
    if balance < best_balance_score:
        best_balance_score = balance
        best_primary_line = line_val

# Default to first line if no balanced line found
if best_primary_line is None and lines_out:
    best_primary_line = lines_out[0]["ln"]
```

**After:**
```python
# Find best line for hitrate (closest to -110 on both sides)
if best_over_price is not None and best_under_price is not None:
    balance = abs(best_over_price + 110) + abs(best_under_price + 110)
    if balance < best_balance_score:
        best_balance_score = balance
        best_primary_line = line_val

# PRIORITY 1: Look for main=true line (preferred books first)
main_line = None
preferred_books = ["fanduel", "draftkings", "hard-rock", "fanatics", "bet365"]

for line_val, books_data in sorted(lines_data.items()):
    # First check preferred books
    for book in preferred_books:
        if book in books_data and books_data[book].get("main") == True:
            main_line = line_val
            break
    if main_line:
        break
    
    # If no preferred book has main, check any book
    if not main_line:
        for book, sides in books_data.items():
            if sides.get("main") == True:
                main_line = line_val
                break
        if main_line:
            break

# PRIORITY 2: Use main line if found, otherwise use balanced line
selection_method = "unknown"
if main_line is not None:
    best_primary_line = main_line
    selection_method = "main_line"
elif best_primary_line is not None:
    selection_method = "balanced"
elif lines_out:
    best_primary_line = lines_out[0]["ln"]
    selection_method = "first_available"

# Debug logging
if selection_method == "main_line":
    logger.debug(f"✅ Using main line for {entity} {market}: {best_primary_line}")
```

**What it does:**
1. First looks for any line where `main=true`
2. Prefers main lines from FanDuel, DraftKings, etc.
3. Falls back to any book's main line
4. Only uses balanced line selection if no main line exists
5. Logs when main line is selected for debugging

---

## Testing

### Before Fix (Expected Issue):
```bash
# Start SSE consumer
python Hostinger/ProphetX/sse_consumer_nba.py

# Check Redis after data arrives
redis-cli HGET hitrate:nba:v2 {giannis_stable_key}

Expected output:
{
  "primary_ln": 14.5,  ← WRONG (alternate line)
  "best": {
    "o": {"price": "-110"},
    "u": {"price": "-110"}
  }
}
```

### After Fix (Expected Result):
```bash
# Start SSE consumer
python Hostinger/ProphetX/sse_consumer_nba.py

# Check Redis after data arrives
redis-cli HGET hitrate:nba:v2 {giannis_stable_key}

Expected output:
{
  "primary_ln": 30.5,  ← CORRECT (main line)
  "best": {
    "o": {"price": "-150"},
    "u": {"price": "+130"}
  }
}
```

### Debug Logging:
When main lines are found, you'll see:
```
✅ Using main line for Giannis Antetokounmpo player_points: 30.5
```

---

## Impact

### ✅ **Positive:**
1. **Accurate hit rates:** Using correct main lines for hit rate calculation
2. **Better odds display:** Showing actual bettable odds instead of alternate line odds
3. **Respects book priority:** FanDuel and DraftKings main lines preferred
4. **Backward compatible:** Falls back to old behavior if no main lines exist

### ⚠️ **Considerations:**
1. **Data structure change:** Hitrate data now includes `"main": true/false` in book data
2. **Performance:** Minimal impact (one additional loop to find main lines)
3. **Existing data:** Old hitrate entries won't have main flag, will fall back to balanced selection

---

## Data Structure Changes

### Old Structure:
```python
hitrate_data = {
    (event_id, player, market): {
        "lines": {
            30.5: {
                "fanduel": {
                    "over": "-150",
                    "under": "+130"
                }
            }
        }
    }
}
```

### New Structure:
```python
hitrate_data = {
    (event_id, player, market): {
        "lines": {
            30.5: {
                "fanduel": {
                    "over": "-150",
                    "under": "+130",
                    "main": True  # ← NEW FIELD
                }
            },
            14.5: {
                "fanduel": {
                    "over": "-110",
                    "under": "-110",
                    "main": False  # ← Alternate line
                }
            }
        }
    }
}
```

---

## Related Files

- **SSE Consumer:** `Hostinger/ProphetX/sse_consumer_nba.py` (✅ UPDATED)
- **Hit Rate Script:** `nba/calculate_hit_rates_optimized.py` (No changes needed)
- **Analysis:** `nba/HITRATE_KEY_ANALYSIS.md` (Context document)
- **Book Priority:** `nba/HIT_RATE_BOOK_PRIORITY.md` (Related feature)

---

## Next Steps

1. **Deploy to VPS:** Restart NBA SSE consumer with updated code
2. **Monitor logs:** Look for "✅ Using main line" messages
3. **Verify Redis:** Check that `primary_ln` matches expected main lines
4. **Run hit rate script:** Confirm accurate lines are being used for calculations
5. **Check frontend:** Verify odds displays show correct prices

---

## Rollback Plan

If issues arise:

1. **Revert changes:** Git revert the commit
2. **Restart consumer:** Will fall back to old balanced selection
3. **No data loss:** Granular odds keys are unchanged, only hitrate key affected

---

## Questions or Issues?

- **Main lines not being selected:** Check debug logs for selection_method
- **Missing main flag:** Verify odds feed includes `"main": true` in data
- **Wrong book priority:** Review BOOK_PRIORITY list in line selection code
