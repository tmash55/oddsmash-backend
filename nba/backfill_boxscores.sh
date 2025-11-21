#!/bin/bash
#
# Backfill NBA box scores with tracking and advanced stats
# Run this on your VPS to update historical data with new columns
#
# Usage: ./backfill_boxscores.sh

set -e

SCRIPT_DIR="/opt/oddsmash/ingestors"
PYTHON_BIN="/opt/oddsmash/.venv/bin/python"
INGESTOR="$SCRIPT_DIR/nba_player_gamelogs_daily.py"

echo "🏀 Starting NBA Box Score Backfill"
echo "=================================="
echo ""

# 2024-25 Season
echo "📅 Backfilling 2024-25 Season..."

# October 2024
echo "  → October 2024"
PYTHONPATH=/opt/oddsmash $PYTHON_BIN $INGESTOR --skip-roster-checks --rate-limit 1.5 --start-date 2024-10-01 --end-date 2024-10-31
sleep 10

# November 2024
echo "  → November 2024"
PYTHONPATH=/opt/oddsmash $PYTHON_BIN $INGESTOR --skip-roster-checks --rate-limit 1.5 --start-date 2024-11-01 --end-date 2024-11-30
sleep 10

# December 2024
echo "  → December 2024"
PYTHONPATH=/opt/oddsmash $PYTHON_BIN $INGESTOR --skip-roster-checks --rate-limit 1.5 --start-date 2024-12-01 --end-date 2024-12-31
sleep 10

# January 2025
echo "  → January 2025"
PYTHONPATH=/opt/oddsmash $PYTHON_BIN $INGESTOR --skip-roster-checks --rate-limit 1.5 --start-date 2025-01-01 --end-date 2025-01-31
sleep 10

# February 2025
echo "  → February 2025"
PYTHONPATH=/opt/oddsmash $PYTHON_BIN $INGESTOR --skip-roster-checks --rate-limit 1.5 --start-date 2025-02-01 --end-date 2025-02-28
sleep 10

# March 2025
echo "  → March 2025"
PYTHONPATH=/opt/oddsmash $PYTHON_BIN $INGESTOR --skip-roster-checks --rate-limit 1.5 --start-date 2025-03-01 --end-date 2025-03-31
sleep 10

# April 2025 (Regular Season + Play-In)
echo "  → April 2025"
PYTHONPATH=/opt/oddsmash $PYTHON_BIN $INGESTOR --skip-roster-checks --rate-limit 1.5 --start-date 2025-04-01 --end-date 2025-04-30
sleep 10

# May 2025 (Playoffs)
echo "  → May 2025 (Playoffs)"
PYTHONPATH=/opt/oddsmash $PYTHON_BIN $INGESTOR --skip-roster-checks --rate-limit 1.5 --start-date 2025-05-01 --end-date 2025-05-31
sleep 10

# June 2025 (Playoffs/Finals)
echo "  → June 2025 (Playoffs/Finals)"
PYTHONPATH=/opt/oddsmash $PYTHON_BIN $INGESTOR --skip-roster-checks --rate-limit 1.5 --start-date 2025-06-01 --end-date 2025-06-30
sleep 10

# 2025-26 Season (October - November so far)
echo ""
echo "📅 Backfilling 2025-26 Season..."

# October 2025
echo "  → October 2025"
PYTHONPATH=/opt/oddsmash $PYTHON_BIN $INGESTOR --skip-roster-checks --rate-limit 1.5 --start-date 2025-10-01 --end-date 2025-10-31
sleep 10

# November 2025
echo "  → November 2025"
PYTHONPATH=/opt/oddsmash $PYTHON_BIN $INGESTOR --skip-roster-checks --rate-limit 1.5 --start-date 2025-11-01 --end-date 2025-11-24
sleep 10

echo ""
echo "✅ Backfill complete!"
echo "=================================="

