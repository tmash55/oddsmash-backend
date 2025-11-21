# Alternate Stream Implementation - NFL EV Worker

## 🎯 Overview

This implementation fixes the EV calculation issue where different books were being compared at different line values (e.g., DraftKings 15.5 yards vs FanDuel 2.5 yards), leading to incorrect EV percentages like 162%.

## ✅ What Changed

### 1. **Ingestor** (`ingestor_nfl_oddsblaze_new.py`)
- **Added**: Alternate stream publishing (`props:nfl:alt:x`)
- **When**: Every time alternate lines change for a SID (checksum-based detection)
- **How**: Granular per-SID entries added to pipeline (lines 657-667)
- **Payload**: `{sid, ts, scope}` (~100 bytes per entry)

### 2. **EV Worker** (`ev_worker_nfl.py`)
- **Changed**: Now consumes from `props:nfl:alt:x` instead of `props:nfl:x`
- **New Function**: `compute_ev_from_alternate_lines()` (lines 412-647)
  - Fetches full alternate lines structure from `props:nfl:rows:alt:{sid}`
  - Groups books by **specific line value** (e.g., all books offering 2.5, all offering 15.5)
  - Computes EV **per line value** (apples-to-apples comparison)
  - Requires ≥2 books at the same line for EV calculation
- **New Function**: `process_alternate_sids()` (lines 899-938)
  - Batch fetches alternate lines using Redis pipeline
  - Processes each family structure
  - Returns EV rows for all valid line/book combinations
- **Updated**: Consumer group now uses `evcg_alt:nfl`
- **Updated**: Bootstrap processes alternate lines instead of primary rows

## 🔄 Data Flow

### Before (Incorrect):
```
Ingestor → props:nfl:x (primary lines only)
           ↓
EV Worker → Reads primary rows
           → Compares DraftKings 15.5 vs FanDuel 2.5 ❌
           → Generates 162% EV (nonsense)
```

### After (Correct):
```
Ingestor → props:nfl:alt:x (alternate line changes)
           ↓
EV Worker → Reads full alternate lines
           → Groups by line value:
              - 2.5: [FanDuel, BetMGM]
              - 15.5: [DraftKings, Caesars]
           → Computes EV per group ✅
           → Generates accurate EV percentages
```

## 📊 Example

### Alternate Lines Structure (from Redis):
```json
{
  "eid": "1c6271e9-d078-5f30-a1e6-1540f1a58a43",
  "ent": "player:12345",
  "mkt": "passing_yards",
  "lines": [
    {
      "ln": 2.5,
      "books": {
        "fanduel": {"over": {"price": -110}, "under": {"price": -110}},
        "betmgm": {"over": {"price": -105}, "under": {"price": -115}}
      }
    },
    {
      "ln": 15.5,
      "books": {
        "draftkings": {"over": {"price": -120}, "under": {"price": +100}},
        "caesars": {"over": {"price": -115}, "under": {"price": -105}}
      }
    }
  ]
}
```

### EV Computation:
1. **Line 2.5**: Compare FanDuel vs BetMGM (both at 2.5)
   - Compute fair probability from both books
   - Calculate EV for each book's odds
   - Result: FanDuel Over +0.5%, BetMGM Over +1.2%

2. **Line 15.5**: Compare DraftKings vs Caesars (both at 15.5)
   - Compute fair probability from both books
   - Calculate EV for each book's odds
   - Result: DraftKings Over -2.1%, Caesars Over +0.8%

## 🚀 Deployment

### 1. Upload Updated Files
```bash
scp Hostinger/ingestor_nfl_oddsblaze_new.py root@your-vps:/opt/oddsmash/
scp Hostinger/ev_worker_nfl.py root@your-vps:/opt/oddsmash/
```

### 2. Restart Services
```bash
ssh root@your-vps

# Restart ingestor (to start publishing to alternate stream)
# (Assuming you have a cron job or service running it)
pkill -f ingestor_nfl_oddsblaze_new.py

# Restart EV worker
systemctl restart ev-worker-nfl.service

# Check logs
tail -f /opt/oddsmash/logs/ev_worker_nfl.log
```

### 3. Verify Alternate Stream
```bash
# Check if alternate stream exists and has entries
redis-cli -u $REDIS_URL XLEN props:nfl:alt:x

# Read latest entries
redis-cli -u $REDIS_URL XREVRANGE props:nfl:alt:x + - COUNT 5

# Check EV worker consumer group
redis-cli -u $REDIS_URL XINFO GROUPS props:nfl:alt:x
```

