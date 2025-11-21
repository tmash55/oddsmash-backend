#!/usr/bin/env python3
"""
Popular Markets Worker

Identifies top "viral" market plays (First Basket, Anytime TD, etc.) using 
vs Market Average edge calculation, with RSI/Kambi clone deduplication.

Output Keys (TTL: 300s):
- dashboard:popular-markets:data       - HASH with market arrays
- dashboard:popular-markets:timestamp  - STRING with last update timestamp

Usage:
    python popular_markets_worker.py
    python popular_markets_worker.py --debug
    python popular_markets_worker.py --dry-run

Cron:
    * * * * * /usr/bin/python3 /opt/oddsmash/ingestors/popular_markets_worker.py
"""

import os
import sys
import json
import time
import argparse
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List, Tuple
from collections import defaultdict

import redis
from dotenv import load_dotenv
from loguru import logger

# =============================================================================
# Configuration
# =============================================================================

load_dotenv("/opt/oddsmash/.env", override=False)
load_dotenv()

# Redis configuration (Upstash)
UPSTASH_URL = os.environ.get("UPSTASH_REDIS_REST_URL", "")
UPSTASH_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")

REDIS_HOST = UPSTASH_URL.replace("https://", "").split(":")[0] if UPSTASH_URL else "localhost"
REDIS_PORT = 6379
REDIS_PASSWORD = UPSTASH_TOKEN if UPSTASH_TOKEN else None

# Output keys
OUTPUT_KEY_DATA = "dashboard:popular-markets:data"        # HASH: market -> JSON array
OUTPUT_KEY_TIMESTAMP = "dashboard:popular-markets:timestamp"  # STRING: unix_ms
OUTPUT_TTL = 300  # 5 minutes

# Minimum edge threshold (%) to include in results
MIN_EDGE_THRESHOLD = 10.0

# Minimum books required for meaningful average
MIN_BOOKS_FOR_AVG = 2

# MGET batch size
MGET_BATCH_SIZE = 500

# Logging
logger.add("/opt/oddsmash/logs/popular_markets.log", rotation="10 MB", retention="7 days")

# =============================================================================
# Target Markets Configuration
# =============================================================================

TARGET_MARKETS = [
    # NBA High-Action Markets
    {"key": "player_first_basket", "display": "First Basket", "sport": "nba", "limit": 5},
    {"key": "player_double_double", "display": "Double Double", "sport": "nba", "limit": 3},
    {"key": "player_triple_double", "display": "Triple Double", "sport": "nba", "limit": 2},
    
    # NFL High-Action Markets
    {"key": "player_anytime_td", "display": "Anytime TD", "sport": "nfl", "limit": 5},
    {"key": "player_first_td", "display": "First TD", "sport": "nfl", "limit": 3},
    {"key": "player_anytime_td_scorer", "display": "Anytime TD", "sport": "nfl", "limit": 5},
    {"key": "player_first_td_scorer", "display": "First TD", "sport": "nfl", "limit": 3},
    
    # NHL High-Action Markets  
    {"key": "player_anytime_goal", "display": "Anytime Goal", "sport": "nhl", "limit": 5},
    {"key": "player_first_goal", "display": "First Goal", "sport": "nhl", "limit": 3},
    {"key": "player_anytime_goal_scorer", "display": "Anytime Goal", "sport": "nhl", "limit": 5},
    {"key": "player_first_goal_scorer", "display": "First Goal", "sport": "nhl", "limit": 3},
]

# =============================================================================
# Clone Book Groups (RSI/Kambi Deduplication)
# =============================================================================

# Books that share the same odds provider - only count ONE per group if prices match
CLONE_GROUPS = {
    "kambi": {"betrivers", "barstool", "betparx", "unibet_us", "unibet-us", "ballybet", "bally-bet", "desert_diamond", "desert-diamond"},
    "rush_street": {"betrivers", "sugarhouse", "playsugarhouse"},
    # Add more groups as needed
}

# Reverse lookup: book -> group
BOOK_TO_GROUP = {}
for group, books in CLONE_GROUPS.items():
    for book in books:
        BOOK_TO_GROUP[book] = group

# =============================================================================
# Odds Conversion Utilities
# =============================================================================

def american_to_decimal(odds: int) -> float:
    """Convert American odds to decimal odds."""
    if odds > 0:
        return (odds / 100) + 1
    else:
        return (100 / abs(odds)) + 1

def format_american_odds(odds: int) -> str:
    """Format American odds with +/- prefix."""
    if odds > 0:
        return f"+{odds}"
    return str(odds)


