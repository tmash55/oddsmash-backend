# Phase 1: Global EV Mirrors & Hysteresis Implementation

## ✅ Completed (October 25, 2025)

All 4 EV workers (NFL, NBA, NHL, NCAAF) have been updated with Phase 1 enhancements for unified frontend access.

---

## 🎯 What Was Implemented

### 1. **Hysteresis Thresholds**
Prevents "flapping" (rows constantly appearing/disappearing) by using asymmetric thresholds:

- **Enter Listing**: `EV >= +0.3%` (0.003)
- **Exit Listing**: `EV <= -0.1%` (-0.001)

```python
def should_list(was_listed: bool, best_case: float) -> bool:
    if was_listed:
        return best_case > EV_EXIT_THRESHOLD  # -0.1%
    else:
        return best_case >= EV_ENTER_THRESHOLD  # +0.3%
```

**Benefit**: Stable listings, reduced noise, better UX.

---

### 2. **Global Mirror Keys** (Unified Across All Sports)

New Redis keys that aggregate data from all sports:

| Key | Type | Purpose |
|-----|------|---------|
| `ev:all:v` | INT | Global version counter |
| `pub:ev:all` | PUB/SUB | Global SSE channel |
| `ev:all:sort:pregame:best` | ZSET | Top 200 pregame EV opportunities (all sports) |
| `ev:all:sort:live:best` | ZSET | Top 200 live EV opportunities (all sports) |

**Benefit**: Frontend can query a single endpoint for all sports, no client-side merging needed.

---

### 3. **Listing State Tracking**

New per-sport HASH to track which SEIDs are currently listed:

- **Key**: `ev:{sport}:listed`
- **Type**: HASH `{seid: '1'}`
- **Purpose**: Enables hysteresis logic by remembering previous state

**Benefit**: Efficient batch reads, no need for individual TTL keys.

---

### 4. **Top-K Bounding**

All ZSETs (both sport-specific and global) are capped at **200 entries** using `ZREMRANGEBYRANK`:

```python
pipe.zadd(EV_ALL_SORT_PRE, {seid: score})
pipe.zremrangebyrank(EV_ALL_SORT_PRE, 0, -(EV_ZSET_TOPK + 1))  # Keep top 200
```

**Benefit**: Bounded memory usage, predictable performance, frontend only needs top opportunities anyway.

---

### 5. **Dual Publishing**

Every EV delta is now published to **both** channels:

1. **Sport-specific**: `pub:ev:{sport}` (e.g., `pub:ev:nfl`)
2. **Global**: `pub:ev:all` (includes `sport` tag)

```json
// pub:ev:nfl
{"v": 12345, "add": [...], "upd": [...], "del": [...]}

// pub:ev:all
{"v": 67890, "sport": "nfl", "add": [...], "upd": [...], "del": [...]}
```

**Benefit**: Frontends can subscribe to either sport-specific or unified feed.

---

### 6. **Write-Through Architecture**

All writes go to **both** sport-scoped and global keys in a single pipeline:

```python
if now_listed:
    # Sport-specific ZSET
    pipe.zadd(f"ev:{sport}:sort:pregame:{mkt}:best", {seid: score})
    
    # Global mirror
    pipe.zadd("ev:all:sort:pregame:best", {seid: score})
    
    # Listing flag
    pipe.hset(f"ev:{sport}:listed", seid, '1')
```

**Benefit**: Atomic consistency, no sync lag, single source of truth.

---

## 📊 Redis Key Schema (After Phase 1)

### Per-Sport Keys (Source of Truth)
```
ev:{sport}:rows          # HASH: Full EV row data
ev:{sport}:cs            # HASH: Checksums for change detection
ev:{sport}:v             # INT: Sport version counter
ev:{sport}:listed        # HASH: Listing state {seid: '1'}
ev:{sport}:sort:pregame:{mkt}:best  # ZSET: Top 200 per market
ev:{sport}:sort:live:{mkt}:best     # ZSET: Top 200 per market
ev:{sport}:by_event:{eid}           # SET: SEIDs for event
pub:ev:{sport}           # PUB/SUB: Sport-specific SSE
```

### Global Mirror Keys (Read-Optimized)
```
ev:all:v                 # INT: Global version counter
ev:all:sort:pregame:best # ZSET: Top 200 across all sports
ev:all:sort:live:best    # ZSET: Top 200 across all sports
pub:ev:all               # PUB/SUB: Unified SSE (includes sport tag)
```

---

## 🔧 Configuration (Environment Variables)

All workers support these optional overrides:

```bash
EV_ENTER_THRESHOLD=0.003   # 0.3% - minimum EV to enter listing
EV_EXIT_THRESHOLD=-0.001   # -0.1% - minimum EV to stay listed
EV_ZSET_TOPK=200           # Max entries per ZSET
```

---

## 🚀 Deployment Status

### Updated Files
- ✅ `ev_worker_nfl.py` (810 lines, +75 from baseline)
- ✅ `ev_worker_nba.py` (810 lines, +75 from baseline)
- ✅ `ev_worker_nhl.py` (810 lines, +75 from baseline)
- ✅ `ev_worker_ncaaf.py` (810 lines, +75 from baseline)

