#!/bin/bash
# monitor_ev_workers.sh - Check EV worker health and activity

echo "🔍 EV Worker Health Monitor"
echo "============================"
echo ""

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

SPORTS=("nfl" "nba" "nhl" "ncaaf")

echo "1️⃣ Worker Service Status"
echo "------------------------"
for sport in "${SPORTS[@]}"; do
    status=$(systemctl is-active ev-worker-$sport.service)
    if [ "$status" == "active" ]; then
        echo -e "${GREEN}✓${NC} ev-worker-$sport: $status"
    else
        echo -e "${RED}✗${NC} ev-worker-$sport: $status"
    fi
done
echo ""

echo "2️⃣ Recent Worker Activity (Last Log Entry)"
echo "-------------------------------------------"
for sport in "${SPORTS[@]}"; do
    last_log=$(journalctl -u ev-worker-$sport -n 1 --no-pager 2>/dev/null | tail -1)
    if [ -n "$last_log" ]; then
        echo "[$sport] $last_log"
    else
        echo -e "${RED}[$sport] No logs found${NC}"
    fi
done
echo ""

echo "3️⃣ EV Version Keys (Should Increment)"
echo "--------------------------------------"
echo "Global: ev:all:v = $(redis-cli GET ev:all:v)"
for sport in "${SPORTS[@]}"; do
    v=$(redis-cli GET ev:$sport:v)
    echo "$sport: ev:$sport:v = $v"
done
echo ""

echo "4️⃣ Props Stream Activity (Last Entry Time)"
echo "-------------------------------------------"
for sport in "${SPORTS[@]}"; do
    # Get last entry ID from stream
    last_id=$(redis-cli XINFO STREAM props:$sport:x 2>/dev/null | grep "last-generated-id" | awk '{print $2}')
    if [ -n "$last_id" ]; then
        # Extract timestamp from ID (format: timestamp-sequence)
        ts=$(echo $last_id | cut -d'-' -f1)
        # Convert to seconds
        ts_sec=$((ts / 1000))
        # Get current time
        now=$(date +%s)
        # Calculate age
        age=$((now - ts_sec))
        
        if [ $age -lt 300 ]; then
            echo -e "${GREEN}✓${NC} props:$sport:x - Last update: ${age}s ago"
        elif [ $age -lt 600 ]; then
            echo -e "${YELLOW}⚠${NC} props:$sport:x - Last update: ${age}s ago (stale)"
        else
            echo -e "${RED}✗${NC} props:$sport:x - Last update: ${age}s ago (very stale)"
        fi
    else
        echo -e "${RED}✗${NC} props:$sport:x - No stream data"
    fi
done
echo ""

echo "5️⃣ Consumer Group Status (Pending Messages)"
echo "--------------------------------------------"
for sport in "${SPORTS[@]}"; do
    pending=$(redis-cli XINFO GROUPS props:$sport:x 2>/dev/null | grep "pending" | head -1 | awk '{print $2}')
    if [ -n "$pending" ]; then
        if [ "$pending" -eq 0 ]; then
            echo -e "${GREEN}✓${NC} evcg:$sport - Caught up (pending: $pending)"
        else
            echo -e "${YELLOW}⚠${NC} evcg:$sport - Behind (pending: $pending)"
        fi
    else
        echo -e "${RED}✗${NC} evcg:$sport - No consumer group"
    fi
done
echo ""

echo "6️⃣ Recent EV Deltas (Last 5 per sport)"
echo "---------------------------------------"
for sport in "${SPORTS[@]}"; do
    echo "[$sport]"
    journalctl -u ev-worker-$sport -n 100 --no-pager 2>/dev/null | grep "Published EV deltas" | tail -5 | sed 's/^/  /'
    echo ""
done

echo "7️⃣ Global EV Keys"
echo "-----------------"
echo "ev:all:sort:pregame:best: $(redis-cli ZCARD ev:all:sort:pregame:best) entries"
echo "ev:all:sort:live:best: $(redis-cli ZCARD ev:all:sort:live:best) entries"
echo ""

echo "✅ Monitoring complete!"
echo ""
echo "💡 Tips:"
echo "  - If workers are 'active' but no recent logs → restart workers"
echo "  - If props streams are stale → check ingestors (cron jobs)"
echo "  - If pending > 0 → workers are behind, may need more time"
echo "  - If add=0 upd=0 del=0 → no changes met threshold (normal)"







