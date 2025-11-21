# NBA Data Ingestion - Two-Script Architecture

## 🏗️ System Overview

The NBA data ingestion system uses **two independent scripts** that work together:

```
┌────────────────────────────┐
│ nba_games_daily_ingestor.py│  ◄── Script 1: Game Schedule
└─────────────┬──────────────┘
              │
              ▼
       ┌─────────────┐
       │nba_games_hr │  ◄── Source of Truth
       └──────┬──────┘
              │
              ▼
┌──────────────────────────────┐
│ ingest_daily_boxscores.py    │  ◄── Script 2: Box Scores
└──────────────┬───────────────┘
               │
               ▼
        ┌─────────────────────┐
        │nba_player_box_scores│
        │game_players_out     │
        └─────────────────────┘
```

## 📋 Script 1: Game Schedule (`nba_games_daily_ingestor.py`)

### Purpose
Keeps the `nba_games_hr` table up-to-date with game schedule and status.

### What It Does
1. Fetches game data from NBA Live API
2. Compares with existing database records
3. **Only upserts games where data changed** (smart diffing)
4. Tracks: scores, status, attendance, overtime, venue

### When to Run
- **Multiple times per day** (every 6-12 hours)
- During game days: More frequently to catch status changes

### Key Features
✅ **Smart Upserts** - Only updates changed records
✅ **Auto-Season Detection** - Infers season from date
✅ **Status Tracking** - Updates as games go from "Scheduled" → "In Progress" → "Final"
✅ **Idempotent** - Safe to run multiple times

### Usage

```bash
# Default: Yesterday + Today (catches recent completions)
python nba_games_daily_ingestor.py

# Specific date
python nba_games_daily_ingestor.py --date 2025-11-23

# Date range
python nba_games_daily_ingestor.py --start-date 2025-11-20 --end-date 2025-11-23

# Force update all (ignore change detection)
python nba_games_daily_ingestor.py --force-update
```

### Example Output

```
==========================================
NBA Games Daily Ingestor
Date Range: 2025-11-22 to 2025-11-23
Season: auto-detect
==========================================
[2025-11-22] Found 12 games
[2025-11-23] Found 10 games
Fetched 22 total games from 2 dates
Found 20 existing games in database
Upserting 10 games (2 new, 8 updated)
==========================================
✅ Ingestion Complete
   New games inserted: 2
   Existing games updated: 8
   Unchanged games skipped: 12
   Total games processed: 22
==========================================
```

### Scheduled Execution

```bash
# Systemd timer - runs every 6 hours
OnCalendar=*-*-* 00,06,12,18:00:00

# Or cron - runs every 6 hours
0 */6 * * * /opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/nba_games_daily_ingestor.py
```

---

## 📊 Script 2: Box Scores (`ingest_daily_boxscores.py`)

### Purpose
Fetches detailed player box scores for **completed** games.

### What It Does
1. **Queries `nba_games_hr`** for completed games (game_status='Final')
2. Fetches box scores from NBA API for those games
3. Enriches with schedule metadata (home/away, opponent)
4. Calculates derived stats (double-doubles, triple-doubles)
5. Upserts to `nba_player_box_scores` and `game_players_out`

### When to Run
- **Once per day** at 8:00 AM UTC (after games finish)
- Or manually for specific dates

### Key Features
✅ **Database-Driven** - No CSV files needed, reads from `nba_games_hr`
✅ **Only Final Games** - Skips in-progress games by default
✅ **Rich Data** - Traditional stats + derived fields
✅ **Players Out Tracking** - DNP reasons (injury, rest, etc.)

### Usage

```bash
# Default: Yesterday's completed games
python ingest_daily_boxscores.py --delete-existing

# Specific date
python ingest_daily_boxscores.py --target-date 2025-11-23 --delete-existing

# Include in-progress games (live stats)
python ingest_daily_boxscores.py --include-in-progress

# Specific season
python ingest_daily_boxscores.py --season 2024-25 --target-date 2025-01-15
```

### Example Output

```
============================================================
NBA Daily Box Score Ingestion
Target Date: 2025-11-23
Season: auto-detect
Include In-Progress: False
Delete Existing: True
============================================================
Loaded 12 games from nba_games_hr table
[1/12] Fetching game 0022500234
[2/12] Fetching game 0022500235
...
Fetched 387 player box scores from 12 games
Deleting nba_player_box_scores rows for 12 game_ids
Upserting 387 rows into nba_player_box_scores
Upserting 24 rows into game_players_out
============================================================
✅ Successfully ingested box scores for 2025-11-23
============================================================
```

### Scheduled Execution

```bash
# Systemd timer - runs daily at 8 AM UTC
OnCalendar=*-*-* 08:00:00

# Or cron - runs daily at 8 AM UTC
0 8 * * * /opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/ingest_daily_boxscores.py --delete-existing
```

---

## 🔄 Complete Daily Workflow

### Timeline

```
00:00 UTC - Games still in progress
├─ nba_games_daily_ingestor.py runs
├─ Updates in-progress games with current scores
│
06:00 UTC - Most games finished
├─ nba_games_daily_ingestor.py runs again
├─ Marks games as "Final", locks in final scores
│
08:00 UTC - All games complete
├─ ingest_daily_boxscores.py runs
├─ Fetches full box scores for Final games
└─ Populates player-level stats
```

### Example: November 23, 2025

```bash
# 6 AM UTC - Update game statuses
python nba_games_daily_ingestor.py
# Result: 12 games marked "Final" in nba_games_hr

# 8 AM UTC - Fetch box scores for those 12 games
python ingest_daily_boxscores.py --delete-existing
# Result: 387 player box scores inserted for those 12 games
```

---

