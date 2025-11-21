# VPS Deployment Instructions - NBA Daily Box Score Ingestor

## ✅ What Changed

The `ingest_daily_boxscores.py` script is now **fully self-contained** - no external file dependencies!

**Merged functionality:**
- All box score fetching logic from `nba_box_score_traditional.py` is now inside `ingest_daily_boxscores.py`
- No more import errors
- Single file to deploy and maintain

## 📦 Files to Upload to VPS

Upload these files to `/opt/oddsmash/ingestors/`:

```bash
/opt/oddsmash/ingestors/
├── nba_player_gamelogs_daily.py  # Your main ingestor (renamed from ingest_daily_boxscores.py)
└── nba_schedule_2025_26.csv       # Schedule data
```

## 🚀 Deployment Steps

### 1. Copy File to VPS

From your local machine:

```bash
# SCP the file to your VPS
scp /Users/drewmaschoff/Desktop/oddsmash-backend/nba/ingest_daily_boxscores.py \
    root@your-vps:/opt/oddsmash/ingestors/nba_player_gamelogs_daily.py

# SCP the schedule CSV
scp /Users/drewmaschoff/Desktop/oddsmash-backend/nba/nba_schedule_2025_26.csv \
    root@your-vps:/opt/oddsmash/ingestors/
```

### 2. Install Dependencies on VPS

SSH into VPS and run:

```bash
ssh root@your-vps

# Activate virtual environment
source /opt/oddsmash/.venv/bin/activate

# Install required packages
pip install pandas nba-api python-dotenv loguru supabase

# Verify installation
pip list | grep -E "pandas|nba-api|loguru|supabase|python-dotenv"
```

Expected output:
```
loguru              0.7.x
nba-api             1.x.x
pandas              2.x.x
python-dotenv       1.x.x
supabase            2.x.x
```

### 3. Verify Environment Variables

```bash
# Check .env file
cat /opt/oddsmash/.env | grep -E "SUPABASE_URL|SUPABASE_SERVICE_ROLE_KEY"
```

Should show:
```
SUPABASE_URL=https://xxxxx.supabase.co
SUPABASE_SERVICE_ROLE_KEY=eyJhbGc...
```

If missing, add them:
```bash
nano /opt/oddsmash/.env
```

### 4. Create Logs Directory

```bash
mkdir -p /opt/oddsmash/logs
chmod 755 /opt/oddsmash/logs
```

### 5. Test Run

```bash
cd /opt/oddsmash/ingestors

# Test for yesterday's games (2025-11-23)
/opt/oddsmash/.venv/bin/python nba_player_gamelogs_daily.py \
    --schedule nba_schedule_2025_26.csv \
    --season 2025-26 \
    --target-date 2025-11-23 \
    --delete-existing
```

Expected output:
```
========================================
NBA Daily Box Score Ingestion
Target Date: 2025-11-23
Season: 2025-26
========================================
2025-11-23 ... Supabase client initialized: https://...
2025-11-23 ... [1/12] Fetching game 0022500234
2025-11-23 ... [2/12] Fetching game 0022500235
...
2025-11-23 ... Fetched 387 player box scores from 12 games
2025-11-23 ... Deleting nba_player_box_scores rows for 12 game_ids
2025-11-23 ... Deleting game_players_out rows for 12 game_ids
2025-11-23 ... Upserting 387 rows into nba_player_box_scores
2025-11-23 ... Upserting 24 rows into game_players_out
2025-11-23 ... ✅ Successfully ingested box scores for 2025-11-23
```

### 6. Check Logs

```bash
# View log file
tail -f /opt/oddsmash/logs/nba_daily_boxscores.log
```

### 7. Verify Database

In Supabase SQL Editor:

```sql
-- Check if data was inserted
SELECT 
    game_date,
    COUNT(DISTINCT game_id) as games,
    COUNT(*) as player_records
FROM nba_player_box_scores
WHERE game_date = '2025-11-23'
GROUP BY game_date;

-- Should show:
-- game_date  | games | player_records
-- 2025-11-23 |   12  |      387
```

## 🔧 Setup Automation

### Option A: Systemd Timer (Recommended)

1. **Create service file:**

```bash
sudo nano /etc/systemd/system/nba-daily-boxscores.service
```

Add:
```ini
[Unit]
Description=NBA Daily Box Score Ingestion
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=root
WorkingDirectory=/opt/oddsmash/ingestors
Environment="PATH=/opt/oddsmash/.venv/bin:/usr/local/bin:/usr/bin:/bin"
ExecStart=/opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/nba_player_gamelogs_daily.py --schedule nba_schedule_2025_26.csv --season 2025-26 --delete-existing
StandardOutput=journal
StandardError=journal
SyslogIdentifier=nba-daily-boxscores
Restart=on-failure
RestartSec=60

[Install]
WantedBy=multi-user.target
```

