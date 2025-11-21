#!/bin/bash
# Monitor alternate streams in real-time

echo "=========================================="
echo "ALTERNATE STREAMS MONITOR"
echo "=========================================="
echo ""

# Initial counts
echo "Initial stream lengths:"
for sport in nfl nba nhl ncaaf; do
    len=$(redis-cli XLEN "props:${sport}:alt:x" 2>/dev/null || echo "0")
    echo "  props:${sport}:alt:x = $len"
done
echo ""

echo "Watching for new entries (Ctrl+C to stop)..."
echo "-------------------------------------------"
echo ""

# Store initial counts
declare -A prev_counts
for sport in nfl nba nhl ncaaf; do
    prev_counts[$sport]=$(redis-cli XLEN "props:${sport}:alt:x" 2>/dev/null || echo "0")
done

# Monitor loop
while true; do
    sleep 2
    
    for sport in nfl nba nhl ncaaf; do
        current=$(redis-cli XLEN "props:${sport}:alt:x" 2>/dev/null || echo "0")
        prev=${prev_counts[$sport]}
        
        if [ "$current" != "$prev" ]; then
            diff=$((current - prev))
            timestamp=$(date '+%H:%M:%S')
            echo "[$timestamp] props:${sport}:alt:x: +$diff entries (now $current total)"
            
            # Show latest entry
            latest=$(redis-cli XREVRANGE "props:${sport}:alt:x" + - COUNT 1 2>/dev/null)
            if [ -n "$latest" ]; then
                echo "           Latest: $latest"
            fi
            
            prev_counts[$sport]=$current
        fi
    done
done







