# NBA Daily Box Score Ingestion

## Overview

This system automatically ingests NBA traditional box scores into your Supabase database every morning.

## Components

### 1. Core Scripts

- **`nba_box_score_traditional.py`** - Fetches box scores from NBA API, processes data
- **`ingest_daily_boxscores.py`** - Main ingestion script that loads data into Supabase
- **`run_daily_boxscores.sh`** - Bash wrapper for cron/systemd

### 2. Database Tables

The script populates two tables:

#### `nba_player_box_scores`
Traditional box score stats for each player in each game.

**Key columns:**
- `game_id`, `player_id`, `team_id`, `opponent_team_id`
- `home_away`, `minutes`
- Stats: `pts`, `reb`, `ast`, `stl`, `blk`, `fgm`, `fga`, etc.
- Derived: `dd2` (double-double), `td3` (triple-double)
- Metadata: `game_date`, `season`, `season_type`

**Conflict resolution:** `(game_id, player_id)` - Upserts on conflict

#### `game_players_out`
Players who didn't play (DNP, injury, etc.)

**Columns:**
- `game_id`, `player_id`, `team_id`, `reason`

**Conflict resolution:** `(game_id, player_id)` - Upserts on conflict

## Setup

### Prerequisites

1. **Environment variables** in `/opt/oddsmash/.env`:
```bash
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_SERVICE_ROLE_KEY=your-service-role-key
```

2. **Schedule CSV** - Must have:
   - `nba_schedule_2025_26.csv` (or adjust `--schedule` flag)
   - Columns: `game_id`, `home_team_id`, `away_team_id`, `game_date`, `season`, `season_type`

3. **Python environment**:
```bash
cd /opt/oddsmash/oddsmash-backend
python3 -m venv venv
source venv/bin/activate
pip install pandas nba-api python-dotenv loguru supabase
```

### Option A: Systemd Timer (Recommended)

1. **Copy service files:**
```bash
sudo cp systemd/nba-daily-boxscores.service /etc/systemd/system/
sudo cp systemd/nba-daily-boxscores.timer /etc/systemd/system/
```

2. **Enable and start timer:**
```bash
sudo systemctl daemon-reload
sudo systemctl enable nba-daily-boxscores.timer
sudo systemctl start nba-daily-boxscores.timer
```

3. **Check status:**
```bash
# Check timer status
sudo systemctl status nba-daily-boxscores.timer

# View recent logs
sudo journalctl -u nba-daily-boxscores -n 50 --no-pager

# List all timers
sudo systemctl list-timers --all
```

4. **Manual trigger:**
```bash
sudo systemctl start nba-daily-boxscores.service
```

### Option B: Cron Job

```bash
# Add to crontab
crontab -e

# Run daily at 8:00 AM UTC
0 8 * * * /opt/oddsmash/oddsmash-backend/nba/run_daily_boxscores.sh >> /opt/oddsmash/logs/nba_boxscores_cron.log 2>&1
```

## Usage

### Manual Runs

```bash
cd /opt/oddsmash/oddsmash-backend/nba
source ../venv/bin/activate

# Ingest yesterday's games (default)
python ingest_daily_boxscores.py --delete-existing

# Ingest specific date
python ingest_daily_boxscores.py --target-date 2025-02-19 --delete-existing

# Custom season/schedule
python ingest_daily_boxscores.py \
    --schedule nba_schedule_2024_25.csv \
    --season 2024-25 \
    --target-date 2025-01-15 \
    --delete-existing

# Save CSVs for debugging (in addition to DB insert)
python ingest_daily_boxscores.py \
    --target-date 2025-02-19 \
    --save-csv-dir ./nba/daily_exports \
    --delete-existing
```

### Using the Bash Wrapper

```bash
# Make executable
chmod +x run_daily_boxscores.sh

# Ingest yesterday (with delete)
./run_daily_boxscores.sh

# Ingest specific date (with delete)
./run_daily_boxscores.sh 2025-02-19

# Don't delete existing rows
./run_daily_boxscores.sh --no-delete

# Specific date without delete
./run_daily_boxscores.sh 2025-02-19 --no-delete
```

