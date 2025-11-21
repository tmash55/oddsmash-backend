#!/bin/bash
# Check EV computation and threshold filtering

echo "=========================================="
echo "EV THRESHOLD ANALYSIS"
echo "=========================================="
echo ""

echo "Current Configuration:"
echo "  EV_ENTER_THRESHOLD = 0.003 (0.3%)"
echo "  EV_EXIT_THRESHOLD = -0.001 (-0.1%)"
echo ""

echo "Checking a sample of computed EV rows..."
echo "-------------------------------------------"

# Get a few EV rows and check their scores
for i in {1..10}; do
    seid=$(redis-cli HKEYS ev:nfl:rows | head -$i | tail -1)
    if [ -n "$seid" ]; then
        row=$(redis-cli HGET ev:nfl:rows "$seid")
        best_case=$(echo "$row" | jq -r '.rollup.best_case // "N/A"')
        mkt=$(echo "$row" | jq -r '.mkt // "N/A"')
        side=$(echo "$row" | jq -r '.side // "N/A"')
        echo "  $mkt $side: best_case = $best_case"
    fi
done

echo ""
echo "EV Rows Distribution:"
echo "---------------------"
total=$(redis-cli HLEN ev:nfl:rows)
listed=$(redis-cli HLEN ev:nfl:listed)
echo "  Total EV rows computed: $total"
echo "  Listed (above threshold): $listed"
echo "  Filtered out: $((total - listed))"

echo ""
echo "Listed EV Opportunities:"
echo "------------------------"
if [ "$listed" -gt "0" ]; then
    echo "Sample of listed SEIDs:"
    redis-cli HKEYS ev:nfl:listed | head -5
    echo ""
    echo "Their EV scores:"
    for seid in $(redis-cli HKEYS ev:nfl:listed | head -5); do
        row=$(redis-cli HGET ev:nfl:rows "$seid")
        best_case=$(echo "$row" | jq -r '.rollup.best_case // "N/A"')
        echo "  $seid: $best_case"
    done
else
    echo "  No EV opportunities above threshold yet!"
fi

echo ""
echo "Global ZSET Status:"
echo "-------------------"
pre=$(redis-cli ZCARD ev:all:sort:pregame:best)
live=$(redis-cli ZCARD ev:all:sort:live:best)
echo "  ev:all:sort:pregame:best: $pre entries"
echo "  ev:all:sort:live:best: $live entries"

if [ "$pre" -gt "0" ]; then
    echo ""
    echo "Top 5 EV opportunities:"
    redis-cli ZREVRANGE ev:all:sort:pregame:best 0 4 WITHSCORES
fi

echo ""
echo "=========================================="
echo "DIAGNOSIS"
echo "=========================================="
echo ""

if [ "$total" -gt "0" ] && [ "$listed" -eq "0" ]; then
    echo "⚠️  Worker is computing EV but nothing meets the 0.3% threshold"
    echo ""
    echo "Possible solutions:"
    echo "  1. Lower the threshold temporarily to see data:"
    echo "     EV_ENTER_THRESHOLD=0.001 (0.1%)"
    echo "  2. Wait for better odds/lines to appear"
    echo "  3. Check if devigging is working correctly"
elif [ "$total" -eq "0" ]; then
    echo "⚠️  No EV rows computed yet - worker may be starting up"
else
    echo "✅ Worker is functioning correctly!"
    echo "   $listed EV opportunities above threshold"
fi







