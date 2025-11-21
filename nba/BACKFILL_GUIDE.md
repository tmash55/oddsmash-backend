# NBA Box Score Backfill Guide

## Overview

After adding new tracking and advanced stats to the ingestor, you'll want to backfill historical data to populate:
- `fouls` (personal fouls)
- `potential_off_reb`, `potential_def_reb`, `potential_reb` (rebound chances)
- `passes` (player tracking)
- `pace`, `estimated_pace`, `pace_per_40`, `possessions` (pace stats)
- `usage_pct`, `estimated_usage_pct` (usage stats)
- `efg_pct`, `ts_pct` (shooting efficiency)
- `off_rating`, `def_rating`, `net_rating`, `pie` (advanced ratings)

## Why VPS is Better Than Local

✅ **Direct database upsert** - No CSV import needed  
✅ **Updates existing records** - Upsert logic adds new columns to existing data  
✅ **Built-in error handling** - Retries, rate limiting, player syncing  
✅ **Can run in background** - Process overnight, monitor via logs  
✅ **Proper logging** - Track progress in `/opt/oddsmash/logs/nba_daily_boxscores.log`

## Backfill Options

### Option 1: Full Season Mode (Easiest)

Backfill an entire season at once:

```bash
# On VPS
cd /opt/oddsmash

# 2024-25 Season
PYTHONPATH=/opt/oddsmash /opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/nba_player_gamelogs_daily.py --season 2024-25 --season-type regular_season

# 2025-26 Season
PYTHONPATH=/opt/oddsmash /opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/nba_player_gamelogs_daily.py --season 2025-26 --season-type regular_season
```

### Option 2: Date Range Mode (Recommended for Large Backfills)

Process 1 month at a time to monitor progress:

```bash
# October 2024
PYTHONPATH=/opt/oddsmash /opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/nba_player_gamelogs_daily.py --start-date 2024-10-01 --end-date 2024-10-31

# November 2024
PYTHONPATH=/opt/oddsmash /opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/nba_player_gamelogs_daily.py --start-date 2024-11-01 --end-date 2024-11-30

# Continue for each month...
```

### Option 3: Automated Batch Script (Best for Overnight)

Use the provided script to backfill both seasons automatically:

```bash
# On VPS
cd /opt/oddsmash/ingestors

# Transfer the script from your local machine
scp backfill_boxscores.sh root@your-vps:/opt/oddsmash/ingestors/

# Make executable (if not already)
chmod +x backfill_boxscores.sh

# Run in background with nohup
nohup ./backfill_boxscores.sh > backfill.log 2>&1 &

# Monitor progress
tail -f backfill.log
tail -f /opt/oddsmash/logs/nba_daily_boxscores.log
```

## What Happens During Backfill

1. **Queries `nba_games_hr`** for games in the specified date range
2. **Fetches 3 API endpoints** for each game:
   - BoxScoreTraditionalV3 (traditional stats + fouls)
   - BoxScorePlayerTrackV3 (tracking data)
   - BoxScoreAdvancedV3 (advanced stats)
3. **Merges all data** into a single record per player per game
4. **Auto-syncs missing players** from NBA API if needed
5. **Upserts to database** (updates existing records, inserts new ones)

## Monitoring Progress

```bash
# On VPS

# Watch live log
tail -f /opt/oddsmash/logs/nba_daily_boxscores.log

# Check how many games processed
grep "Successfully ingested" /opt/oddsmash/logs/nba_daily_boxscores.log | tail -20

# Check for errors
grep "ERROR" /opt/oddsmash/logs/nba_daily_boxscores.log | tail -20
```

## Rate Limiting

The script has built-in rate limiting (0.6 seconds between API calls by default). 

For faster processing, you can adjust:

```bash
PYTHONPATH=/opt/oddsmash /opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/nba_player_gamelogs_daily.py \
  --start-date 2024-10-01 \
  --end-date 2024-10-31 \
  --rate-limit 0.3
```

**⚠️ Warning**: Setting rate limit too low may trigger NBA API throttling.

## Estimated Time

- **Single month**: ~10-15 minutes (assuming ~100 games/month)
- **Full season**: ~1-2 hours (assuming ~1,230 games/season)
- **Both seasons**: ~3-4 hours total

## Verification

After backfilling, verify the new columns are populated:

```sql
-- Check for new columns in recent games
SELECT 
  game_date,
  player_id,
  fouls,
  passes,
  usage_pct,
  efg_pct,
  off_rating,
  pie
FROM nba_player_box_scores
WHERE game_date >= '2024-10-01'
ORDER BY game_date DESC
LIMIT 10;

-- Count non-null values for new columns
SELECT 
  COUNT(*) as total_records,
  COUNT(fouls) as has_fouls,
  COUNT(passes) as has_passes,
  COUNT(usage_pct) as has_usage,
  COUNT(efg_pct) as has_efg
FROM nba_player_box_scores
WHERE game_date >= '2024-10-01';
```

## Troubleshooting

### "No box scores fetched"
- Make sure `nba_games_hr` table is populated with game schedule
- Run `nba_games_daily_ingestor.py` first if needed

### "Player ID not found" errors
- The script auto-syncs missing players from NBA API
- If it persists, check the player actually exists in NBA API

### API rate limiting
- Increase `--rate-limit` value (e.g., 1.0 or 1.5)
- Process smaller date ranges

### Script crashes mid-backfill
- Just re-run with the same date range
- Upsert logic will skip already-processed games safely









