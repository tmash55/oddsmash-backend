#!/bin/bash
# Comprehensive diagnostic script for all EV workers

echo "=========================================="
echo "EV WORKERS DIAGNOSTIC"
echo "=========================================="
echo ""

# Check alternate streams exist
echo "1. ALTERNATE STREAMS STATUS"
echo "----------------------------"
for sport in nfl nba nhl ncaaf; do
    stream="props:${sport}:alt:x"
    len=$(redis-cli XLEN "$stream" 2>/dev/null || echo "0")
    echo "  $stream: $len entries"
done
echo ""

# Check props:seen sets
echo "2. PROPS SEEN SETS (Source Data)"
echo "--------------------------------"
for sport in nfl nba nhl ncaaf; do
    seen="props:${sport}:seen"
    count=$(redis-cli SCARD "$seen" 2>/dev/null || echo "0")
    echo "  $seen: $count SIDs"
done
echo ""

# Check alternate line keys exist
echo "3. SAMPLE ALTERNATE LINE KEYS"
echo "------------------------------"
for sport in nfl nba nhl ncaaf; do
    echo "  $sport:"
    # Get first SID from props:seen
    sid=$(redis-cli SRANDMEMBER "props:${sport}:seen" 2>/dev/null)
    if [ -n "$sid" ]; then
        alt_key="props:${sport}:rows:alt:${sid}"
        exists=$(redis-cli EXISTS "$alt_key" 2>/dev/null || echo "0")
        if [ "$exists" = "1" ]; then
            echo "    ✓ Sample key exists: $alt_key"
        else
            echo "    ✗ Sample key missing: $alt_key"
        fi
    else
        echo "    ✗ No SIDs in props:${sport}:seen"
    fi
done
echo ""

# Check EV versions
echo "4. EV VERSION KEYS"
echo "------------------"
for sport in nfl nba nhl ncaaf; do
    ver=$(redis-cli GET "ev:${sport}:v" 2>/dev/null || echo "N/A")
    echo "  ev:${sport}:v = $ver"
done
echo ""

# Check EV row counts
echo "5. EV ROWS STORED"
echo "-----------------"
for sport in nfl nba nhl ncaaf; do
    count=$(redis-cli HLEN "ev:${sport}:rows" 2>/dev/null || echo "0")
    echo "  ev:${sport}:rows: $count rows"
done
echo ""

# Check global ZSETs
echo "6. GLOBAL EV ZSETS"
echo "------------------"
pre_count=$(redis-cli ZCARD "ev:all:sort:pregame:best" 2>/dev/null || echo "0")
live_count=$(redis-cli ZCARD "ev:all:sort:live:best" 2>/dev/null || echo "0")
echo "  ev:all:sort:pregame:best: $pre_count entries"
echo "  ev:all:sort:live:best: $live_count entries"
echo ""

# Check consumer groups
echo "7. CONSUMER GROUPS"
echo "------------------"
for sport in nfl nba nhl ncaaf; do
    stream="props:${sport}:alt:x"
    echo "  $stream:"
    redis-cli XINFO GROUPS "$stream" 2>/dev/null | grep -E "name|consumers|pending" | head -6 || echo "    No consumer group found"
done
echo ""

# Check if ingestors have run
echo "8. INGESTOR STATUS (Last Update Times)"
echo "---------------------------------------"
for sport in nfl nba nhl ncaaf; do
    # Check last update time from props:seen or any key
    last_ts=$(redis-cli HGET "props:${sport}:rows:prim" "$(redis-cli SRANDMEMBER props:${sport}:seen)" 2>/dev/null | grep -o '"ts":[0-9]*' | cut -d: -f2 | head -1)
    if [ -n "$last_ts" ]; then
        age=$(($(date +%s) - ($last_ts / 1000)))
        echo "  $sport: Last update ${age}s ago"
    else
        echo "  $sport: No recent data"
    fi
done
echo ""

echo "=========================================="
echo "RECOMMENDATIONS"
echo "=========================================="
echo ""

# Check for missing alternate lines
for sport in nba nhl ncaaf; do
    seen_count=$(redis-cli SCARD "props:${sport}:seen" 2>/dev/null || echo "0")
    if [ "$seen_count" -gt "0" ]; then
        # Sample 10 SIDs and check if they have alternate keys
        missing=0
        for sid in $(redis-cli SRANDMEMBER "props:${sport}:seen" 10 2>/dev/null); do
            alt_exists=$(redis-cli EXISTS "props:${sport}:rows:alt:${sid}" 2>/dev/null || echo "0")
            if [ "$alt_exists" = "0" ]; then
                missing=$((missing + 1))
            fi
        done
        if [ "$missing" -gt "0" ]; then
            echo "⚠️  $sport: $missing/10 sampled SIDs missing alternate line keys"
            echo "   → Run ingestor to populate: python3 ingestor_${sport}_oddsblaze_new.py"
        fi
    fi
done
echo ""







