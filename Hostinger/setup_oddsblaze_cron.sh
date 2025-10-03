#!/bin/bash

# Setup script for OddsBlaze NFL ingestor cron job
# Run this script on your VPS to set up the 1-minute cron schedule

echo "Setting up OddsBlaze NFL ingestor cron job..."

# Check if the ingestor file exists
INGESTOR_PATH="/opt/oddsmash/ingestors/ingestor_nfl_oddsblaze.py"
if [ ! -f "$INGESTOR_PATH" ]; then
    echo "ERROR: Ingestor file not found at $INGESTOR_PATH"
    echo "Please copy the ingestor_nfl_oddsblaze.py file to the correct location first."
    exit 1
fi

# Check if Python virtual environment exists
VENV_PATH="/opt/oddsmash/.venv"
if [ ! -d "$VENV_PATH" ]; then
    echo "ERROR: Virtual environment not found at $VENV_PATH"
    exit 1
fi

# Create the cron entry
CRON_ENTRY="* * * * * $VENV_PATH/bin/python $INGESTOR_PATH >> /opt/oddsmash/logs/oddsblaze_cron.log 2>&1"

echo "Adding cron entry:"
echo "$CRON_ENTRY"

# Add to crontab
(crontab -l 2>/dev/null; echo "$CRON_ENTRY") | crontab -

# Verify cron was added
echo ""
echo "Current crontab entries:"
crontab -l | grep oddsblaze

echo ""
echo "OddsBlaze cron job setup complete!"
echo "The ingestor will run every minute."
echo "Logs will be written to /opt/oddsmash/logs/oddsblaze_cron.log"
echo ""
echo "To remove this cron job later, run:"
echo "crontab -e"
echo "And delete the line containing 'ingestor_nfl_oddsblaze.py'"
echo ""
echo "To monitor the logs:"
echo "tail -f /opt/oddsmash/logs/oddsblaze_cron.log"





