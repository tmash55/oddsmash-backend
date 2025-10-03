#!/bin/bash

# Setup cron job for MLB OddsBlaze ingestor
# This script configures the MLB odds ingestor to run every minute

echo "⚾ Setting up MLB OddsBlaze cron job..."

# Define the cron job
CRON_JOB="* * * * * cd /opt/oddsmash && /opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/ingestor_mlb_oddsblaze.py >> /opt/oddsmash/logs/mlb_oddsblaze_cron.log 2>&1"

# Check if cron job already exists
if crontab -l 2>/dev/null | grep -F "ingestor_mlb_oddsblaze.py" > /dev/null; then
    echo "⚠️  MLB OddsBlaze cron job already exists. Removing old one..."
    # Remove existing job
    crontab -l 2>/dev/null | grep -v "ingestor_mlb_oddsblaze.py" | crontab -
fi

# Add the new cron job
echo "📅 Adding MLB OddsBlaze cron job (every minute)..."
(crontab -l 2>/dev/null; echo "$CRON_JOB") | crontab -

# Verify the cron job was added
if crontab -l 2>/dev/null | grep -F "ingestor_mlb_oddsblaze.py" > /dev/null; then
    echo "✅ MLB OddsBlaze cron job successfully added!"
    echo "📋 Current MLB-related cron jobs:"
    crontab -l 2>/dev/null | grep -E "(mlb|MLB)" || echo "   (none found)"
else
    echo "❌ Failed to add MLB OddsBlaze cron job"
    exit 1
fi

# Create log directory if it doesn't exist
mkdir -p /opt/oddsmash/logs

# Set appropriate permissions
chmod +x /opt/oddsmash/ingestors/ingestor_mlb_oddsblaze.py

echo ""
echo "🎯 MLB OddsBlaze Cron Setup Complete!"
echo "📊 The ingestor will run every minute to fetch fresh MLB odds"
echo "📝 Logs will be written to: /opt/oddsmash/logs/mlb_oddsblaze_cron.log"
echo ""
echo "Useful commands:"
echo "  View logs: tail -f /opt/oddsmash/logs/mlb_oddsblaze_cron.log"
echo "  Test run:  cd /opt/oddsmash && python ingestors/ingestor_mlb_oddsblaze.py --test"
echo "  Check cron: crontab -l | grep mlb"
echo "  Remove cron: crontab -l | grep -v ingestor_mlb_oddsblaze.py | crontab -"





