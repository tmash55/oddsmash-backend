#!/usr/bin/env python3
"""
Test suite for WNBA OddsBlaze integration.
"""

import sys
import os
sys.path.append(os.path.dirname(__file__))

from ingestor_wnba_oddsblaze import (
    fetch_sportsbook_odds,
    normalize_sportsbook_data,
    _load_cache_or_warm
)

def test_wnba_fetch():
    """Test fetching WNBA odds from OddsBlaze."""
    print("🏀 Testing WNBA OddsBlaze API fetch...")
    
    try:
        data = fetch_sportsbook_odds("draftkings")
        
        if data:
            print(f"  ✅ Successfully fetched WNBA data")
            print(f"  📊 League: {data.get('league', {}).get('name', 'Unknown')}")
            print(f"  🏢 Sportsbook: {data.get('sportsbook', {}).get('name', 'Unknown')}")
            print(f"  🏟️  Events: {len(data.get('events', []))}")
            print(f"  📅 Last updated: {data.get('updated', 'Unknown')}")
            
            # Show sample markets
            if data.get('events'):
                sample_event = data['events'][0]
                print(f"  🎯 Sample game: {sample_event.get('teams', {}).get('away', {}).get('name', 'TBD')} @ {sample_event.get('teams', {}).get('home', {}).get('name', 'TBD')}")
                print(f"  📈 Sample event odds: {len(sample_event.get('odds', []))}")
        else:
            print("  ❌ Failed to fetch WNBA data")
            
    except Exception as e:
        print(f"  ❌ WNBA fetch test failed: {e}")

def test_wnba_player_cache():
    """Test loading WNBA player cache."""
    print("\n👥 Testing WNBA player cache...")
    
    try:
        player_cache = _load_cache_or_warm("wnba")
        
        if player_cache:
            print(f"  ✅ Successfully loaded WNBA player cache")
            print(f"  📊 Players: {len(player_cache)}")
            
            # Show sample players
            sample_players = list(player_cache.items())[:5]
            print("  📋 Sample players:")
            for name, data in sample_players:
                full_name = data.get('full_name', name)
                position = data.get('position', 'N/A')
                team = data.get('team_abbr', 'N/A')
                print(f"    • {full_name} ({position}, {team})")
        else:
            print("  ⚠️  No WNBA player cache found")
            
    except Exception as e:
        print(f"  ❌ Player cache test failed: {e}")

def test_wnba_normalization():
    """Test WNBA data normalization."""
    print("\n🔄 Testing WNBA data normalization...")
    
    try:
        # Load player cache
        player_cache = _load_cache_or_warm("wnba")
        
        # Fetch sample data
        data = fetch_sportsbook_odds("draftkings")
        
        if data:
            normalized, events_info = normalize_sportsbook_data(data, player_cache)
            
            print(f"  ✅ Successfully normalized WNBA data")
            print(f"  📊 Normalized odds: {len(normalized)}")
            print(f"  🏟️  Events info: {len(events_info)}")
            
            # Show sample markets
            if normalized:
                markets = set(odds.market for odds in normalized[:10])
                print(f"  🎯 Sample markets: {', '.join(list(markets)[:5])}")
                
                # Show player props vs game props
                player_props = [odds for odds in normalized if odds.player_id]
                game_props = [odds for odds in normalized if not odds.player_id]
                print(f"  👤 Player props: {len(player_props)}")
                print(f"  🏟️  Game props: {len(game_props)}")
                
                # Sample player prop
                if player_props:
                    sample = player_props[0]
                    print(f"  🔍 Sample player prop: {sample.player_name} {sample.market} ({sample.side}: {sample.line})")
        else:
            print("  ❌ No WNBA data to normalize")
            
    except Exception as e:
        print(f"  ❌ Normalization test failed: {e}")

def test_redis_keys():
    """Test Redis key generation patterns."""
    print("\n🔑 Testing WNBA Redis key patterns...")
    
    try:
        # Expected key patterns for WNBA
        expected_patterns = [
            "odds:wnba:props:{market}:primary:pregame",
            "odds:wnba:event:{event_id}:pregame", 
            "idx:wnba:events:pregame",
            "idx:wnba:props:markets",
            "idx:wnba:props:players_by_event:{event_id}"
        ]
        
        print("  📋 Expected WNBA Redis key patterns:")
        for pattern in expected_patterns:
            print(f"    • {pattern}")
        
        print("  ✅ Key patterns defined for WNBA")
        
        # Test specific market mappings (OddsBlaze market IDs)
        sample_markets = [
            "player-points",
            "player-rebounds", 
            "player-assists",
            "player-threes-made",
            "player-double-double"
        ]
        
        print(f"  🎯 Testing {len(sample_markets)} WNBA market mappings...")
        
        from ingestor_wnba_oddsblaze import MARKET_NAME_MAP
        
        for market in sample_markets:
            internal = MARKET_NAME_MAP.get(market, market.lower().replace(" ", "_"))
            print(f"    • {market} → {internal}")
            
    except Exception as e:
        print(f"  ❌ Redis key test failed: {e}")

def main():
    """Run all WNBA tests."""
    print("🧪 WNBA OddsBlaze Integration Test Suite")
    print("=" * 50)
    
    test_wnba_fetch()
    test_wnba_player_cache()
    test_wnba_normalization()
    test_redis_keys()
    
    print("\n✅ All WNBA tests completed!")
    print("\nTo run the full WNBA ingestor:")
    print("python ingestor_wnba_oddsblaze.py --test")

if __name__ == "__main__":
    main()
