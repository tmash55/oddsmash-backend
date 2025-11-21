#!/bin/bash
#
# run_daily_boxscores.sh - Daily NBA box score ingestion wrapper
# 
# Usage:
#   ./run_daily_boxscores.sh                    # Ingest yesterday's games
#   ./run_daily_boxscores.sh 2025-02-19         # Ingest specific date
#   ./run_daily_boxscores.sh --no-delete        # Don't delete existing rows
#

set -euo pipefail

# Configuration
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PATH="${VENV_PATH:-/opt/oddsmash/oddsmash-backend/venv}"
PYTHON="${VENV_PATH}/bin/python"
SCHEDULE_CSV="${SCRIPT_DIR}/nba_schedule_2025_26.csv"
SEASON="2025-26"
LOG_DIR="/opt/oddsmash/logs"

# Ensure log directory exists
mkdir -p "${LOG_DIR}"

# Parse arguments
TARGET_DATE=""
DELETE_FLAG="--delete-existing"

for arg in "$@"; do
    case $arg in
        --no-delete)
            DELETE_FLAG=""
            shift
            ;;
        20[0-9][0-9]-[0-1][0-9]-[0-3][0-9])
            TARGET_DATE="$arg"
            shift
            ;;
        *)
            # Unknown option
            ;;
    esac
done

# Build command
CMD="${PYTHON} ${SCRIPT_DIR}/ingest_daily_boxscores.py --schedule ${SCHEDULE_CSV} --season ${SEASON}"

if [ -n "${TARGET_DATE}" ]; then
    CMD="${CMD} --target-date ${TARGET_DATE}"
fi

if [ -n "${DELETE_FLAG}" ]; then
    CMD="${CMD} ${DELETE_FLAG}"
fi

# Log execution
echo "========================================" | tee -a "${LOG_DIR}/nba_boxscores_cron.log"
echo "$(date '+%Y-%m-%d %H:%M:%S') - Starting NBA box score ingestion" | tee -a "${LOG_DIR}/nba_boxscores_cron.log"
echo "Command: ${CMD}" | tee -a "${LOG_DIR}/nba_boxscores_cron.log"
echo "========================================" | tee -a "${LOG_DIR}/nba_boxscores_cron.log"

# Execute
if ${CMD}; then
    echo "$(date '+%Y-%m-%d %H:%M:%S') - ✅ Ingestion completed successfully" | tee -a "${LOG_DIR}/nba_boxscores_cron.log"
    exit 0
else
    echo "$(date '+%Y-%m-%d %H:%M:%S') - ❌ Ingestion failed" | tee -a "${LOG_DIR}/nba_boxscores_cron.log"
    exit 1
fi









