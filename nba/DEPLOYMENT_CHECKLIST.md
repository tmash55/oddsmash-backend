# NBA Daily Box Score Ingestion - VPS Deployment Checklist

## 🚀 Quick Start (Copy-Paste for VPS)

### 1. Initial Setup

```bash
# SSH into your VPS
ssh ubuntu@your-vps-ip

# Navigate to project directory
cd /opt/oddsmash/oddsmash-backend

# Ensure venv has required packages
source venv/bin/activate
pip install pandas nba-api python-dotenv loguru supabase

# Create logs directory
sudo mkdir -p /opt/oddsmash/logs
sudo chown ubuntu:ubuntu /opt/oddsmash/logs
```

### 2. Verify Environment Variables

```bash
# Check .env file exists and has correct variables
cat /opt/oddsmash/.env | grep -E "SUPABASE_URL|SUPABASE_SERVICE_ROLE_KEY"

# Should output:
# SUPABASE_URL=https://xxxxx.supabase.co
# SUPABASE_SERVICE_ROLE_KEY=eyJhbGc...
```

If missing, add them:
```bash
nano /opt/oddsmash/.env

# Add these lines:
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_SERVICE_ROLE_KEY=your-service-role-key-here
```

### 3. Test Manual Run

```bash
cd /opt/oddsmash/oddsmash-backend/nba

# Test for a recent date (replace with actual game date)
python ingest_daily_boxscores.py \
    --schedule nba_schedule_2025_26.csv \
    --season 2025-26 \
    --target-date 2025-02-20 \
    --delete-existing

# Check logs
tail -f /opt/oddsmash/logs/nba_daily_boxscores.log
```

Expected output:
```
========================================
NBA Daily Box Score Ingestion
Target Date: 2025-02-20
Season: 2025-26
========================================
[1/12] Fetching game 0022500123
[2/12] Fetching game 0022500124
...
Saved 387 rows → traditional_raw.csv
Saved 24 out-status rows → traditional_players_out.csv
Upserting 387 rows into nba_player_box_scores
Upserting 24 rows into game_players_out
✅ Successfully ingested box scores for 2025-02-20
```

### 4. Deploy Systemd Timer (Recommended)

```bash
# Copy service files
sudo cp /opt/oddsmash/oddsmash-backend/systemd/nba-daily-boxscores.service /etc/systemd/system/
sudo cp /opt/oddsmash/oddsmash-backend/systemd/nba-daily-boxscores.timer /etc/systemd/system/

# Update paths if needed (adjust User, WorkingDirectory, etc.)
sudo nano /etc/systemd/system/nba-daily-boxscores.service

# Reload systemd
sudo systemctl daemon-reload

# Enable timer (starts on boot)
sudo systemctl enable nba-daily-boxscores.timer

# Start timer
sudo systemctl start nba-daily-boxscores.timer

# Verify timer is active
sudo systemctl status nba-daily-boxscores.timer
```

Should show:
```
● nba-daily-boxscores.timer - NBA Daily Box Score Ingestion Timer
   Loaded: loaded (/etc/systemd/system/nba-daily-boxscores.timer; enabled)
   Active: active (waiting) since ...
   Trigger: Mon 2025-02-24 08:00:00 UTC
```

### 5. Alternative: Cron Job

```bash
# Make script executable
chmod +x /opt/oddsmash/oddsmash-backend/nba/run_daily_boxscores.sh

# Edit crontab
crontab -e

# Add this line (runs daily at 8:00 AM UTC)
0 8 * * * /opt/oddsmash/oddsmash-backend/nba/run_daily_boxscores.sh >> /opt/oddsmash/logs/nba_boxscores_cron.log 2>&1

# Save and exit (:wq in vim, Ctrl+X in nano)
```

Verify cron job:
```bash
crontab -l
```

## ✅ Verification

### Check Timer Status
```bash
# List all active timers
sudo systemctl list-timers --all | grep nba

# View recent logs
sudo journalctl -u nba-daily-boxscores -n 50 --no-pager

# Follow logs in real-time
sudo journalctl -u nba-daily-boxscores -f
```

### Manual Trigger (Test)
```bash
# Trigger service manually
sudo systemctl start nba-daily-boxscores.service

# Watch logs
sudo journalctl -u nba-daily-boxscores -f
```

### Check Database
```sql
-- In Supabase SQL Editor or psql
SELECT 
    game_date,
    COUNT(DISTINCT game_id) as games,
    COUNT(*) as player_records
FROM nba_player_box_scores
WHERE game_date >= CURRENT_DATE - INTERVAL '7 days'
GROUP BY game_date
ORDER BY game_date DESC;
```

