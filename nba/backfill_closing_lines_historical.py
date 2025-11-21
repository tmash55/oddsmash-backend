#!/usr/bin/env python3
"""
Backfill NBA Closing Lines from OddsBlaze Historical API

Uses the historical endpoint to fetch closing line values (CLV) for player props.
Efficiently finds the main line by probing around player averages.

Endpoint: https://historical.oddsblaze.com/?key={key}&id={selection_id}
Selection ID format: {sportsbook}#{event_id}#{market}#{player_name} Over {line}#{odds_player_id}

Usage:
    python backfill_closing_lines_historical.py --start-date 2025-11-24 --end-date 2025-12-04 --dry-run
    python backfill_closing_lines_historical.py --start-date 2025-11-24 --end-date 2025-12-04
    python backfill_closing_lines_historical.py --game-id 22500338 --dry-run
"""

import argparse
import os
import sys
import time
import urllib.parse
from datetime import datetime, date, timedelta
from typing import Dict, List, Optional, Tuple, Any
from collections import defaultdict

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from dotenv import load_dotenv
from loguru import logger
from supabase import Client, create_client

# ============================================================================
# Configuration
# ============================================================================

load_dotenv("/opt/oddsmash/.env", override=False)

logger.add(
    "/opt/oddsmash/logs/backfill_closing_lines_historical.log",
    rotation="10 MB",
    retention="30 days",
    level="INFO",
)

# OddsBlaze API
HISTORICAL_API_URL = "https://historical.oddsblaze.com/"
ODDSBLAZE_API_KEY = os.environ.get("ODDSBLAZE_API_KEY")
if not ODDSBLAZE_API_KEY:
    raise RuntimeError("ODDSBLAZE_API_KEY not set in environment")

# Default sportsbook for historical lookups
DEFAULT_SPORTSBOOK = "draftkings"

# Rate limiting
API_DELAY_SECONDS = 0.1  # 100ms between requests

# Market configurations
MARKET_CONFIG = {
    "player_points": {
        "api_name": "Player Points",
        "start_line": 10.5,
        "max_line": 50.5,
        "increment": 0.5,
        "common_lines": [19.5, 22.5, 25.5, 18.5, 20.5, 24.5, 28.5, 15.5, 30.5],
        "box_score_column": "pts",
    },
    "player_rebounds": {
        "api_name": "Player Rebounds",
        "start_line": 2.5,
        "max_line": 18.5,
        "increment": 0.5,
        "common_lines": [5.5, 6.5, 7.5, 8.5, 4.5, 9.5, 10.5, 11.5],
        "box_score_column": "reb",
    },
    "player_assists": {
        "api_name": "Player Assists",
        "start_line": 1.5,
        "max_line": 15.5,
        "increment": 0.5,
        "common_lines": [4.5, 5.5, 6.5, 3.5, 7.5, 8.5, 9.5, 2.5],
        "box_score_column": "ast",
    },
    "player_threes_made": {
        "api_name": "Player Threes",
        "start_line": 0.5,
        "max_line": 8.5,
        "increment": 0.5,
        "common_lines": [2.5, 3.5, 1.5, 4.5, 2.5, 0.5],
        "box_score_column": "fg3m",
    },
    "player_blocks": {
        "api_name": "Player Blocks",
        "start_line": 0.5,
        "max_line": 5.5,
        "increment": 0.5,
        "common_lines": [0.5, 1.5, 2.5, 3.5],
        "box_score_column": "blk",
    },
    "player_steals": {
        "api_name": "Player Steals",
        "start_line": 0.5,
        "max_line": 4.5,
        "increment": 0.5,
        "common_lines": [0.5, 1.5, 2.5],
        "box_score_column": "stl",
    },
    "player_turnovers": {
        "api_name": "Player Turnovers",
        "start_line": 0.5,
        "max_line": 6.5,
        "increment": 0.5,
        "common_lines": [2.5, 3.5, 1.5, 4.5],
        "box_score_column": "tov",
    },
    "player_points_rebounds_assists": {
        "api_name": "Player Points + Rebounds + Assists",
        "start_line": 15.5,
        "max_line": 70.5,
        "increment": 0.5,
        "common_lines": [29.5, 34.5, 39.5, 24.5, 44.5, 49.5, 19.5],
        "box_score_column": None,  # Calculated from pts + reb + ast
    },
    "player_points_rebounds": {
        "api_name": "Player Points + Rebounds",
        "start_line": 10.5,
        "max_line": 50.5,
        "increment": 0.5,
        "common_lines": [24.5, 29.5, 19.5, 34.5, 39.5],
        "box_score_column": None,
    },
    "player_points_assists": {
        "api_name": "Player Points + Assists",
        "start_line": 10.5,
        "max_line": 50.5,
        "increment": 0.5,
        "common_lines": [24.5, 29.5, 19.5, 34.5, 39.5],
        "box_score_column": None,
    },
    "player_rebounds_assists": {
        "api_name": "Player Rebounds + Assists",
        "start_line": 5.5,
        "max_line": 25.5,
        "increment": 0.5,
        "common_lines": [9.5, 11.5, 13.5, 7.5, 15.5],
        "box_score_column": None,
    },
    "player_blocks_steals": {
        "api_name": "Player Blocks + Steals",
        "start_line": 0.5,
        "max_line": 8.5,
        "increment": 0.5,
        "common_lines": [1.5, 2.5, 3.5, 0.5, 4.5],
        "box_score_column": None,
    },
}

