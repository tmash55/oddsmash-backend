# 🔄 Arbitrage Worker Migration Guide

## Overview

We're migrating from **self-calculated arbitrage** to **OddsBlaze's pre-calculated arbitrage API**. This provides better accuracy and reduces our Redis usage significantly.

## 📊 **Comparison**

| Aspect | Old Worker (`arb_worker.py`) | New Worker (`arb_worker_oddsblaze.py`) |
|--------|------------------------------|----------------------------------------|
| **Data Source** | Scans our Redis odds keys | OddsBlaze arbitrage API |
| **Calculation** | Self-calculated | Pre-calculated by OddsBlaze |
| **Redis Usage** | HIGH (scans 1000s of keys) | LOW (just writes results) |
| **Accuracy** | Good | Excellent (professional calculations) |
| **Speed** | Slow (key scanning) | Fast (single API call) |
| **Markets** | Limited to our stored odds | All markets OddsBlaze tracks |
| **Freshness** | Based on our ingestion | Real-time from OddsBlaze |

## 🎯 **Key Benefits**

### **1. Reduced Redis Load**
- **Before**: Scans 1000s of Redis keys every run
- **After**: Single API call, minimal Redis usage

### **2. Better Accuracy**
- **Before**: Simple arbitrage calculation
- **After**: Professional-grade calculations with more precision

### **3. More Markets**
- **Before**: Only markets we ingest
- **After**: All markets OddsBlaze tracks (much broader coverage)

### **4. Real-time Data**
- **Before**: Limited by our ingestion schedule
- **After**: Real-time arbitrage detection

## 🚀 **Usage**

### **Test the New Worker:**
```bash
cd Hostinger
python arb_worker_oddsblaze.py --test
```

### **Set up Cron Job:**
```bash
chmod +x setup_arb_oddsblaze_cron.sh
./setup_arb_oddsblaze_cron.sh
```

### **Test Suite:**
```bash
python test_arb_oddsblaze.py
```

## 📋 **Data Format**

The new worker maintains **compatibility** with the existing arbitrage format, so your frontend won't need changes:

```json
{
  "sport": "NFL",
  "event_id": "d02dc3b1-b919-5632-aa22-b07725ddb998",
  "description": "Josh Allen Over 275.5 vs Josh Allen Under 275.5",
  "market_key": "Player Passing Yards",
  "line": 275.5,
  "arb_percentage": 2.91,
  "over_book": "draftkings",
  "over_odds": -105,
  "over_link": "https://sportsbook.draftkings.com/...",
  "over_mobile_link": "https://mobile.draftkings.com/...",
  "over_stake_pct": 51.22,
  "under_book": "fanduel", 
  "under_odds": 110,
  "under_link": "https://sportsbook.fanduel.com/...",
  "under_mobile_link": "https://mobile.fanduel.com/...",
  "under_stake_pct": 48.78,
  "game": "BUF @ MIA",
  "start_time": "2025-09-20T20:00:00.000Z",
  "is_live": false,
  "pointer": "Hard Rock#d02dc3b1-b919-5632-aa22-b07725ddb998#...",
  "found_at": "2025-09-18T02:06:44.752Z",
  "last_seen": "2025-09-18T02:10:15.123Z",
  "source": "oddsblaze_api"
}
```

## 🔧 **Configuration**

### **Environment Variables:**
```bash
ODDSBLAZE_API_KEY=your_api_key_here
UPSTASH_REDIS_REST_URL=your_redis_url
UPSTASH_REDIS_REST_TOKEN=your_redis_token
```

### **Adjustable Settings:**
- **MIN_ARB_PCT**: Minimum arbitrage percentage (default: 0.5%)
- **TTL_SECONDS**: How long to store opportunities (default: 3 hours)
- **HTTP_TIMEOUT**: API timeout (default: 15 seconds)

## 📈 **Expected Performance**

### **Before (Old Worker):**
- Runtime: ~30-60 seconds
- Redis operations: 1000+ key scans
- CPU usage: High (calculation intensive)
- Memory usage: Moderate

### **After (New Worker):**
- Runtime: ~2-5 seconds
- Redis operations: 1 write operation
- CPU usage: Low (minimal processing)
- Memory usage: Low

## 🔄 **Migration Steps**

1. **Test new worker**: `python arb_worker_oddsblaze.py --test`
2. **Verify output format**: Check Redis key `feature:arbitrage_opportunities`
3. **Set up new cron**: `./setup_arb_oddsblaze_cron.sh`
4. **Monitor logs**: `tail -f /opt/oddsmash/logs/arb_oddsblaze.log`
5. **Disable old worker**: Remove old cron job when satisfied

## 🚨 **Important Notes**

- **Mobile Links**: New worker includes both desktop and mobile links
- **Sport Detection**: Auto-detects sport from market names
- **History Preservation**: Maintains `found_at` timestamps for tracking
- **Error Handling**: Robust error handling with detailed logging
- **Backward Compatibility**: Same Redis key and data structure

## 🎉 **Result**

Much faster, more accurate arbitrage detection with significantly reduced infrastructure load!





