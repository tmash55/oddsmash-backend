#!/usr/bin/env python3
"""
Test script for OddsBlaze integration.
Run this to test the new ingestor before deploying to production.
"""

import os
import sys
import json
from datetime import datetime

# Add the current directory to path for imports
sys.path.insert(0, os.path.dirname(__file__))

from ingestor_nfl_oddsblaze import (
    fetch_sportsbook_odds, 
    normalize_sportsbook_data,
    group_odds_by_market,
    build_market_primary_key,
    SPORTSBOOKS
)
from common.player_resolver import _load_cache_or_warm

def test_single_sportsbook():
    """Test fetching from a single sportsbook."""
    print("Testing single sportsbook fetch...")
    
    # Test with DraftKings first
    test_book = "draftkings"
    print(f"Fetching odds from {test_book}...")
    
    data = fetch_sportsbook_odds(test_book)
    if not data:
        print(f"❌ Failed to fetch data from {test_book}")
        return False
        
    print(f"✅ Successfully fetched data from {test_book}")
    print(f"   Events: {len(data.get('events', []))}")
    print(f"   Updated: {data.get('updated', 'unknown')}")
    
    # Show sample event
    events = data.get("events", [])
    if events:
        sample_event = events[0]
        print(f"   Sample event: {sample_event.get('id', 'unknown')}")
        teams = sample_event.get("teams", {})
        home = teams.get("home", {}).get("name", "Unknown")
        away = teams.get("away", {}).get("name", "Unknown")
        print(f"   Teams: {away} @ {home}")
        print(f"   Odds count: {len(sample_event.get('odds', []))}")
        
    return True

def test_player_cache():
    """Test player cache loading."""
    print("\nTesting player cache...")
    
    try:
        player_cache = _load_cache_or_warm("nfl")
        print(f"✅ Player cache loaded: {len(player_cache)} players")
        
        # Show sample players
        sample_players = list(player_cache.items())[:3]
        for name, data in sample_players:
            print(f"   {name}: {data.get('full_name', 'Unknown')} ({data.get('position', 'Unknown')})")
            
        return True, player_cache
        
    except Exception as e:
        print(f"❌ Failed to load player cache: {e}")
        return False, {}

def test_normalization():
    """Test data normalization."""
    print("\nTesting data normalization...")
    
    # Load player cache first
    success, player_cache = test_player_cache()
    if not success:
        return False
        
    # Fetch sample data
    data = fetch_sportsbook_odds("draftkings")
    if not data:
        print("❌ No data to normalize")
        return False
        
    try:
        normalized, events_info = normalize_sportsbook_data(data, player_cache)
        print(f"✅ Normalized {len(normalized)} odds records")
        print(f"✅ Extracted {len(events_info)} events info")
        
        # Group by market
        market_groups = group_odds_by_market(normalized)
        print(f"✅ Found {len(market_groups)} markets:")
        for market, odds_list in market_groups.items():
            print(f"   {market}: {len(odds_list)} odds")
            
        # Test building a market key
        if market_groups:
            sample_market = list(market_groups.keys())[0]
            sample_odds = market_groups[sample_market]
            
            market_key = build_market_primary_key(sample_odds, events_info, "pregame")
            print(f"✅ Built market key for {sample_market}: {len(str(market_key))} characters")
            
            # Show key structure
            if market_key.get("events"):
                event_count = len(market_key["events"])
                player_count = sum(len(event_data.get("players", {})) 
                                 for event_data in market_key["events"].values())
                print(f"   Events: {event_count}, Players: {player_count}")
                
        return True
        
    except Exception as e:
        print(f"❌ Normalization failed: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_all_sportsbooks():
    """Test fetching from all configured sportsbooks."""
    print(f"\nTesting all {len(SPORTSBOOKS)} sportsbooks...")
    
    successful = 0
    failed = 0
    
    for book in SPORTSBOOKS:
        print(f"Testing {book}...", end=" ")
        data = fetch_sportsbook_odds(book)
        
        if data and data.get("events"):
            print(f"✅ {len(data['events'])} events")
            successful += 1
        else:
            print("❌ Failed")
            failed += 1
            
    print(f"\nResults: {successful} successful, {failed} failed")
    success_rate = successful / len(SPORTSBOOKS) * 100
    print(f"Success rate: {success_rate:.1f}%")
    
    if success_rate < 50:
        print("⚠️  Warning: Low success rate. Check API key and network connection.")
        return False
    else:
        print("✅ Good success rate!")
        return True

def main():
    """Run all tests."""
    print("🔥 OddsBlaze Integration Test Suite")
    print("=" * 50)
    
    tests = [
        ("Single Sportsbook", test_single_sportsbook),
        ("Player Cache", lambda: test_player_cache()[0]),
        ("Data Normalization", test_normalization),
        ("All Sportsbooks", test_all_sportsbooks),
    ]
    
    passed = 0
    total = len(tests)
    
    for test_name, test_func in tests:
        print(f"\n🧪 Running {test_name} test...")
        try:
            if test_func():
                print(f"✅ {test_name} PASSED")
                passed += 1
            else:
                print(f"❌ {test_name} FAILED")
        except Exception as e:
            print(f"❌ {test_name} ERROR: {e}")
            
    print("\n" + "=" * 50)
    print(f"🏁 Test Results: {passed}/{total} tests passed")
    
    if passed == total:
        print("🎉 All tests passed! OddsBlaze integration is ready.")
        print("\nNext steps:")
        print("1. Add ODDSBLAZE_API_KEY to your .env file")
        print("2. Copy ingestor_nfl_oddsblaze.py to /opt/oddsmash/ingestors/")
        print("3. Run setup_oddsblaze_cron.sh to set up the cron job")
        return True
    else:
        print("⚠️  Some tests failed. Please fix issues before deploying.")
        return False

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
