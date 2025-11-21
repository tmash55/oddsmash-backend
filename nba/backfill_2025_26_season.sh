#!/bin/bash
#
# Backfill 2025-26 NBA Season Only
# Run this first to load current season data
#
# Usage: ./backfill_2025_26_season.sh

set -e

SCRIPT_DIR="/opt/oddsmash/ingestors"
PYTHON_BIN="/opt/oddsmash/.venv/bin/python"
INGESTOR="$SCRIPT_DIR/nba_player_gamelogs_daily.py"

echo "🏀 Starting 2025-26 Season Backfill"
echo "===================================="
echo ""
echo "This will load ALL games (Regular Season, Play-In, Playoffs)"
echo "from the 2025-26 season."
echo ""

# October 2025
echo "📅 October 2025"
PYTHONPATH=/opt/oddsmash $PYTHON_BIN $INGESTOR --start-date 2025-10-01 --end-date 2025-10-31 --skip-roster-checks --rate-limit 1.5
sleep 10

# November 2025
echo "📅 November 2025"
PYTHONPATH=/opt/oddsmash $PYTHON_BIN $INGESTOR --start-date 2025-11-01 --end-date 2025-11-30 --skip-roster-checks --rate-limit 1.5
sleep 10

# December 2025 (partial - through today)
echo "📅 December 2025 (through today)"
PYTHONPATH=/opt/oddsmash $PYTHON_BIN $INGESTOR --start-date 2025-12-01 --end-date $(date +%Y-%m-%d) --skip-roster-checks --rate-limit 1.5
sleep 10

echo ""
echo "✅ 2025-26 Season backfill complete!"
echo "===================================="
echo ""
echo "To continue loading as the season progresses, run the daily script:"
echo "  python /opt/oddsmash/ingestors/nba_player_gamelogs_daily.py"

