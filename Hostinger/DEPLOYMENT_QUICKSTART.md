# 🚀 Quick Deployment Guide - Alternate Stream (NFL)

## ⚡ TL;DR

```bash
# 1. Upload files
scp Hostinger/ingestor_nfl_oddsblaze_new.py root@your-vps:/opt/oddsmash/
scp Hostinger/ev_worker_nfl.py root@your-vps:/opt/oddsmash/
scp Hostinger/test_alternate_stream.sh root@your-vps:/opt/oddsmash/

# 2. SSH to VPS
ssh root@your-vps

# 3. Restart worker
systemctl restart ev-worker-nfl.service

# 4. Run ingestor once
cd /opt/oddsmash && python3 ingestor_nfl_oddsblaze_new.py

# 5. Test
/opt/oddsmash/test_alternate_stream.sh

# 6. Monitor
tail -f /opt/oddsmash/logs/ev_worker_nfl.log
```

---

## 📋 Detailed Steps

### Step 1: Upload Files (Local Machine)
```bash
cd /Users/drewmaschoff/Desktop/oddsmash-backend

scp Hostinger/ingestor_nfl_oddsblaze_new.py root@YOUR_VPS_IP:/opt/oddsmash/
scp Hostinger/ev_worker_nfl.py root@YOUR_VPS_IP:/opt/oddsmash/
scp Hostinger/test_alternate_stream.sh root@YOUR_VPS_IP:/opt/oddsmash/
```

### Step 2: SSH to VPS
```bash
ssh root@YOUR_VPS_IP
```

### Step 3: Make Test Script Executable
```bash
chmod +x /opt/oddsmash/test_alternate_stream.sh
```

### Step 4: Restart EV Worker
```bash
systemctl restart ev-worker-nfl.service
systemctl status ev-worker-nfl.service
```

**Expected Output**:
```
● ev-worker-nfl.service - NFL EV Worker
   Active: active (running) since ...
```

### Step 5: Run Ingestor (Populate Alternate Stream)
```bash
cd /opt/oddsmash
python3 ingestor_nfl_oddsblaze_new.py
```

**Expected Output**:
```
INFO: Fetching NFL props from OddsBlaze...
INFO: Normalized 4000 props from 15 books
INFO: props_upsert: add=100 upd=3900 del=0 seen_now=4000
INFO: Published 4000 SIDs to alternate stream
```

### Step 6: Run Test Script
```bash
/opt/oddsmash/test_alternate_stream.sh
```

**Expected Output**:
```
🧪 Testing Alternate Stream Implementation (NFL)
================================================

1️⃣  Checking Alternate Stream...
   ✓ Stream length: 4000 entries

2️⃣  Checking Consumer Group...
   ✓ Group: evcg_alt:nfl exists

3️⃣  Checking Alternate Lines Data...
   ✓ Alternate lines found!

4️⃣  Checking EV Rows...
   ✓ Total EV rows: 8000

5️⃣  Checking Global EV ZSETs...
   ✓ Pregame EV opportunities: 150

6️⃣  Checking EV Worker Status...
   ✓ Worker is running

✅ Test complete!
```

### Step 7: Monitor Worker Logs
```bash
tail -f /opt/oddsmash/logs/ev_worker_nfl.log
```

**Look for**:
- ✅ "Starting alternate stream consumer: group=evcg_alt:nfl"
- ✅ "Computed X EV rows from Y alternate SIDs"
- ✅ "EV write: add=X upd=Y del=Z"
- ❌ No errors or exceptions

---

## 🔍 Verification Commands

### Check Alternate Stream
```bash
redis-cli -u $UPSTASH_REDIS_REST_URL XLEN props:nfl:alt:x
# Expected: > 0 (should have entries)
```

### Check EV Rows
```bash
redis-cli -u $UPSTASH_REDIS_REST_URL HLEN ev:nfl:rows
# Expected: > 0 (should have EV rows)
```

### Check Global EV ZSET
```bash
redis-cli -u $UPSTASH_REDIS_REST_URL ZREVRANGE ev:all:sort:pregame:best 0 10 WITHSCORES
# Expected: List of SEIDs with scores 0.001-0.05
```

### Sample EV Row
```bash
redis-cli -u $UPSTASH_REDIS_REST_URL HGETALL ev:nfl:rows | head -4 | tail -1 | jq .
# Expected: JSON with reasonable EV percentages
```

---

## ⚠️ Troubleshooting

### Problem: Alternate stream is empty
**Solution**:
```bash
# Run ingestor
cd /opt/oddsmash && python3 ingestor_nfl_oddsblaze_new.py
```

### Problem: Worker not running
**Solution**:
```bash
systemctl restart ev-worker-nfl.service
journalctl -u ev-worker-nfl.service -n 50
```

### Problem: No EV rows generated
**Solution**:
```bash
# Check worker logs
tail -100 /opt/oddsmash/logs/ev_worker_nfl.log

# Check for errors
grep -i error /opt/oddsmash/logs/ev_worker_nfl.log
```

### Problem: Worker consuming but not generating EV
**Solution**:
```bash
# Check if alternate lines exist
redis-cli -u $UPSTASH_REDIS_REST_URL KEYS "props:nfl:rows:alt:*" | wc -l
# Should be > 0

# Check a sample alternate line
SID=$(redis-cli -u $UPSTASH_REDIS_REST_URL SRANDMEMBER props:nfl:seen)
redis-cli -u $UPSTASH_REDIS_REST_URL GET "props:nfl:rows:alt:$SID" | jq .
# Should show lines array with books
```

---

## ✅ Success Indicators

After 5-10 minutes, you should see:

1. ✅ **Alternate stream has entries**
   ```bash
   redis-cli XLEN props:nfl:alt:x
   # > 0
   ```

2. ✅ **Worker logs show processing**
   ```
   Computed 8000 EV rows from 100 alternate SIDs
   EV write: add=8000 upd=0 del=0
   ```

3. ✅ **EV rows exist with reasonable values**
   ```bash
   redis-cli HLEN ev:nfl:rows
   # > 1000
   ```

4. ✅ **Global ZSET has entries**
   ```bash
   redis-cli ZCARD ev:all:sort:pregame:best
   # > 50
   ```

5. ✅ **No 162% EV outliers**
   - Check sample EV rows
   - Most should be -5% to +5%

---

## 🎯 What Changed?

### Before:
- EV worker read primary rows (`props:nfl:x`)
- Compared different line values (DraftKings 15.5 vs FanDuel 2.5)
- Generated nonsensical EV (162%)

### After:
- EV worker reads alternate stream (`props:nfl:alt:x`)
- Fetches full alternate lines
- Groups books by **same line value**
- Computes accurate EV (apples-to-apples)

---

## 📞 Need Help?

1. **Check logs**: `/opt/oddsmash/logs/ev_worker_nfl.log`
2. **Run test script**: `/opt/oddsmash/test_alternate_stream.sh`
3. **Review docs**: `ALTERNATE_STREAM_IMPLEMENTATION.md`
4. **Restart worker**: `systemctl restart ev-worker-nfl.service`

---

## 🎉 Done!

Once you see EV rows being generated with reasonable percentages, the implementation is working correctly. The frontend should now display accurate EV opportunities.

**Next**: Monitor for 24 hours to ensure stability, then apply the same changes to NBA, NHL, and NCAAF workers.