def format_player_name(name: str) -> str:
    """
    Convert player name from various formats to proper display name.
    
    Examples:
        "lebron_james" -> "LeBron James"
        "og_anunoby" -> "OG Anunoby"
        "cj_mccollum" -> "CJ McCollum"
    """
    if not name:
        return name
    
    # Common name prefixes that should stay uppercase
    uppercase_prefixes = {"og", "cj", "pj", "tj", "jj", "rj", "aj", "dj", "kj"}
    
    # Common name parts with special casing
    special_cases = {
        "mccollum": "McCollum",
        "mcconnell": "McConnell",
        "mcdaniels": "McDaniels",
        "mcgee": "McGee",
        "mckenzie": "McKenzie",
        "mckinnie": "McKinnie",
        "mclemore": "McLemore",
        "lebron": "LeBron",
        "demar": "DeMar",
        "derozan": "DeRozan",
        "deandre": "DeAndre",
        "dejounte": "Dejounte",
        "dangelo": "D'Angelo",
        "d'angelo": "D'Angelo",
        "ja": "Ja",
        "jr": "Jr.",
        "ii": "II",
        "iii": "III",
        "iv": "IV",
    }
    
    # Split by underscore or space
    parts = name.replace("_", " ").split()
    formatted_parts = []
    
    for i, part in enumerate(parts):
        part_lower = part.lower()
        
        # Check special cases first
        if part_lower in special_cases:
            formatted_parts.append(special_cases[part_lower])
        # Check uppercase prefixes (first name only)
        elif i == 0 and part_lower in uppercase_prefixes:
            formatted_parts.append(part.upper())
        else:
            # Standard title case
            formatted_parts.append(part.capitalize())
    
    return " ".join(formatted_parts)

# =============================================================================
# Clone Deduplication Logic
# =============================================================================

def get_unique_market_prices(books_data: List[Dict]) -> List[float]:
    """
    Deduplicate clone book prices to get accurate market average.
    
    If multiple books in a clone group have the same price, keep only one.
    If they have different prices (rare), keep both.
    
    Args:
        books_data: [{"book": "fanduel", "price": 200, "decimal": 3.0}, ...]
        
    Returns:
        List of unique decimal prices for averaging
    """
    unique_decimals = []
    seen_groups = {}  # group_name -> set of seen prices
    
    for b in books_data:
        book_id = b.get("book", "").lower()
        decimal_price = b.get("decimal", 0)
        
        if decimal_price <= 1:
            continue
        
        # Check if book belongs to a clone group
        group = BOOK_TO_GROUP.get(book_id)
        
        if group:
            if group not in seen_groups:
                seen_groups[group] = set()
            
            # Round to avoid floating point comparison issues
            price_rounded = round(decimal_price, 3)
            
            if price_rounded in seen_groups[group]:
                # Skip duplicate clone price
                continue
            else:
                # New price for this group
                seen_groups[group].add(price_rounded)
                unique_decimals.append(decimal_price)
        else:
            # Independent book - always keep
            unique_decimals.append(decimal_price)
    
    return unique_decimals

# =============================================================================
# vs Market Average Calculation
# =============================================================================

def calculate_vs_market_avg(best_decimal: float, all_books: List[Dict]) -> Tuple[float, float, int]:
    """
    Calculate edge vs market average with clone deduplication.
    
    Formula: ((Best Payout - Avg Payout) / (Avg Payout - 1)) * 100
    
    We subtract 1 to compare "profit" only, not returned stake.
    
    Args:
        best_decimal: Best available decimal odds
        all_books: List of {"book": str, "price": int, "decimal": float}
        
    Returns:
        Tuple of (edge_percentage, avg_decimal, unique_count)
    """
    # Deduplicate clones
    unique_decimals = get_unique_market_prices(all_books)
    
    if len(unique_decimals) < MIN_BOOKS_FOR_AVG:
        return (0.0, 0.0, 0)
    
    # Calculate average decimal odds
    avg_decimal = sum(unique_decimals) / len(unique_decimals)
    
    if avg_decimal <= 1:
        return (0.0, avg_decimal, len(unique_decimals))
    
    # Calculate % edge vs market average
    # This measures how much better the best odds are vs the average
    edge = ((best_decimal - avg_decimal) / (avg_decimal - 1)) * 100
    
    return (round(edge, 1), round(avg_decimal, 2), len(unique_decimals))

# =============================================================================
# Redis Helpers
# =============================================================================