### Systemd Services (VPS)
All services are already deployed and running:
```bash
sudo systemctl status ev-worker-nfl.service
sudo systemctl status ev-worker-nba.service
sudo systemctl status ev-worker-nhl.service
sudo systemctl status ev-worker-ncaaf.service
```

**To deploy updates**:
```bash
# Upload updated worker files to /opt/oddsmash/workers/
# Then restart services:
sudo systemctl restart ev-worker-nfl.service
sudo systemctl restart ev-worker-nba.service
sudo systemctl restart ev-worker-nhl.service
sudo systemctl restart ev-worker-ncaaf.service

# Verify:
sudo journalctl -u ev-worker-nfl -f
```

---

## 📈 Expected Behavior After Deployment

### Bootstrap Phase
Each worker will:
1. Read existing props from `props:{sport}:seen`
2. Compute EV for all existing props
3. Apply hysteresis logic to determine listing
4. Populate both sport and global ZSETs
5. Publish initial deltas to both channels

### Steady State
- Only rows with `EV >= +0.3%` appear in ZSETs
- Rows stay listed until `EV <= -0.1%` (prevents flapping)
- Top 200 opportunities per scope (pregame/live) are maintained
- Both sport-specific and global channels receive real-time updates

---

## 🧪 Testing Checklist

### 1. Verify Global Keys Exist
```bash
# Check global version
redis-cli GET ev:all:v

# Check global ZSET sizes
redis-cli ZCARD ev:all:sort:pregame:best
redis-cli ZCARD ev:all:sort:live:best

# Sample top 10 global opportunities
redis-cli ZREVRANGE ev:all:sort:pregame:best 0 9 WITHSCORES
```

### 2. Verify Listing States
```bash
# Check listing state for NFL
redis-cli HLEN ev:nfl:listed

# Sample a few SEIDs
redis-cli HGETALL ev:nfl:listed | head -20
```

### 3. Verify Dual Publishing
```bash
# Subscribe to global channel
redis-cli SUBSCRIBE pub:ev:all

# In another terminal, trigger an update (run ingestor)
# You should see messages with sport tags
```

### 4. Verify Hysteresis
```bash
# Find a SEID with EV near threshold
redis-cli HGET ev:nfl:rows <seid> | jq '.rollup.best_case'

# Check if it's listed
redis-cli HGET ev:nfl:listed <seid>

# It should only be listed if:
# - EV >= 0.003 (first time), OR
# - EV > -0.001 (if previously listed)
```

### 5. Verify Top-K Bounding
```bash
# All ZSETs should have <= 200 entries
redis-cli ZCARD ev:all:sort:pregame:best  # Should be <= 200
redis-cli ZCARD ev:nfl:sort:pregame:passing_yards:best  # Should be <= 200
```

---

## 📊 Performance Impact

### Memory
- **+4 keys** (global mirrors)
- **+4 HASHes** (listing state per sport)
- **Bounded growth**: Top-K ensures ZSETs don't grow unbounded

### Latency
- **Write latency**: +2-3 Redis commands per EV row (listing state read, global ZSET write)
- **Read latency**: **Significantly faster** for "all sports" queries (single ZREVRANGE vs 4 separate queries + merge)

### Network
- **Pub/Sub**: 2x messages per delta (sport + global), but capped at 500 SEIDs per message

---

## 🎯 Next Steps (Phase 2)

Once Phase 1 is deployed and validated:

1. **API Endpoints**:
   - `GET /api/ev/feed?sport=all&scope=pregame&limit=50`
   - `POST /api/ev/rows` (hydrate SEIDs)
   - `GET /api/sse/ev?sport=all`

2. **Per-Market Global ZSETs** (optional):
   - `ev:all:sort:pregame:{mkt}:best`
   - Ensures top-K diversity across markets

3. **Frontend Integration**:
   - Single data source for "All Sports" table
   - Client-side sport toggle (filter by `sport` field)
   - Real-time updates via `pub:ev:all` SSE

---

## 🐛 Troubleshooting

### Issue: Global ZSETs are empty
**Cause**: Workers haven't run since update.
**Fix**: Restart workers to trigger bootstrap.

### Issue: Too many rows in ZSETs (> 200)
**Cause**: `ZREMRANGEBYRANK` not working.
**Fix**: Check Redis version (requires 2.0+), verify command syntax.

### Issue: Rows flapping (appearing/disappearing)
**Cause**: Hysteresis thresholds too tight.
**Fix**: Widen thresholds via env vars:
```bash
EV_ENTER_THRESHOLD=0.005  # 0.5%
EV_EXIT_THRESHOLD=-0.002  # -0.2%
```

### Issue: Global version not incrementing
**Cause**: `EV_ALL_VERSION_KEY` not defined.
**Fix**: Verify workers have been updated with Phase 1 code.

---

## 📝 Summary

Phase 1 successfully implements:
- ✅ Hysteresis thresholds for stable listings
- ✅ Global mirror keys for unified frontend access
- ✅ Listing state tracking for efficient hysteresis
- ✅ Top-K bounding for predictable memory usage
- ✅ Dual publishing for flexible frontend subscriptions
- ✅ Write-through architecture for atomic consistency

**Result**: Frontend can now query a single `ev:all:sort:pregame:best` ZSET to get the top 200 EV opportunities across all 4 sports, with real-time updates via `pub:ev:all`, and stable listings that don't flap.

**Status**: ✅ Ready for deployment and testing.