# ============================================================================
# HTTP Session with Retry
# ============================================================================

def build_session() -> requests.Session:
    s = requests.Session()
    retry_strategy = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504]
    )
    adapter = HTTPAdapter(max_retries=retry_strategy)
    s.mount("http://", adapter)
    s.mount("https://", adapter)
    return s

SESSION = build_session()

# ============================================================================
# Supabase Client
# ============================================================================

_SB_CLIENT: Optional[Client] = None


def supabase_client() -> Client:
    global _SB_CLIENT
    if _SB_CLIENT is None:
        url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
        key = (
            os.getenv("SUPABASE_SERVICE_ROLE_KEY")
            or os.getenv("SUPABASE_KEY")
            or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
        )
        if not url or not key:
            raise RuntimeError("Supabase credentials missing")
        _SB_CLIENT = create_client(url, key)
        logger.info(f"Supabase client initialized: {url}")
    return _SB_CLIENT


# ============================================================================
# OddsBlaze Historical API
# ============================================================================

def build_selection_id(
    sportsbook: str,
    event_id: str,
    market_name: str,
    player_name: str,
    side: str,  # "Over" or "Under"
    line: float,
    odds_player_id: str,
) -> str:
    """
    Build the selection ID for the historical API.
    
    Format: {sportsbook}#{event_id}#{market}#{player_name} {side} {line}#{odds_player_id}
    """
    # Format line (remove trailing .0 if whole number)
    line_str = f"{line:.1f}" if line % 1 != 0 else f"{int(line)}.5"
    if line % 1 == 0:
        line_str = f"{line:.1f}"
    
    return f"{sportsbook}#{event_id}#{market_name}#{player_name} {side} {line}#{odds_player_id}"


def fetch_historical_price(
    sportsbook: str,
    event_id: str,
    market_name: str,
    player_name: str,
    side: str,
    line: float,
    odds_player_id: str,
) -> Optional[Dict[str, Any]]:
    """
    Fetch historical CLV for a specific selection.
    
    Returns dict with 'price' (int) and 'timestamp' or None if not found.
    """
    selection_id = build_selection_id(
        sportsbook, event_id, market_name, player_name, side, line, odds_player_id
    )
    
    # URL encode the selection ID
    encoded_id = urllib.parse.quote(selection_id, safe='')
    url = f"{HISTORICAL_API_URL}?key={ODDSBLAZE_API_KEY}&id={encoded_id}"
    
    try:
        resp = SESSION.get(url, timeout=10)
        
        if resp.status_code == 404:
            return None
        
        resp.raise_for_status()
        data = resp.json()
        
        clv = data.get("clv")
        if clv and clv.get("price"):
            price_str = clv["price"]
            try:
                price = int(price_str.replace("+", ""))
            except ValueError:
                return None
            
            return {
                "price": price,
                "timestamp": clv.get("timestamp"),
                "line": line,
            }
        
        return None
        
    except requests.exceptions.RequestException as exc:
        logger.debug(f"Historical API error for {selection_id}: {exc}")
        return None