def get_redis_client() -> redis.Redis:
    """Create Redis client for Upstash."""
    return redis.Redis(
        host=REDIS_HOST,
        port=REDIS_PORT,
        password=REDIS_PASSWORD,
        ssl=True,
        decode_responses=True,
    )

# =============================================================================
# Main Processing Logic
# =============================================================================

def get_odds_for_markets(r: redis.Redis, sport: str, market_keys: List[str]) -> Dict[str, Dict]:
    """
    Fetch odds for specific markets in a sport.
    
    Returns:
        {event_id: {market: {book: {selections}}}}
    """
    # Get active events
    event_ids = list(r.smembers(f"active_events:{sport}"))
    
    if not event_ids:
        return {}
    
    # Build list of odds keys to fetch
    odds_keys = []
    for event_id in event_ids:
        for market_key in market_keys:
            # Scan for this specific market across all books
            cursor = 0
            while True:
                cursor, keys = r.scan(cursor, match=f"odds:{sport}:{event_id}:{market_key}:*", count=500)
                odds_keys.extend(keys)
                if cursor == 0:
                    break
    
    if not odds_keys:
        return {}
    
    # Batch fetch odds data
    odds_data = {}
    
    for i in range(0, len(odds_keys), MGET_BATCH_SIZE):
        batch = odds_keys[i:i + MGET_BATCH_SIZE]
        results = r.mget(*batch)
        
        for key, data in zip(batch, results):
            if not data:
                continue
            
            parts = key.split(":")
            if len(parts) != 5:
                continue
            
            _, _, event_id, market, book = parts
            
            if event_id not in odds_data:
                odds_data[event_id] = {}
            if market not in odds_data[event_id]:
                odds_data[event_id][market] = {}
            
            try:
                odds_data[event_id][market][book] = json.loads(data) if isinstance(data, str) else data
            except json.JSONDecodeError:
                continue
    
    return odds_data


def get_events_metadata(r: redis.Redis, sport: str, event_ids: List[str]) -> Dict[str, Dict]:
    """Fetch event metadata."""
    if not event_ids:
        return {}
    
    event_keys = [f"events:{sport}:{eid}" for eid in event_ids]
    results = r.mget(*event_keys)
    
    events = {}
    for event_id, data in zip(event_ids, results):
        if data:
            try:
                events[event_id] = json.loads(data) if isinstance(data, str) else data
            except json.JSONDecodeError:
                continue
    
    return events


def is_future_game(event_meta: Dict) -> bool:
    """Check if a game is in the future (not started yet)."""
    # Skip live games
    if event_meta.get("is_live", False):
        return False
    
    # Check start time
    start_time_str = event_meta.get("commence_time") or event_meta.get("start_time") or event_meta.get("dt", "")
    if not start_time_str:
        return True  # Assume future if no time
    
    try:
        # Parse ISO timestamp
        if start_time_str.endswith("Z"):
            start_time = datetime.fromisoformat(start_time_str.replace("Z", "+00:00"))
        elif "+" in start_time_str or start_time_str.count("-") > 2:
            start_time = datetime.fromisoformat(start_time_str)
        else:
            start_time = datetime.fromisoformat(start_time_str).replace(tzinfo=timezone.utc)
        
        now = datetime.now(timezone.utc)
        return start_time > now
    except (ValueError, TypeError):
        return True  # Assume future if parsing fails


