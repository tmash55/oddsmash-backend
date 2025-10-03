#!/usr/bin/env python3
"""
Test suite for MLB OddsBlaze integration.
"""

import sys
import os
sys.path.append(os.path.dirname(__file__))

from ingestor_mlb_oddsblaze import (
    fetch_sportsbook_odds,
    normalize_sportsbook_data,
    _load_cache_or_warm
)

def test_mlb_fetch():
    """Test fetching MLB odds from OddsBlaze."""
    print("⚾ Testing MLB OddsBlaze API fetch...")
    
    try:
        data = fetch_sportsbook_odds("draftkings")
        
        if data:
            print(f"  ✅ Successfully fetched MLB data")
            print(f"  📊 League: {data.get('league', {}).get('name', 'Unknown')}")
            print(f"  🏢 Sportsbook: {data.get('sportsbook', {}).get('name', 'Unknown')}")
            print(f"  🏟️  Events: {len(data.get('events', []))}")
            print(f"  📅 Last updated: {data.get('updated', 'Unknown')}")
            
            # Show sample markets
            if data.get('events'):
                sample_event = data['events'][0]
                teams = sample_event.get('teams', {})
                away_team = teams.get('away', {}).get('name', 'TBD')
                home_team = teams.get('home', {}).get('name', 'TBD')
                is_live = sample_event.get('live', False)
                live_status = "🔴 LIVE" if is_live else "📅 Scheduled"
                
                print(f"  🎯 Sample game: {away_team} @ {home_team} ({live_status})")
                print(f"  📈 Sample event odds: {len(sample_event.get('odds', []))}")
                
                # Show sample market types
                markets = set()
                for odds_item in sample_event.get('odds', [])[:10]:
                    market = odds_item.get('market', '')
                    if market:
                        markets.add(market)
                print(f"  🎲 Sample markets: {', '.join(list(markets)[:5])}")
        else:
            print("  ❌ Failed to fetch MLB data")
            
    except Exception as e:
        print(f"  ❌ MLB fetch test failed: {e}")

def test_mlb_player_cache():
    """Test loading MLB player cache."""
    print("\n👥 Testing MLB player cache...")
    
    try:
        player_cache = _load_cache_or_warm("mlb")
        
        if player_cache:
            print(f"  ✅ Successfully loaded MLB player cache")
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
            print("  ⚠️  No MLB player cache found")
            
    except Exception as e:
        print(f"  ❌ Player cache test failed: {e}")

def test_mlb_normalization():
    """Test MLB data normalization."""
    print("\n🔄 Testing MLB data normalization...")
    
    try:
        # Load player cache
        player_cache = _load_cache_or_warm("mlb")
        
        # Fetch sample data
        data = fetch_sportsbook_odds("draftkings")
        
        if data:
            normalized, events_info = normalize_sportsbook_data(data, player_cache)
            
            print(f"  ✅ Successfully normalized MLB data")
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
                    
                # Sample game prop
                if game_props:
                    sample = game_props[0]
                    print(f"  🔍 Sample game prop: {sample.market} ({sample.side}: {sample.line})")
        else:
            print("  ❌ No MLB data to normalize")
            
    except Exception as e:
        print(f"  ❌ Normalization test failed: {e}")

def test_redis_keys():
    """Test Redis key generation patterns."""
    print("\n🔑 Testing MLB Redis key patterns...")
    
    try:
        # Expected key patterns for MLB
        expected_patterns = [
            "odds:mlb:props:{market}:primary:pregame",
            "odds:mlb:event:{event_id}:pregame", 
            "idx:mlb:events:pregame",
            "idx:mlb:props:markets",
            "idx:mlb:props:players_by_event:{event_id}"
        ]
        
        print("  📋 Expected MLB Redis key patterns:")
        for pattern in expected_patterns:
            print(f"    • {pattern}")
        
        print("  ✅ Key patterns defined for MLB")
        
        # Test specific market mappings
        sample_markets = [
            "Moneyline",
            "Run Line", 
            "Total Runs",
            "Player Hits",
            "Player RBIs",
            "Pitcher Strikeouts"
        ]
        
        print(f"  🎯 Testing {len(sample_markets)} MLB market mappings...")
        
        from ingestor_mlb_oddsblaze import MARKET_NAME_MAP
        
        for market in sample_markets:
            internal = MARKET_NAME_MAP.get(market, market.lower().replace(" ", "_"))
            print(f"    • {market} → {internal}")
            
    except Exception as e:
        print(f"  ❌ Redis key test failed: {e}")

def test_mlb_market_detection():
    """Test MLB-specific market detection logic."""
    print("\n🎲 Testing MLB market detection...")
    
    try:
        from ingestor_mlb_oddsblaze import GAME_MARKETS, PLAYER_MARKET_KEYWORDS
        
        print(f"  📊 Game markets defined: {len(GAME_MARKETS)}")
        print(f"  👤 Player market keywords: {len(PLAYER_MARKET_KEYWORDS)}")
        
        # Test game market examples
        game_market_examples = ["moneyline", "run-line", "total-runs"]
        print("  🏟️  Game market examples:")
        for market in game_market_examples:
            is_game = market in GAME_MARKETS
            print(f"    • {market}: {'✅ Game' if is_game else '❌ Not Game'}")
        
        # Test player market examples
        player_market_examples = ["player-hits", "player-rbis", "pitcher-strikeouts"]
        print("  👤 Player market examples:")
        for market in player_market_examples:
            is_player = market in PLAYER_MARKET_KEYWORDS
            print(f"    • {market}: {'✅ Player' if is_player else '❌ Not Player'}")
            
    except Exception as e:
        print(f"  ❌ Market detection test failed: {e}")

def main():
    """Run all MLB tests."""
    print("🧪 MLB OddsBlaze Integration Test Suite")
    print("=" * 50)
    
    test_mlb_fetch()
    test_mlb_player_cache()
    test_mlb_normalization()
    test_redis_keys()
    test_mlb_market_detection()
    
    print("\n✅ All MLB tests completed!")
    print("\nTo run the full MLB ingestor:")
    print("python ingestor_mlb_oddsblaze.py --test")

if __name__ == "__main__":
    main()





