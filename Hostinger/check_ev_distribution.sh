#!/bin/bash
# check_ev_distribution.sh - Show EV distribution across sports

echo "📊 EV Distribution Analysis"
echo "============================"
echo ""

echo "1️⃣ Props Data (Source)"
echo "----------------------"
for sport in nfl nba nhl ncaaf; do
  seen=$(redis-cli SCARD props:$sport:seen 2>/dev/null || echo "0")
  rows=$(redis-cli HLEN props:$sport:rows:prim 2>/dev/null || echo "0")
  printf "%-8s %5d props seen, %5d primary rows\n" "$sport:" "$seen" "$rows"
done
echo ""

echo "2️⃣ EV Rows Generated"
echo "--------------------"
for sport in nfl nba nhl ncaaf; do
  total=$(redis-cli HLEN ev:$sport:rows 2>/dev/null || echo "0")
  listed=$(redis-cli HLEN ev:$sport:listed 2>/dev/null || echo "0")
  if [ "$total" -gt 0 ]; then
    pct=$((listed * 100 / total))
    printf "%-8s %5d total, %5d listed (%d%% above threshold)\n" "$sport:" "$total" "$listed" "$pct"
  else
    printf "%-8s %5d total, %5d listed (no data)\n" "$sport:" "$total" "$listed"
  fi
done
echo ""

echo "3️⃣ Global ZSET Composition"
echo "---------------------------"
pregame_total=$(redis-cli ZCARD ev:all:sort:pregame:best)
live_total=$(redis-cli ZCARD ev:all:sort:live:best)
echo "Pregame: $pregame_total opportunities (max: 200)"
echo "Live: $live_total opportunities (max: 200)"
echo ""

echo "Breakdown by sport (pregame):"
for sport in nfl nba nhl ncaaf; do
  count=$(redis-cli ZREVRANGE ev:all:sort:pregame:best 0 -1 | grep "^$sport:" | wc -l)
  if [ "$count" -gt 0 ]; then
    printf "  %-8s %3d entries\n" "$sport:" "$count"
  fi
done
echo ""

echo "4️⃣ EV Value Distribution"
echo "-------------------------"
echo "Top 10 EV opportunities (pregame):"
redis-cli ZREVRANGE ev:all:sort:pregame:best 0 9 WITHSCORES | paste -d " " - - | awk '{
  split($1, parts, ":");
  sport = parts[1];
  ev_pct = $2 * 100;
  printf "  %s: %.2f%% EV\n", sport, ev_pct;
}'
echo ""

echo "5️⃣ Sample EV Values Per Sport"
echo "------------------------------"
for sport in nfl nba nhl ncaaf; do
  echo "[$sport] Sample of 5 EV rows:"
  redis-cli HKEYS ev:$sport:rows | head -5 | while read seid; do
    ev=$(redis-cli HGET ev:$sport:rows "$seid" | jq -r '.rollup.best_case' 2>/dev/null)
    listed=$(redis-cli HGET ev:$sport:listed "$seid" 2>/dev/null)
    if [ -n "$ev" ]; then
      ev_pct=$(echo "$ev * 100" | bc -l)
      if [ "$listed" == "1" ]; then
        printf "  %.3f%% (listed)\n" "$ev_pct"
      else
        printf "  %.3f%% (not listed)\n" "$ev_pct"
      fi
    fi
  done
  echo ""
done

echo "6️⃣ Current Thresholds"
echo "---------------------"
echo "Entry threshold: 0.3% (EV_ENTER_THRESHOLD=0.003)"
echo "Exit threshold: -0.1% (EV_EXIT_THRESHOLD=-0.001)"
echo "Top-K limit: 200 (EV_ZSET_TOPK=200)"
echo ""

echo "💡 Recommendations:"
echo ""
if [ "$pregame_total" -lt 50 ]; then
  echo "⚠️  Only $pregame_total opportunities in global ZSET"
  echo "   → Consider lowering threshold to 0.1% (0.001)"
fi

for sport in nba ncaaf; do
  listed=$(redis-cli HLEN ev:$sport:listed 2>/dev/null || echo "0")
  if [ "$listed" -lt 10 ]; then
    echo "⚠️  Only $listed $sport opportunities listed"
    echo "   → Most $sport EV is below 0.3% threshold"
  fi
done

echo ""
echo "To lower threshold for all sports:"
echo "  1. Edit: sudo nano /etc/systemd/system/ev-worker-nfl.service"
echo "  2. Add: Environment=\"EV_ENTER_THRESHOLD=0.001\""
echo "  3. Repeat for nba, nhl, ncaaf"
echo "  4. Run: sudo systemctl daemon-reload && sudo systemctl restart ev-worker-*.service"







