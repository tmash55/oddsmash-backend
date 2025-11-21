# NBA Data Ingestion - VPS Deployment Summary

## 🎯 What We Built

A **two-script system** for NBA data ingestion with smart upserts and database-driven architecture.

### Script 1: `nba_games_daily_ingestor.py`
- **Populates:** `nba_games_hr` table
- **Runs:** Every 6 hours (or as needed)
- **Smart feature:** Only upserts games where data changed
- **Fetches:** Schedule, scores, status, attendance

### Script 2: `ingest_daily_boxscores.py`  
- **Populates:** `nba_player_box_scores`, `game_players_out`
- **Runs:** Once daily at 8 AM UTC
- **Smart feature:** Queries `nba_games_hr` for completed games only
- **Fetches:** Player stats, DNP reasons

## 🚀 Quick Deploy (Copy-Paste)

```bash
# === ON LOCAL MACHINE ===
# Upload to VPS
scp nba/nba_games_daily_ingestor.py root@your-vps:/opt/oddsmash/ingestors/
scp nba/ingest_daily_boxscores.py root@your-vps:/opt/oddsmash/ingestors/

# === ON VPS ===
ssh root@your-vps

# Install dependencies
source /opt/oddsmash/.venv/bin/activate
pip install pandas nba-api python-dotenv loguru supabase

# Create logs directory
mkdir -p /opt/oddsmash/logs

# Test Script 1 (Game Schedule)
cd /opt/oddsmash/ingestors
python nba_games_daily_ingestor.py --date 2025-11-23

# Verify in database
# SELECT * FROM nba_games_hr WHERE game_date = '2025-11-23';

# Test Script 2 (Box Scores)
python ingest_daily_boxscores.py --target-date 2025-11-23 --delete-existing

# Verify in database  
# SELECT * FROM nba_player_box_scores WHERE game_date = '2025-11-23';
```

## 📅 Setup Automation

### Option 1: Systemd (Recommended)

```bash
# Create service for game schedule
sudo nano /etc/systemd/system/nba-games-daily.service
```

Paste:
```ini
[Unit]
Description=NBA Games Schedule Sync
After=network-online.target

[Service]
Type=oneshot
User=root
WorkingDirectory=/opt/oddsmash/ingestors
Environment="PATH=/opt/oddsmash/.venv/bin:/usr/local/bin:/usr/bin:/bin"
ExecStart=/opt/oddsmash/.venv/bin/python nba_games_daily_ingestor.py
StandardOutput=journal
StandardError=journal
Restart=on-failure
```

```bash
# Create timer for game schedule
sudo nano /etc/systemd/system/nba-games-daily.timer
```

Paste:
```ini
[Unit]
Description=NBA Games Schedule Sync Timer

[Timer]
OnCalendar=*-*-* 00,06,12,18:00:00
Persistent=true

[Install]
WantedBy=timers.target
```

```bash
# Enable and start
sudo systemctl daemon-reload
sudo systemctl enable --now nba-games-daily.timer

# Update existing box score service
sudo nano /etc/systemd/system/nba-daily-boxscores.service
```

Update ExecStart line to:
```ini
ExecStart=/opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/ingest_daily_boxscores.py --delete-existing
```

```bash
# Restart box score timer
sudo systemctl daemon-reload
sudo systemctl restart nba-daily-boxscores.timer

# Check status
sudo systemctl list-timers | grep nba
```

### Option 2: Cron

```bash
crontab -e
```

Add:
```bash
# Game schedule - every 6 hours
0 */6 * * * /opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/nba_games_daily_ingestor.py >> /opt/oddsmash/logs/nba_games_cron.log 2>&1

# Box scores - daily at 8 AM UTC
0 8 * * * /opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/ingest_daily_boxscores.py --delete-existing >> /opt/oddsmash/logs/nba_boxscores_cron.log 2>&1
```

## 📊 Key Improvements Over CSV Approach

### Before (CSV-based)
```python
# ❌ Required CSV files on VPS
# ❌ CSV could be outdated
# ❌ No game status tracking
# ❌ Fetched box scores for unfinished games

python ingest_daily_boxscores.py --schedule nba_schedule_2025_26.csv
```

