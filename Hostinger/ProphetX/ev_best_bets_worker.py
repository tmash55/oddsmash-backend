#!/usr/bin/env python3
"""
EV Best Bets Worker

Scans granular odds keys to find +EV bets using Pinnacle as the sharp reference.
Uses Power Method de-vig for fair probability calculation.

Output Keys (TTL: 300s):
- dashboard:best-bets:ev     - ZSET sorted by EV%
- dashboard:best-bets:data   - HASH with bet objects as JSON
- dashboard:best-bets:timestamp - STRING with last update timestamp

Usage:
    python ev_best_bets_worker.py
    python ev_best_bets_worker.py --sports nba,nfl
    python ev_best_bets_worker.py --debug
    python ev_best_bets_worker.py --dry-run

Cron:
    * * * * * /usr/bin/python3 /opt/oddsmash/ingestors/ev_best_bets_worker.py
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
from supabase import create_client, Client

# =============================================================================
# Configuration
# =============================================================================

load_dotenv("/opt/oddsmash/.env", override=False)
load_dotenv()

# Redis configuration (Upstash)
UPSTASH_URL = os.environ.get("UPSTASH_REDIS_REST_URL", "")
UPSTASH_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")

# Parse Upstash URL to get host
REDIS_HOST = UPSTASH_URL.replace("https://", "").split(":")[0] if UPSTASH_URL else "localhost"
REDIS_PORT = 6379
REDIS_PASSWORD = UPSTASH_TOKEN if UPSTASH_TOKEN else None

# Supabase configuration (matches calculate_hit_rates_optimized.py pattern)
SUPABASE_URL = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL") or ""
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY") or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY") or ""

# Output keys
OUTPUT_KEY_EV = "dashboard:best-bets:ev"           # ZSET: score=EV%, member=bet_id
OUTPUT_KEY_DATA = "dashboard:best-bets:data"       # HASH: field=bet_id, value=JSON
OUTPUT_KEY_TIMESTAMP = "dashboard:best-bets:timestamp"  # STRING: unix_ms
OUTPUT_KEY_STATS = "dashboard:ev-stats:latest"     # STRING: JSON stats for dashboard
OUTPUT_TTL = 300  # 5 minutes

# Sharp reference book
SHARP_BOOK = "pinnacle"

# EV Filter settings
MIN_EV = 0.5       # Minimum EV% to include
MAX_EV = 20.0      # Maximum EV% (filter outliers/errors)
MIN_BOOKS = 2      # Minimum books offering the line

# Soft books to calculate EV for (exclude sharp books)
SOFT_BOOKS = {
    "draftkings", "fanduel", "betmgm", "caesars", "betrivers", 
    "bally-bet", "hard-rock", "fanatics", "circa", 
    "betparx", "thescore", "fliff", "bet365", "fanduel-yourway", "prophetx"
}

# Sports to scan (uses granular odds keys - works for any sport with active_events:{sport})
DEFAULT_SPORTS = ["nba", "nfl", "nhl"]

# Logging
logger.add("/opt/oddsmash/logs/ev_best_bets.log", rotation="10 MB", retention="7 days")

# =============================================================================
# Market Display Names
# =============================================================================

MARKET_DISPLAY_NAMES = {
    # Points
    "player_points": "Points",
    "player_pts": "Points",
    
    # Rebounds  
    "player_rebounds": "Rebounds",
    "player_reb": "Rebounds",
    "player_total_rebounds": "Rebounds",
    
    # Assists
    "player_assists": "Assists",
    "player_ast": "Assists",
    
    # Three Pointers
    "player_threes": "3-Pointers",
    "player_threes_made": "3-Pointers",
    "player_3pm": "3-Pointers",
    "player_three_pointers_made": "3-Pointers",
    
    # Steals
    "player_steals": "Steals",
    "player_stl": "Steals",
    
    # Blocks
    "player_blocks": "Blocks",
    "player_blk": "Blocks",
    
    # Turnovers
    "player_turnovers": "Turnovers",
    "player_tov": "Turnovers",
    
    # Combo Stats
    "player_points_rebounds_assists": "Pts+Reb+Ast",
    "player_pra": "Pts+Reb+Ast",
    "player_points_rebounds": "Pts+Reb",
    "player_pr": "Pts+Reb",
    "player_points_assists": "Pts+Ast",
    "player_pa": "Pts+Ast",
    "player_rebounds_assists": "Reb+Ast",
    "player_ra": "Reb+Ast",
    "player_blocks_steals": "Blk+Stl",
    "player_bs": "Blk+Stl",
    
    # Double/Triple Doubles
    "player_double_double": "Double-Double",
    "player_triple_double": "Triple-Double",
    
    # Fantasy Points
    "player_fantasy_points": "Fantasy Pts",
    
    # NFL Markets
    "player_passing_yards": "Pass Yds",
    "player_passing_tds": "Pass TDs",
    "player_rushing_yards": "Rush Yds",
    "player_receiving_yards": "Rec Yds",
    "player_receptions": "Receptions",
    "player_rushing_receiving_yards": "Rush+Rec Yds",
    "player_touchdowns": "Touchdowns",
    "player_interceptions": "INTs",
    "player_completions": "Completions",
    "player_attempts": "Attempts",
    
    # NHL Markets
    "player_goals": "Goals",
    "player_shots": "Shots",
    "player_saves": "Saves",
    "player_goals_assists": "Goals+Assists",
}

def get_market_display(market: str) -> str:
    """Get display name for a market code."""
    return MARKET_DISPLAY_NAMES.get(market, market.replace("player_", "").replace("_", " ").title())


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


def prob_to_american(prob: float) -> int:
    """Convert probability (0-1) to American odds."""
    if prob <= 0 or prob >= 1:
        return 0
    if prob >= 0.5:
        return int(-100 * prob / (1 - prob))
    else:
        return int(100 * (1 - prob) / prob)

# =============================================================================
# Odds Conversion Utilities
# =============================================================================

def american_to_implied_prob(odds: int) -> float:
    """Convert American odds to implied probability."""
    if odds < 0:
        return abs(odds) / (abs(odds) + 100)
    else:
        return 100 / (odds + 100)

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

# =============================================================================
# De-vig Methods
# =============================================================================

def devig_power(over_odds: int, under_odds: int) -> Tuple[float, float]:
    """
    De-vig using Power Method - handles favorite/longshot bias.
    
    Finds k where p_over^k + p_under^k = 1 using binary search.
    
    Args:
        over_odds: American odds for over
        under_odds: American odds for under
        
    Returns:
        (fair_prob_over, fair_prob_under) tuple
    """
    p_over = american_to_implied_prob(over_odds)
    p_under = american_to_implied_prob(under_odds)
    
    # Sanity check
    if p_over <= 0 or p_over >= 1 or p_under <= 0 or p_under >= 1:
        # Fallback to simple normalization
        total = p_over + p_under
        return (p_over / total, p_under / total) if total > 0 else (0.5, 0.5)
    
    # Binary search for k where p_over^k + p_under^k = 1
    def f(k: float) -> float:
        return (p_over ** k) + (p_under ** k) - 1
    
    k_low, k_high = 0.5, 2.0
    
    # 50 iterations is plenty for convergence
    for _ in range(50):
        k = (k_low + k_high) / 2
        if f(k) > 0:
            k_low = k
        else:
            k_high = k
    
    k = (k_low + k_high) / 2
    fair_prob_over = p_over ** k
    fair_prob_under = p_under ** k
    
    return (fair_prob_over, fair_prob_under)

# =============================================================================
# EV Calculation
# =============================================================================

def calculate_ev(fair_prob: float, book_odds: int) -> float:
    """
    Calculate EV% for a book's odds given fair probability.
    
    EV = (fair_prob * decimal_odds) - 1
    
    Args:
        fair_prob: Fair probability (0-1)
        book_odds: American odds from the book
        
    Returns:
        EV as percentage (e.g., 3.2 for 3.2% EV)
    """
    book_decimal = american_to_decimal(book_odds)
    ev = (fair_prob * book_decimal) - 1
    return ev * 100  # Return as percentage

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

def parse_selection_key(key: str) -> Optional[Dict[str, Any]]:
    """
    Parse a selection key like 'LeBron James|over|25.5' into components.
    
    Returns dict with player, side, line or None if invalid.
    """
    parts = key.split("|")
    if len(parts) != 3:
        return None
    
    player, side, line_str = parts
    
    # Validate side
    if side not in ("over", "under"):
        return None
    
    # Parse line
    try:
        line = float(line_str)
    except ValueError:
        return None
    
    return {
        "player": player,
        "side": side,
        "line": line,
    }

# =============================================================================
# Main Processing Logic
# =============================================================================

MGET_BATCH_SIZE = 500  # Batch size for MGET operations

def get_all_odds_for_sport(r: redis.Redis, sport: str) -> Tuple[Dict, Dict]:
    """
    Efficiently fetch all odds for a sport using MGET batching.
    
    Returns:
        (odds_data, events) tuple where:
        - odds_data: {event_id: {market: {book: {selections}}}}
        - events: {event_id: {home_team, away_team, start_time, is_live}}
    """
    # Step 1: Get active events from SET (single command)
    event_ids = list(r.smembers(f"active_events:{sport}"))
    
    if not event_ids:
        logger.debug(f"No active events for {sport}")
        return {}, {}
    
    logger.info(f"Found {len(event_ids)} active events for {sport}")
    
    # Step 2: Get all odds keys using SCAN (per event)
    odds_keys = []
    for event_id in event_ids:
        cursor = 0
        while True:
            cursor, keys = r.scan(cursor, match=f"odds:{sport}:{event_id}:*", count=1000)
            odds_keys.extend(keys)
            if cursor == 0:
                break
    
    logger.info(f"Found {len(odds_keys)} odds keys to fetch for {sport}")
    
    # Step 3: Batch fetch odds data using MGET
    odds_data = {}
    
    for i in range(0, len(odds_keys), MGET_BATCH_SIZE):
        batch = odds_keys[i:i + MGET_BATCH_SIZE]
        results = r.mget(*batch)
        
        for key, data in zip(batch, results):
            if not data:
                continue
            
            # Parse key: odds:{sport}:{event_id}:{market}:{book}
            parts = key.split(":")
            if len(parts) != 5:
                continue
            
            _, _, event_id, market, book = parts
            
            # Skip non-player markets
            if not market.startswith("player_"):
                continue
            
            # Initialize nested structure
            if event_id not in odds_data:
                odds_data[event_id] = {}
            if market not in odds_data[event_id]:
                odds_data[event_id][market] = {}
            
            # Parse JSON
            try:
                odds_data[event_id][market][book] = json.loads(data) if isinstance(data, str) else data
            except json.JSONDecodeError:
                continue
    
    # Step 4: Batch fetch event details using MGET
    event_keys = [f"events:{sport}:{eid}" for eid in event_ids]
    events_raw = r.mget(*event_keys)
    
    events = {}
    for event_id, data in zip(event_ids, events_raw):
        if data:
            try:
                events[event_id] = json.loads(data) if isinstance(data, str) else data
            except json.JSONDecodeError:
                continue
    
    return odds_data, events


def aggregate_odds_data(odds_data: Dict, events: Dict) -> Dict[Tuple, Dict]:
    """
    Aggregate odds data by (event_id, market, player, line).
    
    Returns:
        Dict mapping (event_id, market, player, line) -> {
            "books": {book: {"over": price, "under": price, ...}},
            "event_meta": {...},
            "player_data": {...}
        }
    """
    aggregated = defaultdict(lambda: {"books": {}, "event_meta": {}, "player_data": {}})
    
    for event_id, markets in odds_data.items():
        event_meta = events.get(event_id, {})
        
        for market, books in markets.items():
            for book, selections in books.items():
                for sel_key, sel_data in selections.items():
                    # Parse selection key: {player}|{side}|{line}
                    parts = sel_key.split("|")
                    if len(parts) != 3:
                        continue
                    
                    player, side, line_str = parts
                    
                    # Skip game-level props
                    if player in ("game_total", "spread", "moneyline"):
                        continue
                    
                    # Validate side
                    if side not in ("over", "under"):
                        continue
                    
                    # Parse line
                    try:
                        line = float(line_str)
                    except ValueError:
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
                    
                    # Aggregate key
                    agg_key = (event_id, market, player, line)
                    
                    # Store event meta and player data (once per agg_key)
                    if not aggregated[agg_key]["event_meta"]:
                        aggregated[agg_key]["event_meta"] = {
                            "is_live": event_meta.get("is_live", False),
                            "home_team": event_meta.get("home_team", event_meta.get("home", "")),
                            "away_team": event_meta.get("away_team", event_meta.get("away", "")),
                            "start_time": event_meta.get("commence_time", event_meta.get("start_time", event_meta.get("dt", ""))),
                        }
                        aggregated[agg_key]["player_data"] = {
                            "player": player,
                            "team": sel_data.get("team", ""),
                            "position": sel_data.get("position", ""),
                            "player_id": sel_data.get("player_id", ""),
                        }
                    
                    # Store book price
                    if book not in aggregated[agg_key]["books"]:
                        aggregated[agg_key]["books"][book] = {}
                    
                    aggregated[agg_key]["books"][book][side] = price
                    
                    # Store links
                    if sel_data.get("link"):
                        aggregated[agg_key]["books"][book][f"{side}_link"] = sel_data["link"]
                    if sel_data.get("mobile_link"):
                        aggregated[agg_key]["books"][book][f"{side}_mobile"] = sel_data["mobile_link"]
    
    return dict(aggregated)

def calculate_ev_bets(
    aggregated: Dict[Tuple, Dict],
    sport: str
) -> List[Dict[str, Any]]:
    """
    Calculate EV for all bets using Pinnacle as sharp reference.
    
    Returns list of bet objects sorted by EV descending.
    """
    ev_bets = []
    
    for (event_id, market, player, line), data in aggregated.items():
        books = data["books"]
        event_meta = data["event_meta"]
        player_data = data.get("player_data", {})
        
        # Skip live/past games - only want upcoming pregame bets
        if not is_future_game(event_meta):
            continue
        
        # Need Pinnacle for sharp reference
        if SHARP_BOOK not in books:
            continue
        
        sharp = books[SHARP_BOOK]
        
        # Need both sides from sharp
        sharp_over = sharp.get("over")
        sharp_under = sharp.get("under")
        
        if sharp_over is None or sharp_under is None:
            continue
        
        # De-vig to get fair probabilities
        try:
            fair_over, fair_under = devig_power(sharp_over, sharp_under)
        except Exception as e:
            logger.debug(f"De-vig failed for {player} {market} {line}: {e}")
            continue
        
        # Check MIN_BOOKS requirement
        books_with_line = [b for b in books if b != SHARP_BOOK and b in SOFT_BOOKS]
        if len(books_with_line) < MIN_BOOKS - 1:  # -1 because we count Pinnacle separately
            continue
        
        # Calculate EV for each soft book
        for book in books_with_line:
            book_data = books[book]
            
            # Check over side
            if "over" in book_data:
                book_price = book_data["over"]
                ev = calculate_ev(fair_over, book_price)
                
                if MIN_EV <= ev <= MAX_EV:
                    bet_id = f"{sport}:{event_id}:{market}:{line}:over:{book}"
                    
                    # Calculate fair odds from probability
                    fair_odds_over = prob_to_american(fair_over)
                    
                    bet_obj = {
                        "id": bet_id,
                        "player": format_player_name(player),
                        "playerRaw": player,
                        "team": player_data.get("team", ""),
                        "homeTeam": event_meta.get("home_team", event_meta.get("home", "")),
                        "awayTeam": event_meta.get("away_team", event_meta.get("away", "")),
                        "market": market,
                        "marketDisplay": get_market_display(market),
                        "line": line,
                        "side": "over",
                        "bestOdds": book_price,
                        "bestOddsFormatted": format_american_odds(book_price),
                        "book": book,
                        "evPercent": round(ev, 2),
                        # Fair probability and odds
                        "fairProb": round(fair_over * 100, 1),
                        "fairOdds": fair_odds_over,
                        "fairOddsFormatted": format_american_odds(fair_odds_over),
                        # Pinnacle (sharp) odds
                        "pinnacleOver": sharp_over,
                        "pinnacleUnder": sharp_under,
                        "pinnacleOverFormatted": format_american_odds(sharp_over),
                        "pinnacleUnderFormatted": format_american_odds(sharp_under),
                        # Links - both mobile (m) and desktop (u)
                        "u": book_data.get("over_link", ""),
                        "m": book_data.get("over_mobile", ""),
                        "deepLink": book_data.get("over_mobile") or book_data.get("over_link", ""),
                        "sport": sport,
                        "startTime": event_meta.get("start_time", event_meta.get("dt", "")),
                        "isLive": event_meta.get("is_live", False),
                        "bookCount": len(books_with_line) + 1,  # +1 for Pinnacle
                    }
                    
                    ev_bets.append(bet_obj)
            
            # Check under side
            if "under" in book_data:
                book_price = book_data["under"]
                ev = calculate_ev(fair_under, book_price)
                
                if MIN_EV <= ev <= MAX_EV:
                    bet_id = f"{sport}:{event_id}:{market}:{line}:under:{book}"
                    
                    # Calculate fair odds from probability
                    fair_odds_under = prob_to_american(fair_under)
                    
                    bet_obj = {
                        "id": bet_id,
                        "player": format_player_name(player),
                        "playerRaw": player,
                        "team": player_data.get("team", ""),
                        "homeTeam": event_meta.get("home_team", event_meta.get("home", "")),
                        "awayTeam": event_meta.get("away_team", event_meta.get("away", "")),
                        "market": market,
                        "marketDisplay": get_market_display(market),
                        "line": line,
                        "side": "under",
                        "bestOdds": book_price,
                        "bestOddsFormatted": format_american_odds(book_price),
                        "book": book,
                        "evPercent": round(ev, 2),
                        # Fair probability and odds
                        "fairProb": round(fair_under * 100, 1),
                        "fairOdds": fair_odds_under,
                        "fairOddsFormatted": format_american_odds(fair_odds_under),
                        # Pinnacle (sharp) odds
                        "pinnacleOver": sharp_over,
                        "pinnacleUnder": sharp_under,
                        "pinnacleOverFormatted": format_american_odds(sharp_over),
                        "pinnacleUnderFormatted": format_american_odds(sharp_under),
                        # Links - both mobile (m) and desktop (u)
                        "u": book_data.get("under_link", ""),
                        "m": book_data.get("under_mobile", ""),
                        "deepLink": book_data.get("under_mobile") or book_data.get("under_link", ""),
                        "sport": sport,
                        "startTime": event_meta.get("start_time", event_meta.get("dt", "")),
                        "isLive": event_meta.get("is_live", False),
                        "bookCount": len(books_with_line) + 1,
                    }
                    
                    ev_bets.append(bet_obj)
    
    # Sort by EV descending
    ev_bets.sort(key=lambda x: x["evPercent"], reverse=True)
    
    return ev_bets

def store_ev_bets(r: redis.Redis, ev_bets: List[Dict], dry_run: bool = False):
    """
    Store EV bets to Redis output keys.
    
    Keys:
    - dashboard:best-bets:ev (ZSET)
    - dashboard:best-bets:data (HASH)
    - dashboard:best-bets:timestamp (STRING)
    """
    now_ms = int(time.time() * 1000)
    
    if dry_run:
        logger.info(f"[DRY-RUN] Would store {len(ev_bets)} EV bets")
        for bet in ev_bets[:10]:
            logger.info(f"  {bet['player']} {bet['marketDisplay']} {bet['side']} {bet['line']} @ {bet['book']}: {bet['evPercent']}% EV")
        return
    
    pipe = r.pipeline()
    
    # Clear existing data
    pipe.delete(OUTPUT_KEY_EV, OUTPUT_KEY_DATA)
    
    # Add new data
    for bet in ev_bets:
        bet_id = bet["id"]
        ev_percent = bet["evPercent"]
        
        # ZSET: score is EV%, member is bet ID
        pipe.zadd(OUTPUT_KEY_EV, {bet_id: ev_percent})
        
        # HASH: store full bet object as JSON
        pipe.hset(OUTPUT_KEY_DATA, bet_id, json.dumps(bet, separators=(",", ":")))
    
    # Set timestamp
    pipe.set(OUTPUT_KEY_TIMESTAMP, str(now_ms))
    
    # Set TTL on all keys
    pipe.expire(OUTPUT_KEY_EV, OUTPUT_TTL)
    pipe.expire(OUTPUT_KEY_DATA, OUTPUT_TTL)
    pipe.expire(OUTPUT_KEY_TIMESTAMP, OUTPUT_TTL)
    
    # Execute
    pipe.execute()
    
    logger.info(f"Stored {len(ev_bets)} EV bets to Redis")

# =============================================================================
# Analytics Tracking
# =============================================================================

_SB_CLIENT: Optional[Client] = None

def get_supabase_client() -> Optional[Client]:
    """Create Supabase client if credentials are available (singleton pattern)."""
    global _SB_CLIENT
    
    if _SB_CLIENT is not None:
        return _SB_CLIENT
    
    url = SUPABASE_URL
    key = SUPABASE_KEY
    
    if not url or not key:
        logger.warning("Supabase credentials not configured - analytics will not be stored to DB")
        logger.debug(f"SUPABASE_URL present: {bool(url)}, SUPABASE_KEY present: {bool(key)}")
        return None
    
    try:
        _SB_CLIENT = create_client(url, key)
        logger.info(f"Supabase client initialized: {url}")
        return _SB_CLIENT
    except Exception as e:
        logger.error(f"Failed to create Supabase client: {e}")
        return None


def calculate_analytics(ev_bets: List[Dict], execution_time_ms: int) -> Dict[str, Any]:
    """
    Calculate analytics from the list of EV bets.
    
    Returns dict with all metrics for database and Redis storage.
    """
    if not ev_bets:
        return {
            "total_bets": 0,
            "nba_count": 0,
            "nfl_count": 0,
            "nhl_count": 0,
            "by_book": {},
            "by_market": {},
            "avg_ev": 0,
            "max_ev": 0,
            "min_ev": 0,
            "ev_1_to_3": 0,
            "ev_3_to_5": 0,
            "ev_5_to_10": 0,
            "ev_10_plus": 0,
            "execution_time_ms": execution_time_ms,
        }
    
    # Count by sport
    sport_counts = defaultdict(int)
    for bet in ev_bets:
        sport_counts[bet.get("sport", "unknown")] += 1
    
    # Count by book
    book_counts = defaultdict(int)
    for bet in ev_bets:
        book_counts[bet.get("book", "unknown")] += 1
    
    # Count by market
    market_counts = defaultdict(int)
    for bet in ev_bets:
        market_counts[bet.get("market", "unknown")] += 1
    
    # EV statistics
    ev_values = [bet.get("evPercent", 0) for bet in ev_bets]
    avg_ev = sum(ev_values) / len(ev_values) if ev_values else 0
    max_ev = max(ev_values) if ev_values else 0
    min_ev = min(ev_values) if ev_values else 0
    
    # EV distribution
    ev_1_to_3 = sum(1 for ev in ev_values if 0.5 <= ev < 3)
    ev_3_to_5 = sum(1 for ev in ev_values if 3 <= ev < 5)
    ev_5_to_10 = sum(1 for ev in ev_values if 5 <= ev < 10)
    ev_10_plus = sum(1 for ev in ev_values if ev >= 10)
    
    return {
        "total_bets": len(ev_bets),
        "nba_count": sport_counts.get("nba", 0),
        "nfl_count": sport_counts.get("nfl", 0),
        "nhl_count": sport_counts.get("nhl", 0),
        "by_book": dict(book_counts),
        "by_market": dict(market_counts),
        "avg_ev": round(avg_ev, 2),
        "max_ev": round(max_ev, 2),
        "min_ev": round(min_ev, 2),
        "ev_1_to_3": ev_1_to_3,
        "ev_3_to_5": ev_3_to_5,
        "ev_5_to_10": ev_5_to_10,
        "ev_10_plus": ev_10_plus,
        "execution_time_ms": execution_time_ms,
    }


def store_analytics_to_db(sb: Client, analytics: Dict[str, Any]) -> bool:
    """
    Store analytics to Supabase ev_best_bets_analytics table.
    
    Returns True if successful.
    """
    try:
        record = {
            "total_bets": analytics["total_bets"],
            "nba_count": analytics["nba_count"],
            "nfl_count": analytics["nfl_count"],
            "nhl_count": analytics["nhl_count"],
            "by_book": analytics["by_book"],
            "by_market": analytics["by_market"],
            "avg_ev": analytics["avg_ev"],
            "max_ev": analytics["max_ev"],
            "min_ev": analytics["min_ev"],
            "ev_1_to_3": analytics["ev_1_to_3"],
            "ev_3_to_5": analytics["ev_3_to_5"],
            "ev_5_to_10": analytics["ev_5_to_10"],
            "ev_10_plus": analytics["ev_10_plus"],
            "execution_time_ms": analytics["execution_time_ms"],
        }
        
        sb.table("ev_best_bets_analytics").insert(record).execute()
        logger.info("📊 Stored analytics to database")
        return True
        
    except Exception as e:
        logger.error(f"Failed to store analytics to DB: {e}")
        return False


def get_today_total(sb: Client) -> int:
    """Get total bets surfaced today from database."""
    try:
        today = datetime.now(timezone.utc).date().isoformat()
        
        response = sb.table("ev_best_bets_analytics") \
            .select("total_bets") \
            .gte("run_at", f"{today}T00:00:00Z") \
            .execute()
        
        total = sum(row.get("total_bets", 0) for row in response.data)
        return total
        
    except Exception as e:
        logger.error(f"Failed to get today's total: {e}")
        return 0


def cache_latest_stats(r: redis.Redis, analytics: Dict[str, Any], today_total: int, dry_run: bool = False):
    """
    Cache latest stats to Redis for fast frontend access.
    
    Key: dashboard:ev-stats:latest
    """
    now = datetime.now(timezone.utc)
    
    # Sort books by count descending, take top 10
    top_books = sorted(
        [{"book": k, "count": v} for k, v in analytics["by_book"].items()],
        key=lambda x: x["count"],
        reverse=True
    )[:10]
    
    stats = {
        "runAt": now.isoformat(),
        "totalBets": analytics["total_bets"],
        "bySport": {
            "nba": analytics["nba_count"],
            "nfl": analytics["nfl_count"],
            "nhl": analytics["nhl_count"],
        },
        "topBooks": top_books,
        "avgEv": analytics["avg_ev"],
        "maxEv": analytics["max_ev"],
        "minEv": analytics["min_ev"],
        "evDistribution": {
            "1-3%": analytics["ev_1_to_3"],
            "3-5%": analytics["ev_3_to_5"],
            "5-10%": analytics["ev_5_to_10"],
            "10%+": analytics["ev_10_plus"],
        },
        "todayTotal": today_total,
        "executionTimeMs": analytics["execution_time_ms"],
    }
    
    if dry_run:
        logger.info(f"[DRY-RUN] Would cache stats: {json.dumps(stats, indent=2)}")
        return
    
    r.setex(OUTPUT_KEY_STATS, OUTPUT_TTL, json.dumps(stats, separators=(",", ":")))
    logger.info(f"📊 Cached stats to Redis (today total: {today_total})")


def track_analytics(r: redis.Redis, ev_bets: List[Dict], execution_time_ms: int, dry_run: bool = False):
    """
    Main analytics tracking function - calculates, stores to DB, and caches to Redis.
    """
    # Calculate analytics
    analytics = calculate_analytics(ev_bets, execution_time_ms)
    
    # Store to database
    today_total = analytics["total_bets"]  # Default if DB fails
    
    sb = get_supabase_client()
    if sb and not dry_run:
        store_analytics_to_db(sb, analytics)
        today_total = get_today_total(sb)
    
    # Cache to Redis
    cache_latest_stats(r, analytics, today_total, dry_run)
    
    return analytics


# =============================================================================
# Main Entry Point
# =============================================================================

def main():
    parser = argparse.ArgumentParser(description="EV Best Bets Worker")
    parser.add_argument("--sports", default=",".join(DEFAULT_SPORTS), help="Comma-separated sports to scan")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    parser.add_argument("--dry-run", action="store_true", help="Don't write to Redis")
    args = parser.parse_args()
    
    if args.debug:
        logger.level("DEBUG")
    
    sports = [s.strip().lower() for s in args.sports.split(",")]
    
    logger.info(f"Starting EV Best Bets Worker for sports: {sports}")
    start_time = time.time()
    
    try:
        r = get_redis_client()
        r.ping()
        logger.info("Connected to Redis")
    except Exception as e:
        logger.error(f"Failed to connect to Redis: {e}")
        sys.exit(1)
    
    all_ev_bets = []
    
    for sport in sports:
        logger.info(f"Fetching odds for {sport}...")
        
        # Step 1: Get all odds using MGET batching (efficient!)
        odds_data, events = get_all_odds_for_sport(r, sport)
        
        if not odds_data:
            logger.info(f"No odds data found for {sport}")
            continue
        
        # Step 2: Aggregate by player/market/line
        aggregated = aggregate_odds_data(odds_data, events)
        logger.info(f"Found {len(aggregated)} player/market/line combinations for {sport}")
        
        # Calculate EV
        ev_bets = calculate_ev_bets(aggregated, sport)
        logger.info(f"Found {len(ev_bets)} +EV bets for {sport}")
        
        all_ev_bets.extend(ev_bets)
    
    # Sort all bets by EV
    all_ev_bets.sort(key=lambda x: x["evPercent"], reverse=True)
    
    # Store to Redis
    store_ev_bets(r, all_ev_bets, dry_run=args.dry_run)
    
    elapsed = time.time() - start_time
    execution_time_ms = int(elapsed * 1000)
    logger.info(f"Completed in {elapsed:.2f}s. Total EV bets: {len(all_ev_bets)}")
    
    # Track analytics (store to DB and cache to Redis)
    analytics = track_analytics(r, all_ev_bets, execution_time_ms, dry_run=args.dry_run)
    
    # Log summary
    logger.info(f"📊 Analytics: {analytics['total_bets']} bets | "
                f"NBA: {analytics['nba_count']} | NFL: {analytics['nfl_count']} | NHL: {analytics['nhl_count']} | "
                f"Avg EV: {analytics['avg_ev']}%")
    
    # Print top 5 for quick verification
    if all_ev_bets:
        logger.info("Top 5 EV bets:")
        for bet in all_ev_bets[:5]:
            logger.info(f"  {bet['evPercent']:.1f}% EV: {bet['player']} {bet['marketDisplay']} {bet['side']} {bet['line']} @ {bet['book']} ({bet['bestOddsFormatted']})")

if __name__ == "__main__":
    main()