def find_popular_plays_for_market(
    odds_data: Dict,
    events: Dict,
    market_key: str,
    display_name: str,
    sport: str,
    limit: int
) -> List[Dict]:
    """
    Find top plays for a specific market based on vs Market Avg edge.
    
    Returns list of play objects sorted by edge descending.
    """
    plays = []
    
    for event_id, markets in odds_data.items():
        if market_key not in markets:
            continue
        
        books_data = markets[market_key]
        event_meta = events.get(event_id, {})
        
        # Skip past/live games - only want upcoming
        if not is_future_game(event_meta):
            continue
        
        # Aggregate by player AND side (important for YES/NO markets like double double)
        # Key: (player, side) -> list of {book, price, decimal, link}
        selections = defaultdict(list)
        
        for book, book_selections in books_data.items():
            for sel_key, sel_data in book_selections.items():
                # Parse selection key: {player}|{side}|{line} or {player}|{side}
                parts = sel_key.split("|")
                if len(parts) < 2:
                    continue
                
                player = parts[0]
                side = parts[1] if len(parts) > 1 else "yes"  # Default to yes for binary markets
                
                # Normalize side names
                side_normalized = side.lower()
                if side_normalized in ("over", "yes", "true", "1"):
                    side_normalized = "yes"
                elif side_normalized in ("under", "no", "false", "0"):
                    side_normalized = "no"
                
                # Skip game-level
                if player in ("game", "game_total", "spread", "moneyline"):
                    continue
                
                # Get price
                price_str = sel_data.get("price", "")
                try:
                    price = int(price_str) if price_str else None
                except (ValueError, TypeError):
                    try:
                        price = int(float(price_str))
                    except:
                        price = None
                
                if price is None:
                    continue
                
                decimal = american_to_decimal(price)
                
                # Key includes side to prevent mixing YES/NO
                agg_key = (player, side_normalized)
                
                selections[agg_key].append({
                    "book": book,
                    "price": price,
                    "decimal": decimal,
                    "link": sel_data.get("link", ""),
                    "mobile_link": sel_data.get("mobile_link", ""),
                    "team": sel_data.get("team", ""),
                    "position": sel_data.get("position", ""),
                    "side": side_normalized,
                })
        
        # Calculate edge for each player/side combination
        for (player, side), player_books in selections.items():
            if len(player_books) < MIN_BOOKS_FOR_AVG:
                continue
            
            # For popular markets, we typically want the "yes" side (will score TD, will get DD, etc.)
            # Skip "no" sides for these viral markets
            if side == "no":
                continue
            
            # Find best odds (highest decimal = best payout for bettor)
            best_book = max(player_books, key=lambda x: x["decimal"])
            best_decimal = best_book["decimal"]
            best_price = best_book["price"]
            
            # Calculate vs market avg with clone deduplication
            edge, avg_decimal, unique_count = calculate_vs_market_avg(best_decimal, player_books)
            
            if edge < MIN_EDGE_THRESHOLD:
                continue
            
            # Convert avg decimal back to American for display
            if avg_decimal > 2:
                avg_american = int((avg_decimal - 1) * 100)  # Positive odds
            elif avg_decimal > 1:
                avg_american = int(-100 / (avg_decimal - 1))  # Negative odds
            else:
                avg_american = 0
            
            # Get player metadata from first entry
            first_book = player_books[0]
            
            play = {
                "id": f"{sport}:{event_id}:{market_key}:{player}:{side}:{best_book['book']}",
                "player": format_player_name(player),
                "playerRaw": player,
                "team": first_book.get("team", ""),
                "position": first_book.get("position", ""),
                "market": market_key,
                "marketDisplay": display_name,
                "side": side,
                "bestOdds": best_price,
                "bestOddsFormatted": format_american_odds(best_price),
                "bestOddsDecimal": round(best_decimal, 2),
                "avgOdds": avg_american,
                "avgOddsFormatted": format_american_odds(avg_american) if avg_american else "N/A",
                "avgOddsDecimal": avg_decimal,
                "book": best_book["book"],
                # Links - both mobile (m) and desktop (u)
                "u": best_book.get("link", ""),
                "m": best_book.get("mobile_link", ""),
                "deepLink": best_book.get("mobile_link") or best_book.get("link", ""),
                "vsMarketAvg": edge,
                "bookCount": len(player_books),
                "uniqueBookCount": unique_count,
                "sport": sport,
                "eventId": event_id,
                "homeTeam": event_meta.get("home_team", event_meta.get("home", "")),
                "awayTeam": event_meta.get("away_team", event_meta.get("away", "")),
                "startTime": event_meta.get("commence_time", event_meta.get("start_time", event_meta.get("dt", ""))),
                "isLive": event_meta.get("is_live", False),
            }
            
            plays.append(play)
    
    # Sort by edge descending and limit
    plays.sort(key=lambda x: x["vsMarketAvg"], reverse=True)
    return plays[:limit]