## 🛠️ Troubleshooting

### Service fails to start
```bash
# Check service status
sudo systemctl status nba-daily-boxscores.service

# View full logs
sudo journalctl -u nba-daily-boxscores --no-pager

# Test Python path
/opt/oddsmash/oddsmash-backend/venv/bin/python --version
```

### Import errors
```bash
# Ensure all packages installed
source /opt/oddsmash/oddsmash-backend/venv/bin/activate
pip list | grep -E "nba-api|supabase|loguru|pandas"

# Reinstall if needed
pip install --upgrade nba-api supabase loguru pandas python-dotenv
```

### Schedule CSV missing
```bash
# Check if file exists
ls -lh /opt/oddsmash/oddsmash-backend/nba/nba_schedule_2025_26.csv

# Generate if missing
cd /opt/oddsmash/oddsmash-backend/nba
python nba_schedule_v2.py --season 2025-26 --out nba_schedule_2025_26.csv
```

### No games found for date
```bash
# Check what dates are in schedule
grep "2025-02-20" /opt/oddsmash/oddsmash-backend/nba/nba_schedule_2025_26.csv

# If empty, regenerate schedule or adjust --target-date
```

### Supabase connection fails
```bash
# Test connection manually
python -c "
from supabase import create_client
import os
from dotenv import load_dotenv
load_dotenv('/opt/oddsmash/.env')
url = os.getenv('SUPABASE_URL')
key = os.getenv('SUPABASE_SERVICE_ROLE_KEY')
print(f'URL: {url}')
print(f'Key: {key[:20]}...')
client = create_client(url, key)
result = client.table('nba_player_box_scores').select('count').limit(1).execute()
print(f'✅ Connection successful')
"
```

## 📋 Monitoring

### Daily Health Check Script

Create `/opt/oddsmash/scripts/check_nba_ingestion.sh`:

```bash
#!/bin/bash
# Check if yesterday's games were ingested

YESTERDAY=$(date -u -d "yesterday" +%Y-%m-%d)

RESULT=$(psql "$DATABASE_URL" -tAc "
SELECT COUNT(DISTINCT game_id) 
FROM nba_player_box_scores 
WHERE game_date = '$YESTERDAY'
")

if [ "$RESULT" -gt 0 ]; then
    echo "✅ $YESTERDAY: $RESULT games ingested"
    exit 0
else
    echo "❌ $YESTERDAY: No games found"
    exit 1
fi
```

### Add to Monitoring (Optional)

```bash
# Add to cron for daily alerts
0 10 * * * /opt/oddsmash/scripts/check_nba_ingestion.sh || echo "NBA ingestion failed" | mail -s "Alert" admin@example.com
```

## 🔄 Season Transition

When the season changes (e.g., 2025-26 → 2026-27):

1. **Generate new schedule:**
```bash
cd /opt/oddsmash/oddsmash-backend/nba
python nba_schedule_v2.py --season 2026-27 --out nba_schedule_2026_27.csv
```

2. **Update service file:**
```bash
sudo nano /etc/systemd/system/nba-daily-boxscores.service

# Change:
# --schedule nba_schedule_2026_27.csv
# --season 2026-27

sudo systemctl daemon-reload
sudo systemctl restart nba-daily-boxscores.timer
```

3. **Or update default in script:**
```bash
nano /opt/oddsmash/oddsmash-backend/nba/ingest_daily_boxscores.py

# Update parse_args() defaults:
# parser.add_argument("--schedule", default="nba_schedule_2026_27.csv", ...)
# parser.add_argument("--season", default="2026-27", ...)
```

## 📊 Expected Behavior

- **Daily runtime:** 8:00 AM UTC (3 AM EST, midnight PST)
- **Duration:** 30-90 seconds for typical game day (10-15 games)
- **Games ingested:** Previous day's games
- **Tables updated:** `nba_player_box_scores`, `game_players_out`
- **Conflict handling:** Upserts (replaces existing records)

## 🎯 Success Criteria

✅ Timer shows next trigger time
✅ Manual test run completes without errors
✅ Database has records for test date
✅ Logs written to `/opt/oddsmash/logs/nba_daily_boxscores.log`
✅ No errors in `journalctl -u nba-daily-boxscores`

---

**Last Updated:** 2025-02-23
**Maintainer:** Drew Maschoff
**Questions:** Check `/opt/oddsmash/oddsmash-backend/nba/DAILY_INGESTION_README.md` for full documentation









