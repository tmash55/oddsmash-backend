#!/bin/bash

# Setup script for NCAAF OddsBlaze ingestor cron job
# Run this script on your VPS to set up NCAAF odds ingestion

echo "Setting up NCAAF OddsBlaze ingestor cron job..."

# Check if the NCAAF ingestor file exists
NCAAF_INGESTOR_PATH="/opt/oddsmash/ingestors/ingestor_ncaaf_oddsblaze.py"
if [ ! -f "$NCAAF_INGESTOR_PATH" ]; then
    echo "ERROR: NCAAF ingestor file not found at $NCAAF_INGESTOR_PATH"
    echo "Please copy the ingestor_ncaaf_oddsblaze.py file to the correct location first."
    exit 1
fi

# Check if Python virtual environment exists
VENV_PATH="/opt/oddsmash/.venv"
if [ ! -d "$VENV_PATH" ]; then
    echo "ERROR: Virtual environment not found at $VENV_PATH"
    exit 1
fi

# Create the cron entry - run every minute
CRON_ENTRY="* * * * * $VENV_PATH/bin/python $NCAAF_INGESTOR_PATH >> /opt/oddsmash/logs/ncaaf_cron.log 2>&1"

echo "Adding cron entry:"
echo "$CRON_ENTRY"

# Add to crontab
(crontab -l 2>/dev/null; echo "$CRON_ENTRY") | crontab -

# Verify cron was added
echo ""
echo "Current crontab entries:"
crontab -l | grep ncaaf

echo ""
echo "NCAAF OddsBlaze cron job setup complete!"
echo "The NCAAF ingestor will run every minute."
echo "Logs will be written to /opt/oddsmash/logs/ncaaf_cron.log"
echo ""
echo "To test the NCAAF ingestor now, run:"
echo "PYTHONPATH=/opt/oddsmash $VENV_PATH/bin/python $NCAAF_INGESTOR_PATH --test"
echo ""
echo "To remove this cron job later, run:"
echo "crontab -e"
echo "And delete the line containing 'ingestor_ncaaf_oddsblaze.py'"
echo ""
echo "To monitor the logs:"
echo "tail -f /opt/oddsmash/logs/ncaaf_cron.log"





