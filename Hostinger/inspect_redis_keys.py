#!/usr/bin/env python3
"""Quick script to inspect the Redis keys created by OddsBlaze integration."""

import argparse
import json
import os
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

import redis
from dotenv import load_dotenv
_redis: Optional[redis.Redis] = None


def load_env_if_present(env_path: Path) -> None:
    if env_path.is_file():
        load_dotenv(env_path)


def redis_client() -> redis.Redis:
    """Return a singleton redis‑py client configured for Upstash credentials."""

    global _redis
    if _redis is not None:
        return _redis

    url = os.getenv("UPSTASH_REDIS_URL")
    if url:
        _redis = redis.from_url(url, ssl=True, decode_responses=True)
        return _redis

    rest_url = os.getenv("UPSTASH_REDIS_REST_URL")
    token = os.getenv("UPSTASH_REDIS_REST_TOKEN")
    if not rest_url or not token:
        raise EnvironmentError("Must set UPSTASH_REDIS_URL or both UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN")
    host = rest_url.replace("https://", "").split("/")[0]
    _redis = redis.Redis(host=host, port=6379, password=token, ssl=True, decode_responses=True)
    return _redis


def human_bytes(num: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if abs(num) < 1024.0:
            return f"{num:.1f}{unit}"
        num /= 1024.0
    return f"{num:.1f}TB"


def safe_json_load(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None


def preview_index_value(label: str, value: Optional[str]) -> None:
    if not value:
        print(f"  {label}: (empty)")
        return
    parsed = safe_json_load(value)
    if parsed is None:
        print(f"  {label}: {value}")
        return
    if isinstance(parsed, dict):
        keys = list(parsed.keys())[:5]
        print(f"  {label}: {len(parsed)} entries -> {keys}...")
    elif isinstance(parsed, Iterable):
        items = list(parsed)[:5]
        print(f"  {label}: {len(parsed)} entries -> {items}...")
    else:
        print(f"  {label}: {parsed}")


def inspect_redis_keys(sport: str, scope: str, limit: int) -> None:
    """Inspect the Redis keys created by OddsBlaze integration."""
    r = redis_client()
    
    print("🔍 Inspecting OddsBlaze Redis Keys")
    print("=" * 50)
    
    # 1. Check market keys
    print("\n📊 Market Keys:")
    pattern = f"odds:{sport}:props:*:primary:{scope}"
    market_keys = sorted(r.keys(pattern))
    print(f"Found {len(market_keys)} market keys")
    
    # Show a few sample market keys
    for i, key_str in enumerate(market_keys[:limit]):
        size = r.memory_usage(key_str) or 0
        print(f"  {key_str} ({human_bytes(size)})")
        
        # Show content of first key
        if i == 0:
            content = r.get(key_str)
            if content:
                try:
                    data = json.loads(content)
                    event_count = len(data.get("events", {}))
                    total_players = sum(len(event_data.get("players", {})) 
                                      for event_data in data.get("events", {}).values())
                    print(f"    Content: {event_count} events, {total_players} players")
                    
                    # Show sample player
                    for event_id, event_data in data.get("events", {}).items():
                        players = event_data.get("players", {})
                        if players:
                            player_id, player_data = next(iter(players.items()))
                            print(f"    Sample player: {player_data.get('name', 'Unknown')} ({player_data.get('position', '?')})")
                            books = list(player_data.get("books", {}).keys())
                            print(f"    Books: {', '.join(books)}")
                            break
                        break
                except json.JSONDecodeError:
                    print("    Invalid JSON content")
    
    # 2. Check event keys
    print(f"\n🎮 Event Keys:")
    event_keys = sorted(r.keys(f"odds:{sport}:event:*:{scope}"))
    print(f"Found {len(event_keys)} event keys")
    
    # Show sample event
    if event_keys:
        sample_key = event_keys[0]
        content = r.get(sample_key)
        if content:
            try:
                data = json.loads(content)
                event_info = data.get("event", {})
                markets = data.get("markets", {})
                print(f"  Sample event: {event_info.get('home', '?')} vs {event_info.get('away', '?')}")
                print(f"  Markets: {len(markets)} ({list(markets.keys())[:3]}...)")
            except json.JSONDecodeError:
                print("  Invalid JSON content")
    
    # 3. Check navigation indexes
    print(f"\n🗂️ Navigation Indexes:")
    
    # Events index
    events_index_key = f"idx:{sport}:events:{scope}"
    events_count = r.zcard(events_index_key)
    print(f"  Events index: {events_count} events")
    
    # Markets index
    markets_index_key = f"idx:{sport}:props:markets"
    markets_value = r.get(markets_index_key)
    if markets_value:
        parsed_markets = safe_json_load(markets_value) or []
        market_count = len(parsed_markets)
    else:
        parsed_markets = []
        market_count = 0
    print(f"  Markets index: {market_count} markets")
    if parsed_markets:
        print(f"  Sample markets: {parsed_markets[:5]}")
    
    # Events by market index
    if parsed_markets:
        sample_market = parsed_markets[0]
        market_events_key = f"idx:{sport}:props:{sample_market}:events:{scope}"
        preview_index_value(f"Events for market '{sample_market}'", r.get(market_events_key))

    # 4. Check TTLs
    print(f"\n⏰ TTL Information:")
    if market_keys:
        sample_market = market_keys[0]
        ttl = r.ttl(sample_market)
        print(f"  Market key TTL: {ttl} seconds (~{ttl//60} minutes)")
    
    if event_keys:
        ttl = r.ttl(event_keys[0])
        print(f"  Event key TTL: {ttl} seconds (~{ttl//60} minutes)")
    
    # 5. Summary
    print(f"\n📋 Summary:")
    print(f"  Total Redis keys scanned: {len(market_keys) + len(event_keys)}")
    print(f"  Market keys: {len(market_keys)}")
    print(f"  Event keys: {len(event_keys)}")
    print(f"  Navigation indexes: 2+")
    
    # Check if alternates exist
    alt_keys = r.keys(f"odds:{sport}:props:*:alts:*:{scope}")
    print(f"  Alternate line keys: {len(alt_keys)}")


def main() -> None:
    # Load env files automatically (current working directory and script directory)
    cwd = Path.cwd()
    script_dir = Path(__file__).resolve().parent

    for base in {cwd, script_dir}:
        load_env_if_present(base / ".env.local")
        load_env_if_present(base / ".env")

    parser = argparse.ArgumentParser(description="Inspect OddsBlaze Redis Keys")
    parser.add_argument("--sport", default="nfl", help="Sport code, e.g. nfl, ncaaf, mlb")
    parser.add_argument("--scope", default="pregame", choices=["pregame", "live"], help="Scope to inspect")
    parser.add_argument("--limit", type=int, default=5, help="How many market keys to preview")
    args = parser.parse_args()

    inspect_redis_keys(args.sport, args.scope, max(args.limit, 1))

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()


