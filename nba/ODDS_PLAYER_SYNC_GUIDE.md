# Odds Player ID Sync Guide

## Overview

The `sync_odds_player_ids.py` script syncs player IDs from OddsBlaze API to your `nba_players_hr` table. This allows you to connect odds data with NBA API data and Sleeper data using a single player record.

## What It Does

1. ✅ Fetches current odds from OddsBlaze API
2. ✅ Extracts unique players from odds data
3. ✅ Fuzzy matches player names against `nba_players_hr`
4. ✅ Uses team abbreviation for confirmation
5. ✅ Updates these fields in `nba_players_hr`:
   - `odds_player_id` (UUID)
   - `odds_team_id` (UUID)
   - `odds_team_name` (e.g., "Indiana Pacers")
   - `odds_team_abbr` (e.g., "IND")

## Prerequisites

### 1. Environment Variables

Make sure `ODDSBLAZE_API_KEY` is set in your `/opt/oddsmash/.env` file:

```bash
ODDSBLAZE_API_KEY=your_api_key_here
```

The script will automatically load it from there (same pattern as your other ingestors).

### 2. Database Schema

Make sure these columns exist in `nba_players_hr`:

```sql
ALTER TABLE nba_players_hr
ADD COLUMN IF NOT EXISTS odds_player_id text UNIQUE,
ADD COLUMN IF NOT EXISTS odds_team_id text,
ADD COLUMN IF NOT EXISTS odds_team_name text,
ADD COLUMN IF NOT EXISTS odds_team_abbr text;

-- Add index for faster lookups
CREATE INDEX IF NOT EXISTS idx_nba_players_hr_odds_player_id 
ON nba_players_hr(odds_player_id);
```

### 3. Python Dependencies

```bash
# On VPS
cd /opt/oddsmash
source .venv/bin/activate
pip install rapidfuzz requests
```

## Usage

**Note:** API key is loaded from `/opt/oddsmash/.env` automatically (no CLI argument needed).

### Dry Run (Recommended First)

Test without making any database changes:

```bash
# On VPS
cd /opt/oddsmash/nba
python sync_odds_player_ids.py --dry-run
```

This will show:
- How many exact matches
- How many fuzzy matches
- Which players couldn't be matched
- What updates would be made

### Live Run

Actually update the database:

```bash
python sync_odds_player_ids.py
```

### Adjust Match Sensitivity

Default minimum match score is 85% (out of 100). You can adjust:

```bash
# More strict (fewer false positives)
python sync_odds_player_ids.py --min-score 90

# More lenient (more matches, but review needed)
python sync_odds_player_ids.py --min-score 80
```

## Matching Logic

The script uses a **multi-tier matching approach**:

### Tier 1: Exact Match (100% confidence)
- Name matches exactly (after normalization)
- Example: "Pascal Siakam" = "Pascal Siakam"

### Tier 2: Fuzzy + Team Match (High confidence)
- Name is similar (≥85% by default)
- Team abbreviation matches
- Example: "P. Siakam" → "Pascal Siakam" (both on IND)

### Tier 3: Fuzzy Match (Review recommended)
- Name is similar (≥85%)
- Team doesn't match or is unknown
- Example: "Michael Porter" → "Michael Porter Jr."

### No Match
- Name similarity < 85%
- These are logged for manual review

## Name Normalization

The script automatically handles:
- ✅ Case differences ("SIAKAM" vs "Siakam")
- ✅ Suffixes ("Michael Porter Jr." vs "Michael Porter")
- ✅ Periods ("P. Siakam" vs "Pascal Siakam")
- ✅ Extra whitespace

## Output

### Success Example:
```
✅ Exact matches: 247
✅ Fuzzy matches (with team): 89
⚠️  Fuzzy matches (no team): 12
ℹ️  Already matched: 45
❌ No matches: 3

Unmatched players:
  - John Doe (DET, G)
  - Jane Smith (LAL, F)
```

### Fuzzy Matches to Review:
```
Fuzzy matches (no team confirmation) - please review:
  - MJ Washington -> Marcus Washington (score: 87)
  - J. Smith -> John Smith (score: 91)
```

## Automated Scheduling

Run this daily to catch new players:

```bash
# Create cron job (runs daily at 2 AM)
crontab -e

# Add line (API key loaded from .env automatically):
0 2 * * * cd /opt/oddsmash/nba && /opt/oddsmash/.venv/bin/python sync_odds_player_ids.py >> /opt/oddsmash/logs/odds_sync_cron.log 2>&1
```

Or create a systemd timer (similar to box score ingestor).

## Verifying Results

### Check matched players:
```sql
SELECT 
    name,
    team_id,
    odds_player_id,
    odds_team_abbr
FROM nba_players_hr
WHERE odds_player_id IS NOT NULL
ORDER BY name
LIMIT 20;
```

### Count matches:
```sql
SELECT 
    COUNT(*) as total_players,
    COUNT(odds_player_id) as matched_to_odds,
    COUNT(nba_player_id) as have_nba_id,
    COUNT(sleeper_player_id) as have_sleeper_id
FROM nba_players_hr;
```

### Find unmatched active players:
```sql
SELECT name, team_id, status
FROM nba_players_hr
WHERE status = 'active'
    AND odds_player_id IS NULL
ORDER BY name;
```

## Troubleshooting

### "No players found in odds data"
- Check API key is correct
- Check odds API is returning data for NBA
- Try different sportsbook parameter

### Many unmatched players
- Lower `--min-score` threshold (try 80)
- Check if player names in `nba_players_hr` are up to date
- Manually match problem players:
  ```sql
  UPDATE nba_players_hr
  SET 
      odds_player_id = 'uuid-here',
      odds_team_id = 'team-uuid-here',
      odds_team_name = 'Team Name',
      odds_team_abbr = 'ABC'
  WHERE name = 'Player Name';
  ```

### False matches
- Increase `--min-score` threshold (try 90)
- Check fuzzy matches list in output
- Manually correct:
  ```sql
  UPDATE nba_players_hr
  SET odds_player_id = NULL
  WHERE name = 'Wrong Player';
  ```

## Best Practices

1. **Always run dry-run first** to preview changes
2. **Review fuzzy matches** that don't have team confirmation
3. **Run regularly** (daily) to catch roster changes and new players
4. **Monitor logs** at `/opt/oddsmash/logs/odds_player_sync.log`
5. **Keep backup** of `nba_players_hr` before first run

## Example Workflow

```bash
# 1. Make sure API key is in .env
grep ODDSBLAZE_API_KEY /opt/oddsmash/.env

# 2. Test on VPS
cd /opt/oddsmash/nba
python sync_odds_player_ids.py --dry-run

# 3. Review output, check unmatched players

# 4. Run for real
python sync_odds_player_ids.py

# 5. Verify results in database
psql -h your-db-host -d your-db -c "SELECT COUNT(*) FROM nba_players_hr WHERE odds_player_id IS NOT NULL;"

# 6. Check logs
tail -f /opt/oddsmash/logs/odds_player_sync.log
```

## Integration with Frontend

Once synced, you can join odds data with NBA data:

```typescript
// Get player with all IDs
const { data } = await supabase
  .from('nba_players_hr')
  .select('*')
  .eq('name', 'Pascal Siakam')
  .single();

// Now you have:
// data.nba_player_id - for NBA API data
// data.sleeper_player_id - for Sleeper data
// data.odds_player_id - for odds data
```

This creates a unified player record across all your data sources! 🎯

