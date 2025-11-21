# Quick Book ID Diagnostic

## Step 1: Check what book IDs are in Redis

Run this command to see which book IDs appear in your props primary rows:

```bash
redis-cli -u "$REDIS_URL" --raw HRANDFIELD props:nfl:rows:prim 50 | xargs -I {} redis-cli -u "$REDIS_URL" HGET props:nfl:rows:prim {} | jq -r '.books | keys | .[]' | sort | uniq -c | sort -rn
```

## Step 2: Check a specific example row

```bash
# Get one random primary row
SID=$(redis-cli -u "$REDIS_URL" --raw HRANDFIELD props:nfl:rows:prim 1)
echo "Example SID: $SID"

# Get the row data
redis-cli -u "$REDIS_URL" HGET props:nfl:rows:prim "$SID" | jq '.'
```

## Step 3: Check if Hard Rock and Bally are in the fetched books

```bash
# Check which sportsbooks are being fetched
grep "SPORTSBOOKS = \[" /Users/drewmaschoff/Desktop/oddsmash-backend/Hostinger/ingestor_nfl_oddsblaze_new.py -A 2
```

## Expected Book IDs

Based on the ingestor code, these book IDs should appear:

- `draftkings`
- `fanduel`
- `betmgm`
- `caesars`
- `betrivers`
- `ballybet` → normalized to → `ballybet` (no hyphens/spaces after normalization)
- `espn`
- `hard-rock` (as returned by API) → normalized to → `hardrock` (no hyphens/spaces)
- `fanatics`
- `circa`
- `betparx`
- `bwin`
- `sportsinteraction` (normalized from "sports-interaction")
- `thescore`
- `fliff`

## The Normalization Issue

The `_norm_book_id` function does this:

```python
def _norm_book_id(book: str) -> str:
    base = re.sub(r"[\s\-_]+", "", (book or "").strip().lower())
    aliases = {"hardrockbet": "hard-rock", "williamhillus": "caesars", "espnbet": "espn"}
    return aliases.get(base, base)
```

**Problem:** The API returns `"hard-rock"`, which gets normalized to `"hardrock"` (hyphens removed), but then the alias mapping tries to map `"hardrockbet"` → `"hard-rock"`. This is backwards!

**Solution:** The alias should be:
- Remove the `"hardrockbet": "hard-rock"` alias (no longer needed)
- Or keep the API ID as-is for display

For Ballybet:
- API likely returns `"bally-bet"`
- Gets normalized to `"ballybet"` (hyphens removed)
- This should work fine

## Recommended Fix

Update the normalization to preserve hyphenated names or map them consistently:

```python
def _norm_book_id(book: str) -> str:
    """Normalize book ID while preserving common display names."""
    raw = (book or "").strip().lower()
    
    # Direct aliases for known variants
    aliases = {
        "williamhillus": "caesars",
        "william-hill": "caesars",
        "espnbet": "espn",
        "hardrockbet": "hardrock",
        "hard-rock": "hardrock",
        "bally-bet": "ballybet",
    }
    
    if raw in aliases:
        return aliases[raw]
    
    # Remove spaces, hyphens, underscores for everything else
    return re.sub(r"[\s\-_]+", "", raw)
```

This way:
- `"hard-rock"` (from API) → `"hardrock"`
- `"hardrockbet"` (if it appears) → `"hardrock"`
- `"bally-bet"` (from API) → `"ballybet"`
- Frontend can consistently use `"hardrock"` and `"ballybet"`

