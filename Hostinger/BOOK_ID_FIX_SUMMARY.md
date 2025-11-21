# Book ID Normalization Fix

## Problem

Some sportsbooks like **Ballybet** and **Hard Rock** weren't displaying odds in the primary columns on the frontend.

## Root Cause

The OddsBlaze API returns book IDs with hyphens (e.g., `"hard-rock"`, `"bally-bet"`), but the previous normalization logic was:

1. Stripping all hyphens first: `"hard-rock"` → `"hardrock"`
2. Then checking aliases: but the alias map had `"hardrockbet": "hard-rock"` which never matched

This created an inconsistency where the normalized book ID didn't match what the frontend expected.

## Solution

Updated `_norm_book_id()` function to:

1. **Check aliases FIRST** (before stripping hyphens)
2. **Map common variants to consistent IDs**:
   - `"hard-rock"` → `"hardrock"`
   - `"hardrockbet"` → `"hardrock"`
   - `"bally-bet"` → `"ballybet"`
   - `"sports-interaction"` → `"sportsinteraction"`
   - `"william-hill"` → `"caesars"`
   - `"williamhillus"` → `"caesars"`
   - `"espnbet"` → `"espn"`

3. **Then strip hyphens** for any remaining IDs

## Expected Book IDs in Redis

After running the updated ingestor, you should see these book IDs in `props:nfl:rows:prim`:

| API Returns | Normalized To | Display Name |
|------------|---------------|--------------|
| `draftkings` | `draftkings` | DraftKings |
| `fanduel` | `fanduel` | FanDuel |
| `betmgm` | `betmgm` | BetMGM |
| `caesars` | `caesars` | Caesars |
| `betrivers` | `betrivers` | BetRivers |
| `bally-bet` | `ballybet` | Ballybet |
| `espn` | `espn` | ESPN Bet |
| `hard-rock` | `hardrock` | Hard Rock Bet |
| `fanatics` | `fanatics` | Fanatics |
| `circa` | `circa` | Circa Sports |
| `betparx` | `betparx` | BetParx |
| `bwin` | `bwin` | Bwin |
| `sports-interaction` | `sportsinteraction` | Sports Interaction |
| `thescore` | `thescore` | theScore Bet |
| `fliff` | `fliff` | Fliff |

## How to Verify the Fix

### 1. Run the ingestor

```bash
cd /Users/drewmaschoff/Desktop/oddsmash-backend/Hostinger
python3 ingestor_nfl_oddsblaze_new.py
```

### 2. Check which book IDs are in Redis

```bash
# Sample 50 random primary rows and count book IDs
redis-cli -u "$REDIS_URL" --raw HRANDFIELD props:nfl:rows:prim 50 | \
  xargs -I {} redis-cli -u "$REDIS_URL" HGET props:nfl:rows:prim {} | \
  jq -r '.books | keys | .[]' | \
  sort | uniq -c | sort -rn
```

Expected output should include:
```
  45 draftkings
  43 fanduel
  38 betmgm
  35 caesars
  32 hardrock     ← Should now appear
  28 ballybet     ← Should now appear
  ...
```

### 3. Check a specific book in a row

```bash
# Get a random row and check if hardrock or ballybet is present
redis-cli -u "$REDIS_URL" --raw HRANDFIELD props:nfl:rows:prim 1 | \
  xargs -I {} redis-cli -u "$REDIS_URL" HGET props:nfl:rows:prim {} | \
  jq '.books | keys'
```

### 4. Verify EV keys also use correct book IDs

```bash
# Check an EV row
redis-cli -u "$REDIS_URL" --raw HRANDFIELD ev:nfl:rows 1 | \
  xargs -I {} redis-cli -u "$REDIS_URL" HGET ev:nfl:rows {} | \
  jq '.best.bk'
```

## Frontend Integration

The frontend should now use these normalized book IDs:

```typescript
// Frontend sportsbook configuration
const sportsbooks = {
  hardrock: {
    id: 'hardrock',
    name: 'Hard Rock Bet',
    color: '#...',
  },
  ballybet: {
    id: 'ballybet',
    name: 'Ballybet',
    color: '#...',
  },
  // ... other books
};
```

## Breaking Changes

⚠️ **If your frontend was previously using hyphenated IDs** (e.g., `"hard-rock"`, `"bally-bet"`), you'll need to update them to the non-hyphenated versions (`"hardrock"`, `"ballybet"`).

This normalization makes the IDs:
- **Consistent** across all systems
- **URL-safe** (no special characters)
- **Case-insensitive** (always lowercase)
- **Easy to match** (no ambiguity between `"hardrock"`, `"hard-rock"`, `"hardrockbet"`)

## Testing Checklist

- [ ] Run ingestor and confirm no errors
- [ ] Verify `hardrock` appears in primary rows
- [ ] Verify `ballybet` appears in primary rows  
- [ ] Check that odds display correctly in frontend columns
- [ ] Verify EV calculations include these books
- [ ] Test arbitrage detection across all books
- [ ] Confirm book filters work in frontend UI


