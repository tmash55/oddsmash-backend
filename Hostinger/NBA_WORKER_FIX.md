# NBA Worker Issue & Fix

## 🐛 Problem Identified

The NBA EV worker had a **misleading log message** that made it appear to be reading from the wrong props key:

```python
# Old code (line 661 in ev_worker_nba.py)
logger.info("Starting bootstrap from props:nfl:seen...")  # ❌ Says "nfl" but actually uses PROPS_SEEN
```

**However**, the actual code was correct:
- The `PROPS_SEEN` variable is properly defined as `f"props:{SPORT}:seen"` where `SPORT = "nba"`
- The worker was reading from the correct `props:nba:seen` key
- Only the log message was wrong

## 🔍 Real Issue: Low EV Threshold

Looking at your logs, the NBA worker only added **14 SEIDs** to the global keys during bootstrap:

```
Published EV deltas: v_sport=998 v_all=1 add=14 upd=0 del=0
```

This means:
- ✅ The worker IS running correctly
- ✅ It processed 1,184 NBA props
- ⚠️ Only 14 met the **+0.3% EV threshold** to be listed

## ✅ Fixes Applied

### 1. Fixed Log Messages (All Workers)

Updated all 4 workers to use the variable instead of hardcoded strings:

```python
# New code (all workers)
logger.info(f"Starting bootstrap from {PROPS_SEEN}...")  # ✅ Dynamic, shows correct key
```

**Files updated:**
- `ev_worker_nfl.py` (line 661)
- `ev_worker_nba.py` (line 661)
- `ev_worker_nhl.py` (line 661)
- `ev_worker_ncaaf.py` (line 661)

## 🧪 How to Diagnose NBA Data

### Step 1: Upload and Run Diagnostic Script

```bash
# Upload diagnostic script
scp diagnose_nba_worker.sh root@srv958642:/root/

# SSH and run it
ssh root@srv958642
chmod +x diagnose_nba_worker.sh
./diagnose_nba_worker.sh
```

This will show you:
1. How many NBA props exist (`props:nba:seen`)
2. How many NBA EV rows were created (`ev:nba:rows`)
3. How many are "listed" (`ev:nba:listed`)
4. How many NBA SEIDs are in the global ZSETs
5. Sample EV values to check if they're below threshold

### Step 2: Check if NBA EV is Below Threshold

```bash
# Get a sample NBA EV row
NBA_SEID=$(redis-cli HKEYS ev:nba:rows | head -1)
redis-cli HGET ev:nba:rows "$NBA_SEID" | jq '.rollup.best_case'

# If the value is < 0.003 (0.3%), it won't be in global ZSETs
```

### Step 3: Check NBA-Specific ZSETs

```bash
# See which NBA markets have data
redis-cli KEYS "ev:nba:sort:pregame:*:best"

# Check counts
redis-cli ZCARD ev:nba:sort:pregame:player_points:best
redis-cli ZCARD ev:nba:sort:pregame:player_rebounds:best
```

## 🔧 Solutions (If NBA Data is Missing)

### Option 1: Lower the EV Threshold (Temporary)

If most NBA EV is between 0.1% - 0.3%, you can temporarily lower the threshold:

```bash
# On VPS, edit the service file
sudo nano /etc/systemd/system/ev-worker-nba.service

# Add environment variable in [Service] section:
Environment="EV_ENTER_THRESHOLD=0.001"  # 0.1% instead of 0.3%

# Reload and restart
sudo systemctl daemon-reload
sudo systemctl restart ev-worker-nba.service
```

### Option 2: Check if NBA Ingestor is Running

```bash
# Verify NBA props are being ingested
redis-cli SCARD props:nba:seen
redis-cli HLEN props:nba:rows:prim

# Check when last updated
redis-cli HGET props:nba:rows:prim $(redis-cli SRANDMEMBER props:nba:seen 1) | jq '.ts'
```

### Option 3: Manually Trigger NBA Ingestor

```bash
# If NBA props are stale, run the ingestor
cd /opt/oddsmash/ingestors
python3 ingestor_nba_oddsblaze_new.py
```

## 📊 Expected Behavior After Fix

After uploading the fixed workers and restarting:

### Logs Should Show:
```
2025-10-25 XX:XX:XX | INFO | Starting bootstrap from props:nba:seen...
2025-10-25 XX:XX:XX | INFO | Found 1184 existing props SIDs to process
2025-10-25 XX:XX:XX | INFO | Published EV deltas: v_sport=999 v_all=123 add=14 upd=0 del=0
```

### Redis Should Have:
```bash
# NBA-specific keys
redis-cli GET ev:nba:v                    # Should increment
redis-cli HLEN ev:nba:rows                # Should match props count
redis-cli HLEN ev:nba:listed              # Should show listed count

# Global keys (with NBA data)
redis-cli ZCARD ev:all:sort:pregame:best  # Should include NBA SEIDs
redis-cli ZREVRANGE ev:all:sort:pregame:best 0 -1 | grep "^nba:" | wc -l
```

## 🚀 Deployment Steps

### 1. Upload Fixed Workers

```bash
cd /Users/drewmaschoff/Desktop/oddsmash-backend/Hostinger

# Upload all 4 workers (they all got the log fix)
scp ev_worker_nfl.py root@srv958642:/opt/oddsmash/workers/
scp ev_worker_nba.py root@srv958642:/opt/oddsmash/workers/
scp ev_worker_nhl.py root@srv958642:/opt/oddsmash/workers/
scp ev_worker_ncaaf.py root@srv958642:/opt/oddsmash/workers/

# Upload diagnostic script
scp diagnose_nba_worker.sh root@srv958642:/root/
```

### 2. Restart Workers

```bash
ssh root@srv958642

# Restart all workers
sudo systemctl restart ev-worker-nfl.service
sudo systemctl restart ev-worker-nba.service
sudo systemctl restart ev-worker-nhl.service
sudo systemctl restart ev-worker-ncaaf.service

# Watch NBA worker logs
sudo journalctl -u ev-worker-nba -f
```

### 3. Run Diagnostics

```bash
# On VPS
./diagnose_nba_worker.sh
```

## 📝 Summary

**What was wrong:**
- ❌ Misleading log message said "props:nfl:seen" in NBA worker
- ✅ Actual code was correct (used `PROPS_SEEN` variable)
- ⚠️ Only 14 NBA opportunities met the +0.3% threshold

**What was fixed:**
- ✅ Updated all 4 workers to use dynamic log messages
- ✅ Created diagnostic script to check NBA data
- ✅ Provided solutions for low EV threshold issue

**Next steps:**
1. Upload fixed workers
2. Restart services
3. Run diagnostic script
4. Lower threshold if needed (most NBA EV is likely 0.1%-0.3%)







