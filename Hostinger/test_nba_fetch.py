#!/usr/bin/env python3
"""
Quick test script to verify NBA ingestor is fetching data properly
"""

import sys
import os

# Add parent directory to path so we can import the ingestor
sys.path.insert(0, os.path.dirname(__file__))

from ingestor_nba_oddsblaze_new import (
    fetch_sportsbook_odds,
    normalize_sportsbook_data,
    SPORTSBOOKS
)

def main():
    print("=== NBA OddsBlaze Fetch Test ===\n")
    
    # Test just DraftKings as a sample
    test_book = "draftkings"
    print(f"Testing fetch from {test_book}...")
    
    data = fetch_sportsbook_odds(test_book)
    
    if not data:
        print(f"❌ Failed to fetch data from {test_book}")
        print("   Check your ODDSBLAZE_API_KEY in .env")
        return 1
    
    print(f"✓ Successfully fetched data from {test_book}")
    print(f"  Events: {len(data.get('events', []))}")
    
    # Normalize the data
    normalized, events_info = normalize_sportsbook_data(data)
    
    print(f"  Normalized odds: {len(normalized)}")
    print(f"  Events with data: {len(events_info)}")
    
    if not normalized:
        print("❌ No normalized odds - all data filtered out")
        return 1
    
    # Count player props
    player_props = [o for o in normalized if o.player_id]
    game_props = [o for o in normalized if not o.player_id]
    
    print(f"\n  Player props: {len(player_props)}")
    print(f"  Game props: {len(game_props)}")
    
    # Group by market
    from collections import defaultdict
    markets = defaultdict(int)
    for o in player_props:
        markets[o.market_code] += 1
    
    print("\n  Top player prop markets:")
    for market, count in sorted(markets.items(), key=lambda x: x[1], reverse=True)[:10]:
        print(f"    {market}: {count} odds")
    
    # Sample a few player props
    print("\n  Sample player props:")
    for o in player_props[:5]:
        print(f"    {o.player_name} ({o.team_abbr}) - {o.market_code} {o.side} {o.line} @ {o.price}")
    
    print("\n✓ NBA ingestor fetch test PASSED")
    print("\nIf you're still seeing few props on frontend, the issue is likely:")
    print("  1. Stale SIDs in ROI sort keys (run cleanup_nba_stale_keys.sh)")
    print("  2. Frontend querying wrong keys")
    print("  3. Ingestor not running on schedule (check cron/systemd)")
    
    return 0

if __name__ == "__main__":
    sys.exit(main())

