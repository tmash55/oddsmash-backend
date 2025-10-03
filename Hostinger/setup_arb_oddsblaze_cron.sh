#!/bin/bash

# Setup script for OddsBlaze Arbitrage worker cron job
# Run this script on your VPS to set up arbitrage opportunity fetching

echo "Setting up OddsBlaze Arbitrage worker cron job..."

# Check if the arbitrage worker file exists
ARB_WORKER_PATH="/opt/oddsmash/ingestors/arb_worker_oddsblaze.py"
if [ ! -f "$ARB_WORKER_PATH" ]; then
    echo "ERROR: Arbitrage worker file not found at $ARB_WORKER_PATH"
    echo "Please copy the arb_worker_oddsblaze.py file to the correct location first."
    exit 1
fi

# Check if Python virtual environment exists
VENV_PATH="/opt/oddsmash/.venv"
if [ ! -d "$VENV_PATH" ]; then
    echo "ERROR: Virtual environment not found at $VENV_PATH"
    exit 1
fi

# Create the cron entry - run every 5 minutes
CRON_ENTRY="*/5 * * * * $VENV_PATH/bin/python $ARB_WORKER_PATH >> /opt/oddsmash/logs/arb_cron.log 2>&1"

echo "Adding cron entry:"
echo "$CRON_ENTRY"

# Add to crontab
(crontab -l 2>/dev/null; echo "$CRON_ENTRY") | crontab -

# Verify cron was added
echo ""
echo "Current crontab entries:"
crontab -l | grep arb_worker_oddsblaze

echo ""
echo "OddsBlaze Arbitrage cron job setup complete!"
echo "The arbitrage worker will run every 5 minutes."
echo "Logs will be written to /opt/oddsmash/logs/arb_cron.log"
echo ""
echo "To test the arbitrage worker now, run:"
echo "PYTHONPATH=/opt/oddsmash $VENV_PATH/bin/python $ARB_WORKER_PATH --test"
echo ""
echo "To remove this cron job later, run:"
echo "crontab -e"
echo "And delete the line containing 'arb_worker_oddsblaze.py'"
echo ""
echo "To monitor the logs:"
echo "tail -f /opt/oddsmash/logs/arb_cron.log"