def find_main_line(
    sportsbook: str,
    event_id: str,
    market_key: str,
    player_name: str,
    odds_player_id: str,
    player_average: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """
    Find the main line for a player/market by probing the historical API.
    
    Strategy:
    1. If we have player average, probe ±3 lines around it
    2. Otherwise, use common lines for the market
    3. Find the line where both Over and Under are closest to -110
    
    Returns dict with line, over_price, under_price or None if not found.
    """
    config = MARKET_CONFIG.get(market_key)
    if not config:
        return None
    
    api_market_name = config["api_name"]
    increment = config["increment"]
    
    # Determine lines to probe
    if player_average is not None:
        # Round average to nearest 0.5
        base_line = round(player_average * 2) / 2
        if base_line % 1 == 0:
            base_line += 0.5  # Lines are typically X.5
        
        # Probe ±3 lines around average (7 total)
        probe_lines = [
            base_line + (i * increment)
            for i in range(-3, 4)
        ]
        # Ensure within valid range
        probe_lines = [
            ln for ln in probe_lines
            if config["start_line"] <= ln <= config["max_line"]
        ]
    else:
        # Use common lines for this market
        probe_lines = config["common_lines"]
    
    best_result = None
    best_distance = float('inf')
    
    for line in probe_lines:
        # Fetch Over price
        over_result = fetch_historical_price(
            sportsbook, event_id, api_market_name, player_name, "Over", line, odds_player_id
        )
        time.sleep(API_DELAY_SECONDS)
        
        if not over_result:
            continue
        
        # Fetch Under price
        under_result = fetch_historical_price(
            sportsbook, event_id, api_market_name, player_name, "Under", line, odds_player_id
        )
        time.sleep(API_DELAY_SECONDS)
        
        if not under_result:
            continue
        
        over_price = over_result["price"]
        under_price = under_result["price"]
        
        # Calculate distance from -110 (want both sides close to -110)
        over_distance = abs(over_price - (-110))
        under_distance = abs(under_price - (-110))
        total_distance = max(over_distance, under_distance)
        
        logger.debug(
            f"  Line {line}: Over={over_price}, Under={under_price}, distance={total_distance}"
        )
        
        if total_distance < best_distance:
            best_distance = total_distance
            best_result = {
                "line": line,
                "over_price": over_price,
                "under_price": under_price,
            }
        
        # If we found a very good line (within 30 of -110), stop early
        if total_distance <= 30:
            break
    
    return best_result


# ============================================================================
# Database Operations
# ============================================================================

def fetch_games_for_date_range(
    client: Client,
    start_date: str,
    end_date: str,
) -> List[Dict[str, Any]]:
    """Fetch completed games with odds_event_id for the date range."""
    logger.info(f"Fetching games from {start_date} to {end_date}...")
    
    response = client.table("nba_games_hr") \
        .select("game_id, game_date, odds_event_id, home_team_tricode, away_team_tricode") \
        .gte("game_date", start_date) \
        .lte("game_date", end_date) \
        .not_.is_("odds_event_id", "null") \
        .order("game_date") \
        .execute()
    
    games = response.data or []
    logger.info(f"Found {len(games)} games with odds_event_id")
    return games


def fetch_box_scores_for_game(
    client: Client,
    game_id: int,
) -> List[Dict[str, Any]]:
    """Fetch all player box scores for a game."""
    response = client.table("nba_player_box_scores") \
        .select("id, game_id, player_id, pts, reb, ast, fg3m, blk, stl, tov") \
        .eq("game_id", game_id) \
        .execute()
    
    return response.data or []


def fetch_player_info(
    client: Client,
    player_ids: List[int],
) -> Dict[int, Dict[str, Any]]:
    """Fetch player info including odds_player_id and name."""
    if not player_ids:
        return {}
    
    response = client.table("nba_players_hr") \
        .select("nba_player_id, name, odds_player_id") \
        .in_("nba_player_id", player_ids) \
        .execute()
    
    return {p["nba_player_id"]: p for p in (response.data or [])}


def update_box_score_closing_lines(
    client: Client,
    box_score_id: str,
    updates: Dict[str, Any],
    dry_run: bool = False,
) -> bool:
    """Update a box score record with closing line data."""
    if dry_run:
        logger.info(f"[DRY RUN] Would update box score {box_score_id} with {len(updates)} fields")
        return True
    
    try:
        client.table("nba_player_box_scores") \
            .update(updates) \
            .eq("id", box_score_id) \
            .execute()
        return True
    except Exception as exc:
        logger.error(f"Failed to update box score {box_score_id}: {exc}")
        return False


# ============================================================================
# Main Processing
# ============================================================================

def process_game(
    client: Client,
    game: Dict[str, Any],
    markets: List[str],
    sportsbook: str,
    dry_run: bool = False,
) -> Dict[str, int]:
    """
    Process a single game: fetch closing lines for all players/markets.
    
    Returns stats dict with counts.
    """
    game_id = game["game_id"]
    event_id = game["odds_event_id"]
    game_date = game["game_date"]
    
    logger.info(f"Processing game {game_id} ({game_date}): {game.get('away_team_tricode')} @ {game.get('home_team_tricode')}")
    
    stats = {"players": 0, "markets_found": 0, "markets_missing": 0, "updated": 0}
    
    # Fetch box scores for this game
    box_scores = fetch_box_scores_for_game(client, game_id)
    if not box_scores:
        logger.warning(f"No box scores found for game {game_id}")
        return stats
    
    # Get player info for all players in box scores
    player_ids = [bs["player_id"] for bs in box_scores]
    player_info = fetch_player_info(client, player_ids)
    
    for box_score in box_scores:
        player_id = box_score["player_id"]
        player = player_info.get(player_id)
        
        if not player:
            logger.debug(f"No player info for player_id {player_id}")
            continue
        
        player_name = player.get("name")
        odds_player_id = player.get("odds_player_id")
        
        if not player_name or not odds_player_id:
            logger.debug(f"Missing name or odds_player_id for player {player_id}")
            continue
        
        stats["players"] += 1
        updates = {}
        
        for market_key in markets:
            config = MARKET_CONFIG.get(market_key)
            if not config:
                continue
            
            # Get player's actual stat for this game to use as hint
            stat_column = config.get("box_score_column")
            player_stat = None
            if stat_column and stat_column in box_score:
                player_stat = box_score[stat_column]
            
            # Find main line using historical API
            result = find_main_line(
                sportsbook=sportsbook,
                event_id=event_id,
                market_key=market_key,
                player_name=player_name,
                odds_player_id=odds_player_id,
                player_average=player_stat,  # Use actual stat as hint
            )
            
            if result:
                stats["markets_found"] += 1
                updates[f"closing_ln_{market_key}"] = result["line"]
                updates[f"closing_price_over_{market_key}"] = result["over_price"]
                updates[f"closing_price_under_{market_key}"] = result["under_price"]
                
                logger.debug(
                    f"  {player_name} {market_key}: {result['line']} "
                    f"(O:{result['over_price']}/U:{result['under_price']})"
                )
            else:
                stats["markets_missing"] += 1
        
        # Update box score if we found any closing lines
        if updates:
            success = update_box_score_closing_lines(
                client, box_score["id"], updates, dry_run
            )
            if success:
                stats["updated"] += 1
    
    return stats


def main():
    parser = argparse.ArgumentParser(
        description="Backfill closing lines from OddsBlaze Historical API",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--start-date",
        type=str,
        help="Start date (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        help="End date (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--game-id",
        type=int,
        help="Process a single game by ID",
    )
    parser.add_argument(
        "--markets",
        type=str,
        default="player_points,player_rebounds,player_assists",
        help="Comma-separated list of markets to backfill",
    )
    parser.add_argument(
        "--sportsbook",
        type=str,
        default=DEFAULT_SPORTSBOOK,
        help=f"Sportsbook to use (default: {DEFAULT_SPORTSBOOK})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview changes without updating database",
    )
    
    args = parser.parse_args()
    
    # Validate args
    if not args.game_id and not (args.start_date and args.end_date):
        parser.error("Either --game-id or both --start-date and --end-date required")
    
    markets = [m.strip() for m in args.markets.split(",")]
    
    # Validate markets
    for m in markets:
        if m not in MARKET_CONFIG:
            parser.error(f"Unknown market: {m}. Valid: {list(MARKET_CONFIG.keys())}")
    
    logger.info("=" * 70)
    logger.info("Backfill Closing Lines (Historical API)")
    logger.info("=" * 70)
    logger.info(f"Markets: {markets}")
    logger.info(f"Sportsbook: {args.sportsbook}")
    logger.info(f"Dry Run: {args.dry_run}")
    logger.info("=" * 70)
    
    client = supabase_client()
    
    # Get games to process
    if args.game_id:
        # Single game mode
        response = client.table("nba_games_hr") \
            .select("game_id, game_date, odds_event_id, home_team_tricode, away_team_tricode") \
            .eq("game_id", args.game_id) \
            .execute()
        games = response.data or []
        if not games:
            logger.error(f"Game {args.game_id} not found")
            sys.exit(1)
        if not games[0].get("odds_event_id"):
            logger.error(f"Game {args.game_id} has no odds_event_id")
            sys.exit(1)
    else:
        # Date range mode
        games = fetch_games_for_date_range(client, args.start_date, args.end_date)
    
    if not games:
        logger.warning("No games found to process")
        sys.exit(0)
    
    # Process each game
    total_stats = {"players": 0, "markets_found": 0, "markets_missing": 0, "updated": 0}
    
    for game in games:
        game_stats = process_game(
            client=client,
            game=game,
            markets=markets,
            sportsbook=args.sportsbook,
            dry_run=args.dry_run,
        )
        
        for key in total_stats:
            total_stats[key] += game_stats[key]
    
    # Summary
    logger.info("=" * 70)
    logger.info("BACKFILL SUMMARY")
    logger.info("=" * 70)
    logger.info(f"Games processed: {len(games)}")
    logger.info(f"Players processed: {total_stats['players']}")
    logger.info(f"Markets found: {total_stats['markets_found']}")
    logger.info(f"Markets missing: {total_stats['markets_missing']}")
    logger.info(f"Box scores updated: {total_stats['updated']}")
    logger.info("=" * 70)
    
    if args.dry_run:
        logger.info("✅ DRY RUN COMPLETE - No changes made")
    else:
        logger.info("✅ BACKFILL COMPLETE")


if __name__ == "__main__":
    main()