## 🧪 Testing Commands

### 1. Check Alternate Stream Activity
```bash
# Monitor alternate stream in real-time
redis-cli -u $REDIS_URL --csv XREAD BLOCK 0 STREAMS props:nfl:alt:x $
```

### 2. Verify EV Rows
```bash
# Get a sample EV row
redis-cli -u $REDIS_URL HGETALL ev:nfl:rows | head -20

# Check EV counts
redis-cli -u $REDIS_URL HLEN ev:nfl:rows

# Check global EV ZSET
redis-cli -u $REDIS_URL ZREVRANGE ev:all:sort:pregame:best 0 10 WITHSCORES
```

### 3. Sample Alternate Lines
```bash
# Get a SID from props:seen
SID=$(redis-cli -u $REDIS_URL SRANDMEMBER props:nfl:seen)

# Fetch its alternate lines
redis-cli -u $REDIS_URL GET "props:nfl:rows:alt:$SID" | jq .
```

### 4. Monitor EV Worker Logs
```bash
# Real-time log monitoring
ssh root@your-vps "tail -f /opt/oddsmash/logs/ev_worker_nfl.log"

# Look for these log messages:
# - "Starting alternate stream consumer: group=evcg_alt:nfl"
# - "Computed X EV rows from Y alternate SIDs"
# - "EV write: add=X upd=Y del=Z"
```

## 📈 Performance Metrics

### Expected Behavior:
- **Ingestor**: +7 lines per SID (alternate stream publish in pipeline)
- **Stream Entries**: ~100 bytes per SID change
- **EV Worker**: 
  - Batch fetches (1 pipeline per 256 SIDs)
  - Processes ~5-10 lines per SID on average
  - Generates 2 EV rows (over/under) per book/line combination

### Redis Usage:
- **Alternate Stream**: ~200K entries max (trimmed)
- **Storage**: ~20MB for stream
- **Writes**: Same as before (diff-based, checksummed)

## ⚠️ Important Notes

1. **Bootstrap**: On first run, the worker will process all existing SIDs from `props:nfl:seen` and fetch their alternate lines. This may take 5-10 minutes for ~4000 props.

2. **Consumer Group**: The worker uses a new consumer group `evcg_alt:nfl`. The old `evcg:nfl` group is no longer used.

3. **Backward Compatibility**: The primary stream (`props:nfl:x`) is still published for the odds screen. This change only affects EV computation.

4. **Line Requirement**: EV is only computed for lines where ≥2 books offer odds. Single-book lines are skipped.

## 🐛 Troubleshooting

### Issue: No EV rows being generated
```bash
# Check if alternate stream has entries
redis-cli -u $REDIS_URL XLEN props:nfl:alt:x

# If 0, run ingestor once to populate
python3 /opt/oddsmash/ingestor_nfl_oddsblaze_new.py

# Check worker logs for errors
tail -100 /opt/oddsmash/logs/ev_worker_nfl.log
```

### Issue: Worker not consuming stream
```bash
# Check consumer group exists
redis-cli -u $REDIS_URL XINFO GROUPS props:nfl:alt:x

# Check worker is running
systemctl status ev-worker-nfl.service

# Check for pending messages
redis-cli -u $REDIS_URL XPENDING props:nfl:alt:x evcg_alt:nfl
```

### Issue: EV values still look wrong
```bash
# Get a sample EV row and inspect devig inputs
redis-cli -u $REDIS_URL HGETALL ev:nfl:rows | grep -A 50 "nfl:"

# Check that books at the same line are being compared
# Look for "devig.inputs" in the EV row JSON
```

## ✅ Success Criteria

After deployment, you should see:
1. ✅ Alternate stream (`props:nfl:alt:x`) has entries
2. ✅ EV worker logs show "Computed X EV rows from Y alternate SIDs"
3. ✅ EV rows in `ev:nfl:rows` have reasonable percentages (mostly -5% to +5%)
4. ✅ No more 162% EV outliers
5. ✅ Global EV ZSET (`ev:all:sort:pregame:best`) has entries with scores 0.001-0.05 (0.1%-5%)

## 📞 Support

If you encounter issues:
1. Check logs: `/opt/oddsmash/logs/ev_worker_nfl.log`
2. Verify stream: `redis-cli XLEN props:nfl:alt:x`
3. Check consumer group: `redis-cli XINFO GROUPS props:nfl:alt:x`
4. Restart worker: `systemctl restart ev-worker-nfl.service`







