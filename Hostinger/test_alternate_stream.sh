#!/bin/bash
# Test script for alternate stream implementation

echo "🧪 Testing Alternate Stream Implementation (NFL)"
echo "================================================"
echo ""

# Load Redis credentials
source /opt/oddsmash/.env 2>/dev/null || echo "⚠️  Warning: Could not load .env file"

# Check if redis-cli is available
if ! command -v redis-cli &> /dev/null; then
    echo "❌ redis-cli not found. Please install redis-tools."
    exit 1
fi

echo "1️⃣  Checking Alternate Stream..."
echo "   Stream: props:nfl:alt:x"
ALT_LEN=$(redis-cli -u "$UPSTASH_REDIS_REST_URL" XLEN props:nfl:alt:x 2>/dev/null || echo "0")
echo "   ✓ Stream length: $ALT_LEN entries"

if [ "$ALT_LEN" -eq "0" ]; then
    echo "   ⚠️  Stream is empty. Run the ingestor to populate it."
else
    echo "   ✓ Stream has data!"
    echo ""
    echo "   Latest 3 entries:"
    redis-cli -u "$UPSTASH_REDIS_REST_URL" XREVRANGE props:nfl:alt:x + - COUNT 3 2>/dev/null | head -20
fi

echo ""
echo "2️⃣  Checking Consumer Group..."
echo "   Group: evcg_alt:nfl"
redis-cli -u "$UPSTASH_REDIS_REST_URL" XINFO GROUPS props:nfl:alt:x 2>/dev/null | grep -A 5 "evcg_alt:nfl" || echo "   ⚠️  Consumer group not created yet. Worker will create it on first run."

echo ""
echo "3️⃣  Checking Alternate Lines Data..."
echo "   Getting a random SID from props:nfl:seen..."
RANDOM_SID=$(redis-cli -u "$UPSTASH_REDIS_REST_URL" SRANDMEMBER props:nfl:seen 2>/dev/null)

if [ -n "$RANDOM_SID" ]; then
    echo "   SID: $RANDOM_SID"
    echo ""
    echo "   Fetching alternate lines..."
    ALT_DATA=$(redis-cli -u "$UPSTASH_REDIS_REST_URL" GET "props:nfl:rows:alt:$RANDOM_SID" 2>/dev/null)
    
    if [ -n "$ALT_DATA" ]; then
        echo "   ✓ Alternate lines found!"
        echo "$ALT_DATA" | jq -C '.' 2>/dev/null || echo "$ALT_DATA"
    else
        echo "   ⚠️  No alternate lines found for this SID"
    fi
else
    echo "   ⚠️  No SIDs found in props:nfl:seen"
fi

echo ""
echo "4️⃣  Checking EV Rows..."
EV_COUNT=$(redis-cli -u "$UPSTASH_REDIS_REST_URL" HLEN ev:nfl:rows 2>/dev/null || echo "0")
echo "   ✓ Total EV rows: $EV_COUNT"

if [ "$EV_COUNT" -gt "0" ]; then
    echo ""
    echo "   Sample EV row:"
    redis-cli -u "$UPSTASH_REDIS_REST_URL" HGETALL ev:nfl:rows 2>/dev/null | head -4 | tail -1 | jq -C '.' 2>/dev/null || echo "   (Could not parse)"
fi

echo ""
echo "5️⃣  Checking Global EV ZSETs..."
GLOBAL_PRE=$(redis-cli -u "$UPSTASH_REDIS_REST_URL" ZCARD ev:all:sort:pregame:best 2>/dev/null || echo "0")
GLOBAL_LIVE=$(redis-cli -u "$UPSTASH_REDIS_REST_URL" ZCARD ev:all:sort:live:best 2>/dev/null || echo "0")
echo "   ✓ Pregame EV opportunities: $GLOBAL_PRE"
echo "   ✓ Live EV opportunities: $GLOBAL_LIVE"

if [ "$GLOBAL_PRE" -gt "0" ]; then
    echo ""
    echo "   Top 5 pregame EV opportunities:"
    redis-cli -u "$UPSTASH_REDIS_REST_URL" ZREVRANGE ev:all:sort:pregame:best 0 4 WITHSCORES 2>/dev/null
fi

echo ""
echo "6️⃣  Checking EV Worker Status..."
if systemctl is-active --quiet ev-worker-nfl.service 2>/dev/null; then
    echo "   ✓ Worker is running"
    echo ""
    echo "   Recent log entries:"
    tail -10 /opt/oddsmash/logs/ev_worker_nfl.log 2>/dev/null || echo "   (Could not read log file)"
else
    echo "   ⚠️  Worker is not running. Start it with: systemctl start ev-worker-nfl.service"
fi

echo ""
echo "================================================"
echo "✅ Test complete!"
echo ""
echo "📝 Next Steps:"
echo "   1. If alternate stream is empty, run: python3 /opt/oddsmash/ingestor_nfl_oddsblaze_new.py"
echo "   2. If worker is not running, start it: systemctl start ev-worker-nfl.service"
echo "   3. Monitor logs: tail -f /opt/oddsmash/logs/ev_worker_nfl.log"
echo "   4. Check for EV rows after 1-2 minutes"







