#!/usr/bin/env python3
"""
Test script to verify the NCAAF OddsBlaze integration.
"""

import sys
import os
sys.path.append(os.path.dirname(__file__))

from ingestor_ncaaf_oddsblaze import (
    fetch_sportsbook_odds,
    normalize_sportsbook_data
)

def test_ncaaf_fetch():
    """Test fetching NCAAF odds from OddsBlaze."""
    print("🏈 Testing NCAAF OddsBlaze API fetch...")
    
    try:
        # Test with one sportsbook
        data = fetch_sportsbook_odds("draftkings")
        
        if data:
            print(f"  ✅ Successfully fetched DraftKings NCAAF data")
            print(f"  📊 Events: {len(data.get('events', []))}")
            print(f"  🕒 Updated: {data.get('updated', 'N/A')}")
            print(f"  📖 Sportsbook: {data.get('sportsbook', {}).get('name', 'N/A')}")
            
            # Show sample events
            events = data.get('events', [])[:3]
            for i, event in enumerate(events, 1):
                teams = event.get('teams', {})
                home = teams.get('home', {}).get('name', 'HOME')
                away = teams.get('away', {}).get('name', 'AWAY')
                date = event.get('date', 'TBD')
                odds_count = len(event.get('odds', []))
                
                print(f"    #{i}: {away} @ {home}")
                print(f"         Date: {date}")
                print(f"         Odds: {odds_count} markets")
        else:
            print("  ❌ Failed to fetch NCAAF data")
            
    except Exception as e:
        print(f"  ❌ NCAAF fetch test failed: {e}")

def test_ncaaf_player_data():
    """Test NCAAF player data extraction from OddsBlaze."""
    print("\n👥 Testing NCAAF player data extraction...")
    
    try:
        # Fetch sample data to see player info
        data = fetch_sportsbook_odds("draftkings")
        
        if data and "events" in data:
            player_count = 0
            sample_players = []
            
            for event in data["events"][:3]:  # Check first 3 events
                for odds_item in event.get("odds", []):
                    player_data = odds_item.get("player")
                    if player_data:
                        player_count += 1
                        if len(sample_players) < 5:
                            sample_players.append({
                                "name": player_data.get("name", "Unknown"),
                                "position": player_data.get("position", "N/A"),
                                "team": player_data.get("team", {}).get("abbreviation", "N/A"),
                                "id": player_data.get("id", "N/A"),
                                "number": player_data.get("number", "N/A")
                            })
            
            print(f"  ✅ Found {player_count} player prop entries")
            print("  📋 Sample players from OddsBlaze:")
            for player in sample_players:
                print(f"    • {player['name']} (#{player['number']}, {player['position']}, {player['team']})")
                print(f"      ID: {player['id']}")
        else:
            print("  ⚠️  No NCAAF data available to extract players from")
            
    except Exception as e:
        print(f"  ❌ Player data test failed: {e}")

def test_ncaaf_normalization():
    """Test NCAAF data normalization."""
    print("\n🔄 Testing NCAAF data normalization...")
    
    try:
        # Fetch sample data
        data = fetch_sportsbook_odds("draftkings")
        
        if data:
            # For NCAAF, we don't use a player cache
            normalized, events_info = normalize_sportsbook_data(data, player_cache=None)
            
            print(f"  ✅ Successfully normalized NCAAF data")
            print(f"  📊 Normalized odds: {len(normalized)}")
            print(f"  🏟️  Events info: {len(events_info)}")
            
            # Show market breakdown
            markets = {}
            for odds in normalized:
                market = odds.market_code
                markets[market] = markets.get(market, 0) + 1
            
            print("  📋 Market breakdown:")
            for market, count in sorted(markets.items()):
                print(f"    • {market}: {count} odds")
                
        else:
            print("  ❌ No data to normalize")
            
    except Exception as e:
        print(f"  ❌ Normalization test failed: {e}")

def test_redis_keys():
    """Test expected Redis key format."""
    print("\n🔑 Expected Redis key patterns:")
    
    print("  Market keys:")
    print("    • odds:ncaaf:props:passing_yards:primary:pregame")
    print("    • odds:ncaaf:props:rushing_yards:primary:pregame")
    print("    • odds:ncaaf:props:anytime_td:primary:pregame")
    
    print("  Event keys:")
    print("    • odds:ncaaf:event:EVENT_ID:pregame")
    
    print("  Index keys:")
    print("    • idx:ncaaf:events:pregame")
    print("    • idx:ncaaf:props:markets")
    print("    • idx:ncaaf:props:passing_yards:events:pregame")

def main():
    """Run all NCAAF tests."""
    print("🧪 NCAAF OddsBlaze Integration Test Suite")
    print("=" * 50)
    
    test_ncaaf_fetch()
    test_ncaaf_player_data()
    test_ncaaf_normalization()
    test_redis_keys()
    
    print("\n✅ All NCAAF tests completed!")
    print("\nTo run the full NCAAF ingestor:")
    print("python ingestor_ncaaf_oddsblaze.py --test")

if __name__ == "__main__":
    main()
