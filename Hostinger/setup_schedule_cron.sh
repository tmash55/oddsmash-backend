#!/bin/bash

# Setup script for NFL Schedule ingestor cron job
# Run this script on your VPS to set up daily schedule fetching

echo "Setting up NFL Schedule ingestor cron job..."

# Check if the schedule ingestor file exists
SCHEDULE_INGESTOR_PATH="/opt/oddsmash/ingestors/ingestor_nfl_schedule.py"
if [ ! -f "$SCHEDULE_INGESTOR_PATH" ]; then
    echo "ERROR: Schedule ingestor file not found at $SCHEDULE_INGESTOR_PATH"
    echo "Please copy the ingestor_nfl_schedule.py file to the correct location first."
    exit 1
fi

# Check if Python virtual environment exists
VENV_PATH="/opt/oddsmash/.venv"
if [ ! -d "$VENV_PATH" ]; then
    echo "ERROR: Virtual environment not found at $VENV_PATH"
    exit 1
fi

# Create the cron entry - run daily at 6:00 AM
CRON_ENTRY="0 6 * * * $VENV_PATH/bin/python $SCHEDULE_INGESTOR_PATH >> /opt/oddsmash/logs/schedule_cron.log 2>&1"

echo "Adding cron entry:"
echo "$CRON_ENTRY"

# Add to crontab
(crontab -l 2>/dev/null; echo "$CRON_ENTRY") | crontab -

# Verify cron was added
echo ""
echo "Current crontab entries:"
crontab -l | grep schedule

echo ""
echo "NFL Schedule cron job setup complete!"
echo "The schedule ingestor will run daily at 6:00 AM."
echo "Logs will be written to /opt/oddsmash/logs/schedule_cron.log"
echo ""
echo "To test the schedule ingestor now, run:"
echo "PYTHONPATH=/opt/oddsmash $VENV_PATH/bin/python $SCHEDULE_INGESTOR_PATH --test"
echo ""
echo "To remove this cron job later, run:"
echo "crontab -e"
echo "And delete the line containing 'ingestor_nfl_schedule.py'"
echo ""
echo "To monitor the logs:"
echo "tail -f /opt/oddsmash/logs/schedule_cron.log"





