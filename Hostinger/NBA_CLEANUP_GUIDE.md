# NBA Props Cleanup Guide

## Problem
After manually deleting `props:nba:rows:prim` and `props:nba:seen`, the frontend is only showing a few player props because:
1. ROI sort keys still have stale SIDs pointing to deleted rows
2. Index keys are out of sync
3. Frontend ladder keys are missing

## Solution: Start Fresh

### Step 1: Install Dependencies (Local Machine)
```bash
npm install
```

This installs:
- `@upstash/redis` - Upstash Redis client
- `tsx` - TypeScript runner
- `typescript` - TypeScript compiler

### Step 2: Run Cleanup Script (Local Machine)
```bash
npm run cleanup:nba
```

Or directly:
```bash
npx tsx Hostinger/cleanup_nba_upstash.ts
```

This will delete ALL NBA props keys from Upstash:
- ✅ `props:nba:rows:prim` - Primary rows
- ✅ `props:nba:sort:roi:*` - ROI sort keys (the main issue!)
- ✅ `props:nba:idx:*` - Index hashes
- ✅ `props:nba:by_event:*` - Event indexes
- ✅ `props:nba:primary_current` - Frontend ladder keys
- ✅ All other NBA props keys

### Step 3: Deploy Updated Ingestor (VPS)

Make sure your VPS has the latest `ingestor_nba_oddsblaze_new.py` with:
- ✅ Frontend ladder keys (lines 176-181)
- ✅ Deletion cleanup logic (lines 788-867)

```bash
# On your VPS:
cd /opt/oddsmash
git pull  # or scp the updated file
```

### Step 4: Restart NBA Ingestor (VPS)
```bash
# If using systemd:
sudo systemctl restart nba_oddsblaze_ingestor

# Or run manually for testing:
cd /opt/oddsmash/Hostinger
python3 ingestor_nba_oddsblaze_new.py --test
```

### Step 5: Verify Data Populated
Wait 1-2 minutes, then check:

```bash
# On VPS (if you have redis-cli):
redis-cli -h your-upstash-host -p 6379 -a your-password

# Check keys:
HLEN props:nba:rows:prim
ZCARD props:nba:sort:roi:pregame:player_points
SCARD props:nba:players:mkt:player_points
```

Or connect from local machine using the Upstash REST API.

### Step 6: Check Frontend
Your frontend should now show all player props for the 5 NBA games tonight!

## What the Updated Ingestor Does

1. **Writes all required keys** on each run:
   - Primary rows (`props:nba:rows:prim`)
   - ROI sort keys (`props:nba:sort:roi:pregame:{market}`)
   - Frontend ladder keys (`props:nba:primary_current`, etc.)
   
2. **Detects deletions** via `props:nba:seen`:
   - Compares old_seen vs new_seen
   - Removes stale SIDs from ALL keys
   - Cleans up ROI sort keys automatically

3. **Prevents future issues**:
   - No more manual Redis operations needed
   - All keys stay in sync
   - Stale data is cleaned up automatically

## Why Starting Fresh is Best

When you manually delete keys, you break the synchronization between:
- Data keys (rows:prim)
- Index keys (sort:roi:*)
- Frontend keys (primary_current, etc.)

Starting fresh ensures:
1. All keys are rebuilt from the same data
2. No stale SIDs exist
3. The ingestor can track deletions going forward

## Troubleshooting

### "Still only seeing a few props"
- Check that ingestor is actually running (systemd status or cron logs)
- Verify OddsBlaze API key is valid in `.env`
- Run `python3 test_nba_fetch.py` to test data fetch

### "Script fails with connection error"
- Check Upstash credentials in `cleanup_nba_upstash.ts`
- Verify Upstash Redis is accessible (check firewall, IP whitelist)

### "Ingestor errors after cleanup"
- Check logs: `/opt/oddsmash/logs/nba_oddsblaze.log`
- Ensure `.env` has all required vars (ODDSBLAZE_API_KEY, UPSTASH_*)

