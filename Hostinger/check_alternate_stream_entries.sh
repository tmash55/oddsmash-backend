#!/bin/bash
# Check the latest entries in alternate streams to verify format

echo "=========================================="
echo "ALTERNATE STREAM ENTRIES CHECK"
echo "=========================================="
echo ""

for sport in nfl nba nhl ncaaf; do
    stream="props:${sport}:alt:x"
    len=$(redis-cli XLEN "$stream" 2>/dev/null || echo "0")
    
    echo "=== $sport (props:${sport}:alt:x) ==="
    echo "Stream length: $len"
    
    if [ "$len" -gt "0" ]; then
        echo ""
        echo "Latest 3 entries:"
        redis-cli XREVRANGE "$stream" + - COUNT 3 2>/dev/null | while IFS= read -r line; do
            echo "  $line"
        done
        echo ""
        
        # Get one entry and check if alternate line key exists
        echo "Checking if alternate line keys exist:"
        entry=$(redis-cli XREVRANGE "$stream" + - COUNT 1 2>/dev/null)
        sid=$(echo "$entry" | grep -o 'sid [^ ]*' | cut -d' ' -f2)
        
        if [ -n "$sid" ]; then
            alt_key="props:${sport}:rows:alt:${sid}"
            exists=$(redis-cli EXISTS "$alt_key" 2>/dev/null || echo "0")
            
            if [ "$exists" = "1" ]; then
                echo "  ✓ Alternate line key exists: $alt_key"
                # Show a snippet of the data
                echo "  Data preview:"
                redis-cli GET "$alt_key" 2>/dev/null | jq -r '.lines[:2] | .[] | "    Line \(.ln): \(.books | keys | length) books"' 2>/dev/null || echo "    (Could not parse JSON)"
            else
                echo "  ✗ Alternate line key MISSING: $alt_key"
            fi
        fi
    else
        echo "  (Stream is empty)"
    fi
    echo ""
    echo "-------------------------------------------"
    echo ""
done

echo ""
echo "=========================================="
echo "WORKER STATUS"
echo "=========================================="
echo ""

for sport in nfl nba nhl ncaaf; do
    echo "=== $sport worker ==="
    
    # Check consumer group
    stream="props:${sport}:alt:x"
    echo "Consumer group info:"
    redis-cli XINFO GROUPS "$stream" 2>/dev/null | grep -A 10 "evcg:${sport}:alt" || echo "  No consumer group found"
    
    # Check EV version
    ev_version=$(redis-cli GET "ev:${sport}:v" 2>/dev/null || echo "N/A")
    echo "EV version: $ev_version"
    
    # Check EV rows
    ev_rows=$(redis-cli HLEN "ev:${sport}:rows" 2>/dev/null || echo "0")
    echo "EV rows stored: $ev_rows"
    
    echo ""
done