## 🎯 Why Two Scripts?

### 1. **Single Responsibility**
- Game schedule script: "What games exist?"
- Box score script: "What happened in those games?"

### 2. **Flexibility**
- Update schedule frequently (status changes)
- Fetch box scores once (after completion)

### 3. **Error Isolation**
- If schedule fetch fails, box scores unaffected
- If box score fetch fails, schedule data intact

### 4. **Reusability**
```python
# Other scripts can query nba_games_hr
SELECT * FROM nba_games_hr 
WHERE game_status = 'Final' 
  AND game_date = CURRENT_DATE - 1;
```

### 5. **Efficiency**
- Only fetch box scores for completed games
- Don't waste API calls on in-progress games

---

## 📦 VPS Deployment

### 1. Upload Files

```bash
# From local machine
scp nba/nba_games_daily_ingestor.py root@vps:/opt/oddsmash/ingestors/
scp nba/ingest_daily_boxscores.py root@vps:/opt/oddsmash/ingestors/
```

### 2. Install Dependencies

```bash
# SSH into VPS
ssh root@vps
source /opt/oddsmash/.venv/bin/activate
pip install pandas nba-api python-dotenv loguru supabase
```

### 3. Test Manually

```bash
cd /opt/oddsmash/ingestors

# Step 1: Populate game schedule
python nba_games_daily_ingestor.py --date 2025-11-23

# Step 2: Fetch box scores
python ingest_daily_boxscores.py --target-date 2025-11-23 --delete-existing
```

### 4. Setup Automation

#### Systemd (Recommended)

**Game Schedule Service** (`/etc/systemd/system/nba-games-daily.service`):
```ini
[Unit]
Description=NBA Games Schedule Sync
After=network-online.target

[Service]
Type=oneshot
User=root
WorkingDirectory=/opt/oddsmash/ingestors
Environment="PATH=/opt/oddsmash/.venv/bin:/usr/local/bin:/usr/bin:/bin"
ExecStart=/opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/nba_games_daily_ingestor.py
StandardOutput=journal
StandardError=journal
```

**Game Schedule Timer** (`/etc/systemd/system/nba-games-daily.timer`):
```ini
[Unit]
Description=NBA Games Schedule Sync Timer

[Timer]
OnCalendar=*-*-* 00,06,12,18:00:00
Persistent=true

[Install]
WantedBy=timers.target
```

**Box Score Service** (use existing `nba-daily-boxscores.service`):
```ini
ExecStart=/opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/ingest_daily_boxscores.py --delete-existing
```

**Enable Services:**
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now nba-games-daily.timer
sudo systemctl enable --now nba-daily-boxscores.timer
sudo systemctl list-timers | grep nba
```

#### Cron Alternative

```bash
crontab -e

# Game schedule - every 6 hours
0 */6 * * * /opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/nba_games_daily_ingestor.py >> /opt/oddsmash/logs/nba_games_cron.log 2>&1

# Box scores - daily at 8 AM UTC
0 8 * * * /opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/ingest_daily_boxscores.py --delete-existing >> /opt/oddsmash/logs/nba_boxscores_cron.log 2>&1
```

---

## 🔍 Monitoring

### Check Recent Runs

```bash
# Game schedule logs
tail -f /opt/oddsmash/logs/nba_games_daily.log

# Box score logs
tail -f /opt/oddsmash/logs/nba_daily_boxscores.log

# Systemd journal
sudo journalctl -u nba-games-daily -n 50 --no-pager
sudo journalctl -u nba-daily-boxscores -n 50 --no-pager
```

### Verify Data

```sql
-- Check game schedule is populated
SELECT 
    game_date,
    COUNT(*) as games,
    COUNT(CASE WHEN game_status = 'Final' THEN 1 END) as final_games
FROM nba_games_hr
WHERE game_date >= CURRENT_DATE - 7
GROUP BY game_date
ORDER BY game_date DESC;

-- Check box scores are populated
SELECT 
    game_date,
    COUNT(DISTINCT game_id) as games,
    COUNT(*) as player_records
FROM nba_player_box_scores
WHERE game_date >= CURRENT_DATE - 7
GROUP BY game_date
ORDER BY game_date DESC;
```

---

## 🛠️ Troubleshooting

### No Games Found

**Problem:** `ingest_daily_boxscores.py` says "No completed games found"

**Solution:**
1. Check `nba_games_hr` table has games:
```sql
SELECT * FROM nba_games_hr WHERE game_date = '2025-11-23';
```

2. If empty, run game schedule ingestor first:
```bash
python nba_games_daily_ingestor.py --date 2025-11-23
```

3. Then run box score ingestor:
```bash
python ingest_daily_boxscores.py --target-date 2025-11-23
```

### Games Not Marked Final

**Problem:** Games in `nba_games_hr` show "In Progress" but actually finished

**Solution:** Re-run game schedule ingestor:
```bash
python nba_games_daily_ingestor.py --date 2025-11-23 --force-update
```

### Want Box Scores for In-Progress Games

**Use case:** Live stats during games

```bash
python ingest_daily_boxscores.py --include-in-progress --target-date 2025-11-23
```

---

## ✅ Success Checklist

- [ ] Both scripts uploaded to VPS
- [ ] Dependencies installed
- [ ] Environment variables set in `/opt/oddsmash/.env`
- [ ] Manual test successful for both scripts
- [ ] `nba_games_hr` table populated
- [ ] `nba_player_box_scores` table populated
- [ ] Systemd timers enabled (or cron jobs added)
- [ ] Logs showing successful runs
- [ ] Database verification queries return data

---

**Last Updated:** 2025-11-23  
**Architecture:** Two independent scripts  
**Status:** Production Ready ✅