### After (Database-driven)
```python
# ✅ No CSV files needed
# ✅ Always current (updated every 6 hours)
# ✅ Only fetches completed games (game_status='Final')
# ✅ Smart upserts (only changed records)

python nba_games_daily_ingestor.py  # Updates game schedule
python ingest_daily_boxscores.py     # Fetches box scores for Final games
```

## 🎯 Daily Workflow

```
00:00 UTC
├─ nba_games_daily_ingestor.py runs
└─ Updates game schedule, marks in-progress games

06:00 UTC
├─ nba_games_daily_ingestor.py runs again
└─ Most games now marked "Final"

08:00 UTC
├─ ingest_daily_boxscores.py runs
└─ Fetches box scores ONLY for Final games
```

## 🔍 Verify It's Working

### Check Logs
```bash
# Game schedule
tail -f /opt/oddsmash/logs/nba_games_daily.log

# Box scores
tail -f /opt/oddsmash/logs/nba_daily_boxscores.log

# Systemd
sudo journalctl -u nba-games-daily -f
sudo journalctl -u nba-daily-boxscores -f
```

### Check Database
```sql
-- Should have games
SELECT COUNT(*) FROM nba_games_hr WHERE game_date >= CURRENT_DATE - 7;

-- Should have box scores for Final games
SELECT 
    g.game_date,
    COUNT(DISTINCT b.game_id) as games_with_boxscores,
    COUNT(b.*) as total_player_records
FROM nba_games_hr g
LEFT JOIN nba_player_box_scores b ON g.game_id = b.game_id
WHERE g.game_date >= CURRENT_DATE - 7
  AND g.game_status = 'Final'
GROUP BY g.game_date
ORDER BY g.game_date DESC;
```

## 🎁 Bonus Features

### Manual Re-sync
```bash
# Re-fetch schedule for specific date
python nba_games_daily_ingestor.py --date 2025-11-23 --force-update

# Re-fetch box scores for specific date
python ingest_daily_boxscores.py --target-date 2025-11-23 --delete-existing
```

### Backfill Historical Data
```bash
# Backfill last week of games
python nba_games_daily_ingestor.py --start-date 2025-11-16 --end-date 2025-11-23

# Then fetch box scores for each day
for date in {16..23}; do
    python ingest_daily_boxscores.py --target-date 2025-11-$date --delete-existing
    sleep 5
done
```

### Live Stats (During Games)
```bash
# Fetch box scores for in-progress games
python ingest_daily_boxscores.py --include-in-progress --target-date 2025-11-23
```

## 📋 Files Overview

| File | Purpose | Runs |
|------|---------|------|
| `nba_games_daily_ingestor.py` | Update game schedule | Every 6 hours |
| `ingest_daily_boxscores.py` | Fetch player box scores | Daily at 8 AM |
| `TWO_SCRIPT_ARCHITECTURE.md` | Full documentation | - |
| `DEPLOYMENT_SUMMARY.md` | This file | - |

## ✅ Success Criteria

After deployment, you should see:

1. **Timers active:**
```bash
$ sudo systemctl list-timers | grep nba
nba-games-daily.timer    ... 6h left
nba-daily-boxscores.timer ... 12h left
```

2. **Logs showing success:**
```
✅ Ingestion Complete
   New games inserted: 5
   Existing games updated: 7
   Unchanged games skipped: 3
```

3. **Data in database:**
```sql
-- Games table populated
nba_games_hr: 1200+ rows

-- Box scores for recent games
nba_player_box_scores: 12000+ rows (last 30 days)
```

## 🆘 Troubleshooting

### "No completed games found"
➡️ Run game schedule ingestor first:
```bash
python nba_games_daily_ingestor.py --date 2025-11-23
```

### "Failed to load schedule from database"
➡️ Check Supabase credentials in `/opt/oddsmash/.env`

### Want to skip "Final" filter
➡️ Use `--include-in-progress` flag:
```bash
python ingest_daily_boxscores.py --include-in-progress
```

---

**Architecture:** Two independent scripts  
**CSV Required:** ❌ No  
**Database:** `nba_games_hr` → `nba_player_box_scores`  
**Status:** Production Ready ✅









