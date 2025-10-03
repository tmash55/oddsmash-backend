# OddsBlaze Integration for Fantasy Nexus

## 🚀 Overview

This is the new odds ingestion system using OddsBlaze API, designed to replace The Odds API with a more cost-effective and flexible solution.

### ✅ What's Implemented

- **Smart prop detection**: Automatically separates player props from game props
- **Dual player ID system**: Maps OddsBlaze UUIDs to existing player IDs via name matching
- **Market-level keys**: Fast props table rendering with `odds:nfl:props:{market}:primary:pregame`
- **Event-level keys**: Game views and tools with `odds:nfl:event:{event_id}:pregame`
- **Navigation indexes**: Fast filtering with `idx:nfl:events:pregame` and `idx:nfl:props:markets`
- **Rate limiting**: 1-minute cron schedule respecting 200 RPM limit
- **Comprehensive testing**: Full test suite for validation

### 🔑 Key Structure

```
# Market-level (for props table)
odds:nfl:props:passing_yards:primary:pregame
odds:nfl:props:receiving_yards:primary:pregame
odds:nfl:props:anytime_td:primary:pregame

# Event-level (for game views)
odds:nfl:event:{event_id}:pregame

# Navigation indexes
idx:nfl:events:pregame
idx:nfl:props:markets
idx:nfl:props:passing_yards:events:pregame
```

### 📊 Data Format

**Market Keys** contain:
```json
{
  "updated_at": 1699999999,
  "events": {
    "event_123": {
      "event": {"id": "event_123", "home": "KC", "away": "BUF", "start": "2025-09-21T19:20:00Z"},
      "players": {
        "player_456": {
          "name": "Patrick Mahomes",
          "position": "QB",
          "team": "KC",
          "player_id": "00-0033873",
          "primary_line": 267.5,
          "books": {
            "draftkings": {"over": {"price": -110, "line": 267.5, "link": "..."}}
          },
          "best": {"over": {"book": "draftkings", "price": -110}},
          "metrics": {"avg_over": -112, "avg_under": -108}
        }
      }
    }
  }
}
```

## 🛠️ Setup Instructions

### 1. Environment Configuration

Add to your `.env` file:
```bash
# OddsBlaze API Settings
ODDSBLAZE_API_BASE=https://api.oddsblaze.com/v2
ODDSBLAZE_API_KEY=your_actual_api_key_here
```

### 2. Install Files

```bash
# Copy the ingestor to your VPS
scp Hostinger/ingestor_nfl_oddsblaze.py your-vps:/opt/oddsmash/ingestors/

# Copy test script  
scp Hostinger/test_oddsblaze.py your-vps:/opt/oddsmash/

# Copy cron setup script
scp Hostinger/setup_oddsblaze_cron.sh your-vps:/opt/oddsmash/
chmod +x /opt/oddsmash/setup_oddsblaze_cron.sh
```

### 3. Test the Integration

```bash
# Run comprehensive tests
cd /opt/oddsmash
python test_oddsblaze.py

# Test single run
python ingestors/ingestor_nfl_oddsblaze.py --test
```

### 4. Set Up Cron Job

```bash
# Set up 1-minute cron schedule
./setup_oddsblaze_cron.sh

# Monitor logs
tail -f /opt/oddsmash/logs/oddsblaze_cron.log
```

## 📈 Monitoring

### Log Files
- **Main logs**: `/opt/oddsmash/logs/nfl_oddsblaze.log`
- **Cron logs**: `/opt/oddsmash/logs/oddsblaze_cron.log`

### Redis Keys to Monitor
```bash
# Check if keys are being created
redis-cli --scan --pattern "odds:nfl:props:*"
redis-cli --scan --pattern "odds:nfl:event:*"
redis-cli --scan --pattern "idx:nfl:*"

# Check key content
redis-cli GET "odds:nfl:props:passing_yards:primary:pregame"
```

### Health Checks
```bash
# Check recent ingestion
redis-cli ZRANGE "idx:nfl:events:pregame" 0 -1 WITHSCORES

# Check market availability
redis-cli SMEMBERS "idx:nfl:props:markets"

# Check logs for errors
tail -100 /opt/oddsmash/logs/nfl_oddsblaze.log | grep ERROR
```

## 🎯 Frontend Integration

### Market Table (Props Screen)
```javascript
// Fetch passing yards market
const response = await fetch('/api/odds/nfl/props/passing_yards/primary/pregame');
const data = await response.json();

// Render table from data.events
data.events.forEach(event => {
  event.players.forEach(player => {
    // Each player has books, best odds, metrics
    renderPlayerRow(player);
  });
});
```

### Game Filter
```javascript
// Get available games
const games = await fetch('/api/odds/nfl/events/pregame');

// Filter by game (server-side recommended)
const filtered = await fetch(`/api/odds/nfl/props/passing_yards/primary/pregame?event_id=${eventId}`);
```

## 🔧 API Endpoints Needed

You'll want to create these API routes:

```
GET /api/odds/nfl/props/{market}/primary/{scope}
GET /api/odds/nfl/props/{market}/primary/{scope}?event_id={id}
GET /api/odds/nfl/event/{event_id}/{scope}
GET /api/odds/nfl/events/{scope}
GET /api/odds/nfl/markets
```

## 🚨 Migration Strategy

### Phase 1: Parallel Testing
1. Run OddsBlaze alongside existing system
2. Compare data quality and coverage
3. Test frontend integration

### Phase 2: Gradual Rollout
1. Switch non-critical markets first
2. Monitor performance and accuracy
3. Rollback capability ready

### Phase 3: Full Migration
1. Switch all markets to OddsBlaze
2. Deprecate old system
3. Remove old code after stability period

## 📝 Notes

### Rate Limiting
- **Current**: 200 RPM limit across all requests
- **Usage**: ~12 requests/minute (one per sportsbook per minute)
- **Headroom**: 188 requests/minute available for other features

### Cost Savings
- **Old system**: ~100 requests per event for all markets
- **New system**: 12 requests total for all markets across all events
- **Efficiency**: ~90% reduction in API calls

### Missing Features (Future)
- **Alternate lines**: Will be added in Phase 2
- **Live odds**: Currently skipped, will be added
- **Consensus data**: Will integrate vendor consensus endpoint
- **Arbitrage**: Will integrate vendor arb endpoint

## 🐛 Troubleshooting

### Common Issues

**No data in Redis keys**
- Check API key is correct
- Verify network access to api.oddsblaze.com
- Check logs for HTTP errors

**Player matching issues**
- Verify player cache is loaded
- Check normalize_name() function
- Add debug logging for unmatched players

**Cron not running**
- Check crontab: `crontab -l`
- Verify file permissions
- Check cron logs

**Memory issues**
- Monitor payload sizes in logs
- Consider sharding by market if needed
- Check Redis memory usage





