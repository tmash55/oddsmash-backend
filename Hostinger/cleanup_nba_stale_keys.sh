#!/bin/bash

# NBA Props Cleanup Script
# Clears stale keys to force a fresh rebuild

echo "=== NBA Props Cleanup Script ==="
echo ""
echo "⚠️  WARNING: This will delete NBA props keys to force a clean rebuild"
echo "    The ingestor will recreate them on the next run"
echo ""
read -p "Continue? (yes/no): " CONFIRM

if [ "$CONFIRM" != "yes" ]; then
    echo "Aborted."
    exit 0
fi

# Set Redis connection (adjust if needed)
REDIS_HOST="${REDIS_HOST:-localhost}"
REDIS_PORT="${REDIS_PORT:-6379}"
REDIS_CMD="redis-cli -h $REDIS_HOST -p $REDIS_PORT"

echo ""
echo "Clearing stale keys..."

# 1. Clear ROI sort keys (most likely to have stale SIDs)
echo "1. Clearing ROI sort keys..."
$REDIS_CMD DEL $(redis-cli KEYS "props:nba:sort:roi:*" 2>/dev/null) 2>/dev/null
echo "   ✓ Cleared props:nba:sort:roi:*"

# 2. Clear props:seen to force full diff
echo "2. Clearing props:nba:seen..."
$REDIS_CMD DEL props:nba:seen 2>/dev/null
echo "   ✓ Cleared props:nba:seen"

# 3. Clear live tracking
echo "3. Clearing live tracking..."
$REDIS_CMD DEL props:nba:is_live 2>/dev/null
echo "   ✓ Cleared props:nba:is_live"

# 4. Clear event/entity indexes (will be rebuilt)
echo "4. Clearing event/entity indexes..."
$REDIS_CMD DEL $(redis-cli KEYS "props:nba:by_event:*" 2>/dev/null) 2>/dev/null
$REDIS_CMD DEL $(redis-cli KEYS "props:nba:by_entity:*" 2>/dev/null) 2>/dev/null
$REDIS_CMD DEL $(redis-cli KEYS "props:nba:by_event_mkt:*" 2>/dev/null) 2>/dev/null
echo "   ✓ Cleared event/entity indexes"

# 5. Clear alternate indexes
echo "5. Clearing alternate indexes..."
$REDIS_CMD DEL $(redis-cli KEYS "props:nba:alt_idx:*" 2>/dev/null) 2>/dev/null
echo "   ✓ Cleared alternate indexes"

# 6. Clear index hashes
echo "6. Clearing index hashes..."
$REDIS_CMD DEL props:nba:idx:eid props:nba:idx:ent props:nba:idx:mkt 2>/dev/null
echo "   ✓ Cleared index hashes"

# 7. Clear frontend ladder keys
echo "7. Clearing frontend ladder keys..."
$REDIS_CMD DEL props:nba:primary_current 2>/dev/null
$REDIS_CMD DEL props:nba:sid2primary 2>/dev/null
$REDIS_CMD DEL $(redis-cli KEYS "props:nba:players:mkt:*" 2>/dev/null) 2>/dev/null
$REDIS_CMD DEL $(redis-cli KEYS "props:nba:sids:ent:*" 2>/dev/null) 2>/dev/null
$REDIS_CMD DEL $(redis-cli KEYS "props:nba:player:*" 2>/dev/null) 2>/dev/null
echo "   ✓ Cleared frontend ladder keys"

echo ""
echo "=== Cleanup Complete ==="
echo ""
echo "NEXT STEPS:"
echo "1. Restart the NBA ingestor: systemctl restart nba_oddsblaze_ingestor"
echo "   (or run manually: python3 /path/to/ingestor_nba_oddsblaze_new.py --test)"
echo "2. Wait 1-2 minutes for data to populate"
echo "3. Check frontend for updated player props"
echo ""
echo "NOTE: props:nba:rows:prim and props:nba:rows:alt:* were NOT deleted"
echo "      If you need to clear those too, run:"
echo "      redis-cli DEL props:nba:rows:prim"
echo "      redis-cli DEL \$(redis-cli KEYS 'props:nba:rows:alt:*')"

