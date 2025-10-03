#!/usr/bin/env python3
"""
Test script for OddsBlaze Arbitrage Worker
"""

import sys
import os
sys.path.append(os.path.dirname(__file__))

from arb_worker_oddsblaze import (
    fetch_arbitrage_opportunities, 
    normalize_arbitrage_data,
    determine_sport_from_market
)

def test_sport_detection():
    """Test sport detection logic."""
    print("🧪 Testing sport detection:")
    
    test_cases = [
        ("Player Passing Yards", {}, "NFL"),
        ("Player Rushing Touchdowns", {}, "NFL"), 
        ("Player Receiving Yards", {}, "NFL"),
        ("Player Hits", {}, "MLB"),
        ("Player Strikeouts", {}, "MLB"),
        ("Player Home Runs", {}, "MLB"),
        ("Player Points", {"basketball": True}, "WNBA"),
        ("Player Rebounds", {"basketball": True}, "WNBA"),
        ("Moneyline", {}, "UNKNOWN"),
    ]
    
    for market, event_data, expected in test_cases:
        result = determine_sport_from_market(market, event_data)
        status = "✅" if result == expected else "❌"
        print(f"  {status} {market:25} -> {result:8} (expected {expected})")

def test_api_fetch():
    """Test fetching data from OddsBlaze arbitrage API."""
    print("\n🌐 Testing OddsBlaze arbitrage API:")
    
    try:
        data = fetch_arbitrage_opportunities()
        if data:
            print(f"  ✅ Successfully fetched arbitrage data")
            print(f"  📊 Updated: {data.get('updated', 'N/A')}")
            print(f"  🎯 Arbitrage opportunities: {len(data.get('arbs', []))}")
            
            # Show first few opportunities
            arbs = data.get('arbs', [])[:3]
            for i, arb in enumerate(arbs, 1):
                pct = arb.get('pct', 0)
                market = arb.get('market', 'Unknown')
                event = arb.get('event', {})
                teams = event.get('teams', {})
                home = teams.get('home', {}).get('abbreviation', 'HOME')
                away = teams.get('away', {}).get('abbreviation', 'AWAY')
                
                print(f"    #{i}: {pct:.2f}% - {market} ({away} @ {home})")
                
        else:
            print("  ❌ Failed to fetch arbitrage data")
            
    except Exception as e:
        print(f"  ❌ API test failed: {e}")

def test_normalization():
    """Test data normalization with sample data."""
    print("\n🔄 Testing data normalization:")
    
    # Sample arbitrage data (simplified)
    sample_data = {
        "updated": "2025-09-18T02:06:44.752Z",
        "arbs": [
            {
                "id": "test-arb-1",
                "pct": 2.5,
                "market": "Player Passing Yards",
                "event": {
                    "id": "test-event-1",
                    "teams": {
                        "away": {"abbreviation": "BUF", "name": "Buffalo Bills"},
                        "home": {"abbreviation": "MIA", "name": "Miami Dolphins"}
                    },
                    "date": "2025-09-20T20:00:00.000Z",
                    "live": False
                },
                "odds": [
                    {
                        "name": "Josh Allen Over 275.5",
                        "price": "-105",
                        "selection": {
                            "line": 275.5,
                            "name": "Josh Allen",
                            "side": "Over"
                        },
                        "sportsbook": {"id": "draftkings", "name": "DraftKings"},
                        "links": {
                            "desktop": "https://sportsbook.draftkings.com/...",
                            "mobile": "https://mobile.draftkings.com/..."
                        }
                    },
                    {
                        "name": "Josh Allen Under 275.5",
                        "price": "+110",
                        "selection": {
                            "line": 275.5,
                            "name": "Josh Allen", 
                            "side": "Under"
                        },
                        "sportsbook": {"id": "fanduel", "name": "FanDuel"},
                        "links": {
                            "desktop": "https://sportsbook.fanduel.com/...",
                            "mobile": "https://mobile.fanduel.com/..."
                        }
                    }
                ]
            }
        ]
    }
    
    try:
        normalized = normalize_arbitrage_data(sample_data)
        
        if normalized:
            print(f"  ✅ Successfully normalized {len(normalized)} opportunities")
            
            opp = normalized[0]
            print(f"    Sport: {opp['sport']}")
            print(f"    Market: {opp['market_key']}")
            print(f"    Arb %: {opp['arb_percentage']}%")
            print(f"    Over: {opp['over_book']} {opp['over_odds']:+d}")
            print(f"    Under: {opp['under_book']} {opp['under_odds']:+d}")
            print(f"    Game: {opp['game']}")
            
        else:
            print("  ❌ No opportunities normalized")
            
    except Exception as e:
        print(f"  ❌ Normalization test failed: {e}")

def main():
    """Run all tests."""
    print("🧪 OddsBlaze Arbitrage Worker Test Suite")
    print("=" * 50)
    
    test_sport_detection()
    test_api_fetch()
    test_normalization()
    
    print("\n✅ All tests completed!")

if __name__ == "__main__":
    main()