2. **Create timer file:**

```bash
sudo nano /etc/systemd/system/nba-daily-boxscores.timer
```

Add:
```ini
[Unit]
Description=NBA Daily Box Score Ingestion Timer
Requires=nba-daily-boxscores.service

[Timer]
# Run daily at 8:00 AM UTC
OnCalendar=*-*-* 08:00:00
Persistent=true
RandomizedDelaySec=300

[Install]
WantedBy=timers.target
```

3. **Enable and start:**

```bash
sudo systemctl daemon-reload
sudo systemctl enable nba-daily-boxscores.timer
sudo systemctl start nba-daily-boxscores.timer

# Check status
sudo systemctl status nba-daily-boxscores.timer
sudo systemctl list-timers | grep nba
```

4. **Manual trigger for testing:**

```bash
sudo systemctl start nba-daily-boxscores.service
sudo journalctl -u nba-daily-boxscores -f
```

### Option B: Cron Job

```bash
crontab -e

# Add this line (runs daily at 8:00 AM UTC)
0 8 * * * /opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/nba_player_gamelogs_daily.py --schedule /opt/oddsmash/ingestors/nba_schedule_2025_26.csv --season 2025-26 --delete-existing >> /opt/oddsmash/logs/nba_cron.log 2>&1
```

## 📊 Command Line Options

```bash
# Default: Ingest yesterday's games with delete
python nba_player_gamelogs_daily.py --delete-existing

# Specific date
python nba_player_gamelogs_daily.py --target-date 2025-11-23 --delete-existing

# Different season
python nba_player_gamelogs_daily.py \
    --schedule nba_schedule_2024_25.csv \
    --season 2024-25 \
    --target-date 2025-01-15 \
    --delete-existing

# Slower rate limiting (if hitting API limits)
python nba_player_gamelogs_daily.py \
    --target-date 2025-11-23 \
    --rate-limit 1.0 \
    --delete-existing
```

## 🔍 Monitoring & Troubleshooting

### Check if script is running

```bash
ps aux | grep nba_player_gamelogs_daily
```

### View logs

```bash
# Application logs
tail -n 100 /opt/oddsmash/logs/nba_daily_boxscores.log

# Systemd logs
sudo journalctl -u nba-daily-boxscores -n 50 --no-pager

# Follow live
sudo journalctl -u nba-daily-boxscores -f
```

### Common Issues

**Issue: ModuleNotFoundError**
```bash
# Solution: Install missing packages
source /opt/oddsmash/.venv/bin/activate
pip install pandas nba-api python-dotenv loguru supabase
```

**Issue: Schedule CSV not found**
```bash
# Solution: Use absolute path
python nba_player_gamelogs_daily.py \
    --schedule /opt/oddsmash/ingestors/nba_schedule_2025_26.csv
```

**Issue: Supabase connection error**
```bash
# Solution: Check environment variables
cat /opt/oddsmash/.env | grep SUPABASE
```

**Issue: No games found**
```bash
# Solution: Check schedule CSV has games for that date
grep "2025-11-23" /opt/oddsmash/ingestors/nba_schedule_2025_26.csv
```

## ✅ Verification Checklist

- [ ] File uploaded to VPS at `/opt/oddsmash/ingestors/nba_player_gamelogs_daily.py`
- [ ] Schedule CSV uploaded to `/opt/oddsmash/ingestors/nba_schedule_2025_26.csv`
- [ ] Dependencies installed in `/opt/oddsmash/.venv`
- [ ] Environment variables set in `/opt/oddsmash/.env`
- [ ] Logs directory created at `/opt/oddsmash/logs`
- [ ] Test run successful for 2025-11-23
- [ ] Database has records in `nba_player_box_scores` table
- [ ] Systemd timer enabled (or cron job added)
- [ ] Next run scheduled and showing in `systemctl list-timers`

## 🎯 What This Script Does

1. **Loads schedule** from CSV for target date
2. **Fetches box scores** from NBA API for all games on that date
3. **Enriches data** with schedule metadata (home/away, opponent, etc.)
4. **Calculates stats** (double-doubles, triple-doubles, minutes decimal)
5. **Deletes existing** records for that date (if --delete-existing flag)
6. **Upserts to Supabase** in chunks of 500 rows
7. **Logs everything** to file and systemd journal

## 📝 Database Tables

### nba_player_box_scores
- Primary key: `(game_id, player_id)`
- Contains: Traditional stats, derived fields (dd2, td3)
- Upsert conflict: Replaces existing records

### game_players_out
- Primary key: `(game_id, player_id)`
- Contains: DNP reasons (injury, rest, etc.)
- Upsert conflict: Replaces existing records

---

**Last Updated:** 2025-11-23
**File:** `ingest_daily_boxscores.py` → `nba_player_gamelogs_daily.py`
**Status:** Production Ready ✅