def process_all_markets(r: redis.Redis) -> Dict[str, List[Dict]]:
    """
    Process all target markets and return grouped results.
    
    Returns:
        {display_name: [plays]}
    """
    results = defaultdict(list)
    
    # Group target markets by sport
    markets_by_sport = defaultdict(list)
    for m in TARGET_MARKETS:
        markets_by_sport[m["sport"]].append(m)
    
    for sport, market_configs in markets_by_sport.items():
        logger.info(f"Processing {len(market_configs)} markets for {sport}...")
        
        # Get market keys for this sport
        market_keys = [m["key"] for m in market_configs]
        
        # Fetch odds for these markets
        odds_data = get_odds_for_markets(r, sport, market_keys)
        
        if not odds_data:
            logger.info(f"No odds data for {sport}")
            continue
        
        # Get event metadata
        event_ids = list(odds_data.keys())
        events = get_events_metadata(r, sport, event_ids)
        
        logger.info(f"Found {len(event_ids)} events with target markets for {sport}")
        
        # Process each market
        for market_config in market_configs:
            plays = find_popular_plays_for_market(
                odds_data,
                events,
                market_config["key"],
                market_config["display"],
                sport,
                market_config["limit"]
            )
            
            if plays:
                logger.info(f"  {market_config['display']}: {len(plays)} plays")
                results[market_config["display"]].extend(plays)
    
    # Sort each market's plays by edge and apply limits
    final_results = {}
    for display_name, plays in results.items():
        plays.sort(key=lambda x: x["vsMarketAvg"], reverse=True)
        
        # Find the limit for this market
        limit = 5  # default
        for m in TARGET_MARKETS:
            if m["display"] == display_name:
                limit = m["limit"]
                break
        
        final_results[display_name] = plays[:limit]
    
    return final_results


def store_results(r: redis.Redis, results: Dict[str, List[Dict]], dry_run: bool = False):
    """Store results to Redis."""
    now_ms = int(time.time() * 1000)
    
    total_plays = sum(len(plays) for plays in results.values())
    
    if dry_run:
        logger.info(f"[DRY-RUN] Would store {len(results)} markets, {total_plays} total plays")
        for market, plays in results.items():
            logger.info(f"  {market}:")
            for play in plays:
                logger.info(f"    {play['player']} @ {play['book']}: {play['vsMarketAvg']}% edge")
                logger.info(f"      Best: {play['bestOddsFormatted']} (dec: {play['bestOddsDecimal']})")
                logger.info(f"      Avg:  {play['avgOddsFormatted']} (dec: {play['avgOddsDecimal']})")
                logger.info(f"      Books: {play['bookCount']} total, {play['uniqueBookCount']} unique")
        return
    
    pipe = r.pipeline()
    
    # Clear existing data
    pipe.delete(OUTPUT_KEY_DATA)
    
    # Store each market's plays
    for market_display, plays in results.items():
        # Use market display name as key (sanitized)
        market_key = market_display.lower().replace(" ", "_").replace("-", "_")
        pipe.hset(OUTPUT_KEY_DATA, market_key, json.dumps(plays, separators=(",", ":")))
    
    # Set timestamp
    pipe.set(OUTPUT_KEY_TIMESTAMP, str(now_ms))
    
    # Set TTL
    pipe.expire(OUTPUT_KEY_DATA, OUTPUT_TTL)
    pipe.expire(OUTPUT_KEY_TIMESTAMP, OUTPUT_TTL)
    
    pipe.execute()
    
    logger.info(f"Stored {len(results)} markets, {total_plays} total plays to Redis")


# =============================================================================
# Main Entry Point
# =============================================================================

def main():
    global MIN_EDGE_THRESHOLD
    
    parser = argparse.ArgumentParser(description="Popular Markets Worker")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    parser.add_argument("--dry-run", action="store_true", help="Don't write to Redis")
    parser.add_argument("--min-edge", type=float, default=10.0, 
                        help="Minimum edge threshold (default: 10.0)")
    args = parser.parse_args()
    
    MIN_EDGE_THRESHOLD = args.min_edge
    
    if args.debug:
        logger.level("DEBUG")
    
    logger.info(f"Starting Popular Markets Worker (min edge: {MIN_EDGE_THRESHOLD}%)")
    start_time = time.time()
    
    try:
        r = get_redis_client()
        r.ping()
        logger.info("Connected to Redis")
    except Exception as e:
        logger.error(f"Failed to connect to Redis: {e}")
        sys.exit(1)
    
    # Process all markets
    results = process_all_markets(r)
    
    # Store results
    store_results(r, results, dry_run=args.dry_run)
    
    elapsed = time.time() - start_time
    total_plays = sum(len(plays) for plays in results.values())
    logger.info(f"Completed in {elapsed:.2f}s. {len(results)} markets, {total_plays} plays")
    
    # Print summary
    if results:
        logger.info("Top plays by market:")
        for market, plays in sorted(results.items()):
            if plays:
                top = plays[0]
                logger.info(f"  {market}: {top['player']} @ {top['book']} {top['bestOddsFormatted']} ({top['vsMarketAvg']}% edge)")


if __name__ == "__main__":
    main()
