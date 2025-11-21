#!/bin/bash
# diagnose_nba_worker.sh - Debug NBA EV worker issues

echo "🔍 NBA EV Worker Diagnostics"
echo "============================="
echo ""

echo "1️⃣ Props Keys (Source Data)"
echo "----------------------------"
echo "props:nba:seen count: $(redis-cli SCARD props:nba:seen)"
echo "props:nba:rows:prim count: $(redis-cli HLEN props:nba:rows:prim)"
echo ""

echo "Sample props SID:"
redis-cli SRANDMEMBER props:nba:seen 1
echo ""

echo "2️⃣ EV Keys (NBA-Specific)"
echo "-------------------------"
echo "ev:nba:v: $(redis-cli GET ev:nba:v)"
echo "ev:nba:rows count: $(redis-cli HLEN ev:nba:rows)"
echo "ev:nba:listed count: $(redis-cli HLEN ev:nba:listed)"
echo ""

echo "3️⃣ EV ZSETs (NBA-Specific)"
echo "---------------------------"
echo "Pregame markets with data:"
redis-cli KEYS "ev:nba:sort:pregame:*:best" | while read key; do
    count=$(redis-cli ZCARD "$key")
    if [ "$count" -gt 0 ]; then
        echo "  $key: $count"
    fi
done
echo ""

echo "Live markets with data:"
redis-cli KEYS "ev:nba:sort:live:*:best" | while read key; do
    count=$(redis-cli ZCARD "$key")
    if [ "$count" -gt 0 ]; then
        echo "  $key: $count"
    fi
done
echo ""

echo "4️⃣ Global Keys (All Sports)"
echo "---------------------------"
echo "ev:all:v: $(redis-cli GET ev:all:v)"
echo "ev:all:sort:pregame:best count: $(redis-cli ZCARD ev:all:sort:pregame:best)"
echo "ev:all:sort:live:best count: $(redis-cli ZCARD ev:all:sort:live:best)"
echo ""

echo "NBA SEIDs in global pregame ZSET:"
redis-cli ZREVRANGE ev:all:sort:pregame:best 0 -1 | grep "^nba:" | wc -l
echo ""

echo "NBA SEIDs in global live ZSET:"
redis-cli ZREVRANGE ev:all:sort:live:best 0 -1 | grep "^nba:" | wc -l
echo ""

echo "5️⃣ Sample NBA EV Rows"
echo "---------------------"
echo "Top 3 NBA EV opportunities (if any):"
redis-cli ZREVRANGE ev:all:sort:pregame:best 0 -1 WITHSCORES | grep -A1 "^nba:" | head -6
echo ""

echo "6️⃣ Check EV Thresholds"
echo "-----------------------"
echo "Checking if NBA rows are below threshold..."
echo "Sample NBA EV row (if exists):"
NBA_SEID=$(redis-cli HKEYS ev:nba:rows | head -1)
if [ -n "$NBA_SEID" ]; then
    echo "SEID: $NBA_SEID"
    redis-cli HGET ev:nba:rows "$NBA_SEID" | jq -r '.rollup.best_case' | awk '{printf "Best case EV: %.4f (%.2f%%)\n", $1, $1*100}'
    redis-cli HGET ev:nba:listed "$NBA_SEID"
else
    echo "No NBA EV rows found!"
fi
echo ""

echo "7️⃣ Worker Status"
echo "----------------"
systemctl is-active ev-worker-nba.service
echo ""

echo "Recent logs (last 5 lines):"
journalctl -u ev-worker-nba -n 5 --no-pager
echo ""

echo "✅ Diagnostics complete!"