## Command-Line Options

| Flag | Default | Description |
|------|---------|-------------|
| `--schedule` | `nba_schedule_2025_26.csv` | Schedule CSV path |
| `--season` | `2025-26` | Season label |
| `--target-date` | Yesterday UTC | Date to ingest (YYYY-MM-DD) |
| `--save-csv-dir` | None | Optional CSV export directory |
| `--delete-existing` | False | Delete existing rows before upsert |
| `--rate-limit` | 0.6 | Seconds between NBA API calls |
| `--chunk-size` | 500 | Upsert batch size |

## Logging

Logs are written to multiple locations:

1. **Loguru file:** `/opt/oddsmash/logs/nba_daily_boxscores.log`
   - Rotation: 10 MB
   - Retention: 7 days

2. **Systemd journal:** `journalctl -u nba-daily-boxscores`

3. **Cron log:** `/opt/oddsmash/logs/nba_boxscores_cron.log` (if using cron)

## Data Flow

```
1. NBA API (BoxScoreTraditionalV3)
   ↓
2. nba_box_score_traditional.py
   - Fetches game data
   - Parses minutes (MM:SS → decimal)
   - Extracts players_out
   ↓
3. ingest_daily_boxscores.py
   - Enriches with schedule metadata
   - Calculates home_away, opponent_team_id
   - Computes dd2, td3 flags
   - Cleans pandas types (dates, NaN, etc.)
   ↓
4. Supabase
   - Chunks into batches of 500
   - Upserts to nba_player_box_scores
   - Upserts to game_players_out
```

## Maintenance

### Backfill Historical Data

```bash
# Backfill a date range
for date in 2025-{01..02}-{01..28}; do
    echo "Processing $date..."
    python ingest_daily_boxscores.py \
        --target-date "$date" \
        --delete-existing \
        --rate-limit 0.8
    sleep 2
done
```

### Cleanup Script (Future)

You mentioned creating a cleanup script later. Here are common scenarios:

1. **Remove duplicates:**
```sql
DELETE FROM nba_player_box_scores a
USING nba_player_box_scores b
WHERE a.id > b.id
  AND a.game_id = b.game_id
  AND a.player_id = b.player_id;
```

2. **Recalculate derived fields:**
```sql
UPDATE nba_player_box_scores
SET dd2 = (
  (CASE WHEN pts >= 10 THEN 1 ELSE 0 END) +
  (CASE WHEN reb >= 10 THEN 1 ELSE 0 END) +
  (CASE WHEN ast >= 10 THEN 1 ELSE 0 END) +
  (CASE WHEN stl >= 10 THEN 1 ELSE 0 END) +
  (CASE WHEN blk >= 10 THEN 1 ELSE 0 END)
) >= 2;
```

3. **Delete test data:**
```sql
DELETE FROM nba_player_box_scores WHERE game_date = '2025-02-20';
```

## Troubleshooting

### No games found
- Check that `game_date` in schedule CSV matches the target date
- Ensure `season` matches (e.g., `2025-26` not `2024-25`)

### API rate limiting
- Increase `--rate-limit` to 1.0 or higher
- NBA API has soft limits (~600 requests/hour)

### Supabase connection errors
- Verify `/opt/oddsmash/.env` has correct credentials
- Check `SUPABASE_SERVICE_ROLE_KEY` (not anon key)
- Ensure VPS can reach Supabase (firewall/network)

### Missing schedule CSV
```bash
# Generate schedule CSV using nba_schedule_v2.py
cd /opt/oddsmash/oddsmash-backend/nba
python nba_schedule_v2.py --season 2025-26 --out nba_schedule_2025_26.csv
```

## Performance

- **Single day:** ~30-60 seconds (10-15 games, 300-400 players)
- **Full month:** ~15-30 minutes with rate limiting
- **Database writes:** Chunked upserts (500 rows/batch) for efficiency

## Future Enhancements

- [ ] Advanced box scores (USG%, TS%, etc.)
- [ ] Play-by-play data
- [ ] Real-time updates during games
- [ ] Automated schedule CSV updates
- [ ] Slack/Discord notifications on failure
- [ ] Data validation checks









