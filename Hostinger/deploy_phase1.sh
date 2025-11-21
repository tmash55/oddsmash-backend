#!/bin/bash
# deploy_phase1.sh - Deploy Phase 1 EV worker updates to VPS
#
# Usage:
#   ./deploy_phase1.sh [--dry-run]
#
# This script:
# 1. Uploads updated worker files to VPS
# 2. Restarts all EV worker services
# 3. Verifies services are running
# 4. Shows recent logs

set -e

VPS_HOST="root@srv958642"
VPS_WORKERS_DIR="/opt/oddsmash/workers"
LOCAL_DIR="$(cd "$(dirname "$0")" && pwd)"

DRY_RUN=false
if [[ "$1" == "--dry-run" ]]; then
    DRY_RUN=true
    echo "🔍 DRY RUN MODE - No changes will be made"
    echo ""
fi

WORKERS=(
    "ev_worker_nfl.py"
    "ev_worker_nba.py"
    "ev_worker_nhl.py"
    "ev_worker_ncaaf.py"
)

echo "🚀 Phase 1 Deployment Script"
echo "============================"
echo ""
echo "📦 Workers to deploy:"
for worker in "${WORKERS[@]}"; do
    echo "  - $worker"
done
echo ""

# Step 1: Upload workers
echo "📤 Step 1: Uploading workers to VPS..."
for worker in "${WORKERS[@]}"; do
    if [[ "$DRY_RUN" == "true" ]]; then
        echo "  [DRY RUN] Would upload: $worker"
    else
        echo "  Uploading: $worker"
        scp "$LOCAL_DIR/$worker" "$VPS_HOST:$VPS_WORKERS_DIR/$worker"
    fi
done
echo "✅ Upload complete"
echo ""

# Step 2: Restart services
echo "🔄 Step 2: Restarting EV worker services..."
SERVICES=(
    "ev-worker-nfl.service"
    "ev-worker-nba.service"
    "ev-worker-nhl.service"
    "ev-worker-ncaaf.service"
)

for service in "${SERVICES[@]}"; do
    if [[ "$DRY_RUN" == "true" ]]; then
        echo "  [DRY RUN] Would restart: $service"
    else
        echo "  Restarting: $service"
        ssh "$VPS_HOST" "sudo systemctl restart $service"
        sleep 2
    fi
done
echo "✅ Services restarted"
echo ""

# Step 3: Verify services
echo "🔍 Step 3: Verifying service status..."
if [[ "$DRY_RUN" == "true" ]]; then
    echo "  [DRY RUN] Would check service status"
else
    for service in "${SERVICES[@]}"; do
        echo ""
        echo "  📊 Status: $service"
        ssh "$VPS_HOST" "sudo systemctl status $service --no-pager -l" | head -15
    done
fi
echo ""

# Step 4: Show recent logs
echo "📋 Step 4: Recent logs (last 10 lines per worker)..."
if [[ "$DRY_RUN" == "true" ]]; then
    echo "  [DRY RUN] Would show recent logs"
else
    for service in "${SERVICES[@]}"; do
        echo ""
        echo "  📝 Logs: $service"
        ssh "$VPS_HOST" "sudo journalctl -u $service -n 10 --no-pager"
    done
fi
echo ""

# Step 5: Verify Redis keys
echo "🔑 Step 5: Verifying new Redis keys..."
if [[ "$DRY_RUN" == "true" ]]; then
    echo "  [DRY RUN] Would verify Redis keys"
else
    echo ""
    echo "  Global version:"
    ssh "$VPS_HOST" "redis-cli GET ev:all:v"
    
    echo ""
    echo "  Global ZSET sizes:"
    ssh "$VPS_HOST" "redis-cli ZCARD ev:all:sort:pregame:best"
    ssh "$VPS_HOST" "redis-cli ZCARD ev:all:sort:live:best"
    
    echo ""
    echo "  Listing state sizes:"
    for sport in nfl nba nhl ncaaf; do
        count=$(ssh "$VPS_HOST" "redis-cli HLEN ev:$sport:listed")
        echo "    ev:$sport:listed → $count SEIDs"
    done
fi
echo ""

echo "✅ Deployment complete!"
echo ""
echo "📚 Next steps:"
echo "  1. Monitor logs: sudo journalctl -u ev-worker-nfl -f"
echo "  2. Check global feed: redis-cli ZREVRANGE ev:all:sort:pregame:best 0 9 WITHSCORES"
echo "  3. Subscribe to global channel: redis-cli SUBSCRIBE pub:ev:all"
echo "  4. Review full summary: cat $LOCAL_DIR/PHASE1_IMPLEMENTATION_SUMMARY.md"
echo ""







