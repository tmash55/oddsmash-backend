#!/bin/bash

# NBA Props Diagnostic Script
# This script helps diagnose issues with NBA props data

echo "=== NBA Props Diagnostic ==="
echo ""

# Check if Redis CLI is available
if ! command -v redis-cli &> /dev/null; then
    echo "Error: redis-cli not found"
    exit 1
fi

# Set Redis connection (adjust if needed)
REDIS_HOST="${REDIS_HOST:-localhost}"
REDIS_PORT="${REDIS_PORT:-6379}"
REDIS_CMD="redis-cli -h $REDIS_HOST -p $REDIS_PORT"

echo "1. Checking props:nba:seen..."
SEEN_COUNT=$($REDIS_CMD SCARD props:nba:seen 2>/dev/null || echo "0")
echo "   Current SIDs in props:nba:seen: $SEEN_COUNT"
echo ""

echo "2. Checking props:nba:rows:prim..."
ROWS_COUNT=$($REDIS_CMD HLEN props:nba:rows:prim 2>/dev/null || echo "0")
echo "   Current rows in props:nba:rows:prim: $ROWS_COUNT"
echo ""

echo "3. Checking ROI sort keys for player_points..."
SORT_PRE_COUNT=$($REDIS_CMD ZCARD "props:nba:sort:roi:pregame:player_points" 2>/dev/null || echo "0")
SORT_LIVE_COUNT=$($REDIS_CMD ZCARD "props:nba:sort:roi:live:player_points" 2>/dev/null || echo "0")
echo "   Pregame player_points ROI entries: $SORT_PRE_COUNT"
echo "   Live player_points ROI entries: $SORT_LIVE_COUNT"
echo ""

echo "4. Sample SIDs from player_points ROI key..."
$REDIS_CMD ZREVRANGE "props:nba:sort:roi:pregame:player_points" 0 4 WITHSCORES 2>/dev/null | head -10
echo ""

echo "5. Checking if sample SIDs exist in rows:prim..."
SAMPLE_SIDS=$($REDIS_CMD ZREVRANGE "props:nba:sort:roi:pregame:player_points" 0 2 2>/dev/null)
if [ ! -z "$SAMPLE_SIDS" ]; then
    for sid in $SAMPLE_SIDS; do
        EXISTS=$($REDIS_CMD HEXISTS props:nba:rows:prim "$sid" 2>/dev/null || echo "0")
        if [ "$EXISTS" = "1" ]; then
            echo "   ✓ SID $sid EXISTS in rows:prim"
        else
            echo "   ✗ SID $sid MISSING from rows:prim (STALE)"
        fi
    done
else
    echo "   No SIDs found in ROI key"
fi
echo ""

echo "6. Checking all ROI sort keys..."
ALL_SORT_KEYS=$($REDIS_CMD KEYS "props:nba:sort:roi:*" 2>/dev/null)
echo "   Found ROI keys:"
for key in $ALL_SORT_KEYS; do
    COUNT=$($REDIS_CMD ZCARD "$key" 2>/dev/null || echo "0")
    echo "     $key: $COUNT entries"
done
echo ""

echo "7. Checking index keys..."
IDX_EID_COUNT=$($REDIS_CMD HLEN "props:nba:idx:eid" 2>/dev/null || echo "0")
IDX_ENT_COUNT=$($REDIS_CMD HLEN "props:nba:idx:ent" 2>/dev/null || echo "0")
IDX_MKT_COUNT=$($REDIS_CMD HLEN "props:nba:idx:mkt" 2>/dev/null || echo "0")
echo "   props:nba:idx:eid: $IDX_EID_COUNT entries"
echo "   props:nba:idx:ent: $IDX_ENT_COUNT entries"
echo "   props:nba:idx:mkt: $IDX_MKT_COUNT entries"
echo ""

echo "8. Frontend ladder keys..."
PRIMARY_CURRENT_COUNT=$($REDIS_CMD HLEN "props:nba:primary_current" 2>/dev/null || echo "0")
SID2PRIMARY_COUNT=$($REDIS_CMD HLEN "props:nba:sid2primary" 2>/dev/null || echo "0")
PLAYERS_MKT_COUNT=$($REDIS_CMD SCARD "props:nba:players:mkt:player_points" 2>/dev/null || echo "0")
echo "   props:nba:primary_current: $PRIMARY_CURRENT_COUNT entries"
echo "   props:nba:sid2primary: $SID2PRIMARY_COUNT entries"
echo "   props:nba:players:mkt:player_points: $PLAYERS_MKT_COUNT players"
echo ""

echo "=== Diagnostic Complete ==="
echo ""
echo "RECOMMENDATIONS:"
if [ "$ROWS_COUNT" = "0" ]; then
    echo "⚠️  No rows in props:nba:rows:prim - ingestor may not be running or failing"
elif [ "$SORT_PRE_COUNT" -gt "$ROWS_COUNT" ]; then
    echo "⚠️  ROI sort keys have MORE entries than rows:prim - stale SIDs detected"
    echo "    Run: redis-cli DEL props:nba:sort:roi:pregame:player_points"
    echo "    Then restart the ingestor to rebuild"
elif [ "$ROWS_COUNT" -gt "0" ] && [ "$SORT_PRE_COUNT" = "0" ]; then
    echo "⚠️  Rows exist but ROI sort keys are empty - restart ingestor"
else
    echo "✓ Data looks consistent"
fi

