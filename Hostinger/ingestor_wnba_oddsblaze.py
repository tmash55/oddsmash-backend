from __future__ import annotations

import os
import time
import json
import argparse
import hashlib
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Tuple, Optional, Set
from dataclasses import dataclass
from collections import defaultdict

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from loguru import logger
from dotenv import load_dotenv

from common.base_ingestor import BaseIngestor, now_iso
from common.player_resolver import resolve_player, _load_cache_or_warm, normalize_name

# --------------- Config ---------------
logger.add("/opt/oddsmash/logs/wnba_oddsblaze.log", rotation="10 MB", retention="14 days")
load_dotenv("/opt/oddsmash/.env", override=False)

SPORT_CODE = "wnba"
VENDOR_SPORT_KEY = "wnba"

# OddsBlaze API Configuration
ODDSBLAZE_API_BASE = os.getenv("ODDSBLAZE_API_BASE", "https://api.oddsblaze.com/v2")
ODDSBLAZE_API_KEY = os.environ["ODDSBLAZE_API_KEY"]
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "15"))

# Sportsbooks to fetch (OddsBlaze format)
SPORTSBOOKS = [
    "draftkings", "fanduel", "betmgm", "caesars", "betrivers", "bally-bet", "espn", "hard-rock", "fanatics", "circa"
]

# Market classification and normalization for WNBA (based on actual OddsBlaze market IDs)
GAME_MARKETS = {
    "moneyline", "point-spread", "total-points", "total-points-odd-even",
    "team-total-home-team", "team-total-away-team",
    "1st-half-moneyline", "1st-half-point-spread", "1st-half-total-points",
    "1st-quarter-moneyline", "1st-quarter-point-spread", "1st-quarter-total-points",
    "1st-quarter-last-team-to-score", "2nd-quarter-point-spread", 
    "2nd-half-point-spread", "2nd-half-total-points",
    "first-basket", "top-points-scorer", "overtime"
}

PLAYER_MARKET_KEYWORDS = {
    "player-points", "player-rebounds", "player-assists", "player-threes-made",
    "player-double-double", "player-points-rebounds", "player-points-assists",
    "player-rebounds-assists", "player-points-rebounds-assists", 
    "1st-3-minutes-player-points"
}

# Market name normalization (OddsBlaze market IDs -> internal) for WNBA
MARKET_NAME_MAP = {
    # Game-level markets
    "moneyline": "moneyline",
    "point-spread": "point_spread",
    "total-points": "total_points",
    "total-points-odd-even": "total_points_odd_even",
    "team-total-home-team": "team_total_home",
    "team-total-away-team": "team_total_away",
    "1st-half-moneyline": "1h_moneyline",
    "1st-half-point-spread": "1h_point_spread",
    "1st-half-total-points": "1h_total_points",
    "1st-quarter-moneyline": "1q_moneyline",
    "1st-quarter-point-spread": "1q_point_spread", 
    "1st-quarter-total-points": "1q_total_points",
    "1st-quarter-last-team-to-score": "1q_last_team_score",
    "2nd-quarter-point-spread": "2q_point_spread",
    "2nd-half-point-spread": "2h_point_spread",
    "2nd-half-total-points": "2h_total_points",
    "first-basket": "first_basket",
    "top-points-scorer": "top_points_scorer",
    "overtime": "overtime",
    
    # Player markets
    "player-points": "points",
    "player-rebounds": "rebounds",
    "player-assists": "assists",
    "player-threes-made": "threes_made",
    "player-double-double": "double_double",
    "player-points-rebounds": "points_rebounds",
    "player-points-assists": "points_assists",
    "player-rebounds-assists": "rebounds_assists",
    "player-points-rebounds-assists": "points_rebounds_assists",
    "1st-3-minutes-player-points": "1st_3min_points",
}

@dataclass
class NormalizedOdds:
    """Standardized odds data structure for WNBA."""
    event_id: str
    market: str
    book: str
    price: int
    side: str
    line: Optional[float]
    player_id: Optional[str]
    player_name: Optional[str]
    position: Optional[str]
    team_abbr: Optional[str]
    links: Dict[str, str]
    sgp_id: Optional[str]
    selection_name: str
    is_main: bool

# --------------- Helper Functions ---------------

def american_to_prob(odds: int) -> float:
    """Convert American odds to implied probability."""
    if odds > 0:
        return 100 / (odds + 100)
    else:
        return abs(odds) / (abs(odds) + 100)

def am_to_dec(odds: int) -> float:
    """Convert American odds to decimal odds."""
    if odds > 0:
        return (odds / 100) + 1
    else:
        return (100 / abs(odds)) + 1

def dec_to_am(decimal: float) -> int:
    """Convert decimal odds to American odds."""
    if decimal >= 2.0:
        return int((decimal - 1) * 100)
    else:
        return int(-100 / (decimal - 1))

def prob_to_am(prob: float) -> int:
    """Convert probability to American odds."""
    if prob >= 0.5:
        return int(-prob / (1 - prob) * 100)
    else:
        return int((1 - prob) / prob * 100)

def compute_side_metrics(books: Dict[str, Dict[str, Any]], side_a: str, side_b: str) -> Dict[str, Any]:
    """
    Compute average price, best price, fair odds, EV%, and value% for two-sided markets.
    
    Args:
        books: Dictionary of sportsbooks with their odds
        side_a: First side (e.g., "over", "yes")
        side_b: Second side (e.g., "under", "no")
    
    Returns:
        Dictionary with metrics for both sides
    """
    metrics = {
        side_a: {"avg_price": None, "best_price": None, "fair_odds": None, "ev_pct": None, "value_pct": None},
        side_b: {"avg_price": None, "best_price": None, "fair_odds": None, "ev_pct": None, "value_pct": None}
    }
    
    # Collect prices for each side
    side_a_prices = []
    side_b_prices = []
    
    for book_data in books.values():
        if side_a in book_data:
            side_a_prices.append(book_data[side_a]["price"])
        if side_b in book_data:
            side_b_prices.append(book_data[side_b]["price"])
    
    # Calculate metrics for side A
    if side_a_prices:
        metrics[side_a]["avg_price"] = int(sum(side_a_prices) / len(side_a_prices))
        metrics[side_a]["best_price"] = max(side_a_prices)  # Highest American odds = best for bettor
        
        # Calculate fair odds and EV if we have both sides
        if side_b_prices:
            # Convert to probabilities
            side_a_probs = [american_to_prob(price) for price in side_a_prices]
            side_b_probs = [american_to_prob(price) for price in side_b_prices]
            
            # Average probabilities
            avg_prob_a = sum(side_a_probs) / len(side_a_probs)
            avg_prob_b = sum(side_b_probs) / len(side_b_probs)
            
            # Remove vig (normalize probabilities to sum to 1)
            total_prob = avg_prob_a + avg_prob_b
            if total_prob > 0:
                fair_prob_a = avg_prob_a / total_prob
                fair_prob_b = avg_prob_b / total_prob
                
                # Convert back to American odds
                metrics[side_a]["fair_odds"] = prob_to_am(fair_prob_a)
                metrics[side_b]["fair_odds"] = prob_to_am(fair_prob_b)
                
                # Calculate EV% and value% for best price
                best_decimal_a = am_to_dec(metrics[side_a]["best_price"])
                fair_decimal_a = am_to_dec(metrics[side_a]["fair_odds"])
                
                metrics[side_a]["ev_pct"] = round((best_decimal_a * fair_prob_a - 1) * 100, 2)
                metrics[side_a]["value_pct"] = round(((best_decimal_a / fair_decimal_a) - 1) * 100, 2)
                
                best_decimal_b = am_to_dec(metrics[side_b]["best_price"])
                fair_decimal_b = am_to_dec(metrics[side_b]["fair_odds"])
                
                metrics[side_b]["ev_pct"] = round((best_decimal_b * fair_prob_b - 1) * 100, 2)
                metrics[side_b]["value_pct"] = round(((best_decimal_b / fair_decimal_b) - 1) * 100, 2)
    
    # Calculate metrics for side B
    if side_b_prices:
        metrics[side_b]["avg_price"] = int(sum(side_b_prices) / len(side_b_prices))
        metrics[side_b]["best_price"] = max(side_b_prices)  # Highest American odds = best for bettor
    
    return metrics

def setup_http_session() -> requests.Session:
    """Create HTTP session with retry logic."""
    session = requests.Session()
    retry_strategy = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
    )
    adapter = HTTPAdapter(max_retries=retry_strategy)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session

def fetch_sportsbook_odds(sportsbook: str) -> Optional[Dict[str, Any]]:
    """Fetch odds for a specific sportsbook from OddsBlaze."""
    url = f"{ODDSBLAZE_API_BASE}/odds/{sportsbook}/{VENDOR_SPORT_KEY}.json"
    params = {"key": ODDSBLAZE_API_KEY}
    
    session = setup_http_session()
    
    try:
        logger.debug(f"Fetching WNBA odds from {sportsbook}")
        response = session.get(url, params=params, timeout=HTTP_TIMEOUT)
        response.raise_for_status()
        
        data = response.json()
        logger.info(f"✅ Fetched WNBA data from {sportsbook}: {len(data.get('events', []))} events")
        return data
        
    except requests.exceptions.RequestException as e:
        logger.error(f"❌ HTTP error fetching {sportsbook}: {e}")
        return None
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JSON from {sportsbook}: {e}")
        return None

def normalize_sportsbook_data(data: Dict[str, Any], player_cache: Dict[str, Dict]) -> Tuple[List[NormalizedOdds], Dict[str, Dict]]:
    """Normalize OddsBlaze sportsbook data into our standard format."""
    if not data or "events" not in data:
        return [], {}
        
    sportsbook = data.get("sportsbook", {})
    book_name = sportsbook.get("id", "unknown")
    
    normalized_odds = []
    events_info = {}
    
    for event in data["events"]:
        event_id = event["id"]
        teams = event.get("teams", {})
        home_team = teams.get("home", {}).get("abbreviation", "")
        away_team = teams.get("away", {}).get("abbreviation", "")
        event_date = event.get("date", "")
        is_live = event.get("live", False)
        
        # Store event info
        events_info[event_id] = {
            "home_team": home_team,
            "away_team": away_team,
            "date": event_date,
            "live": is_live
        }
        
        for odds_item in event.get("odds", []):
            market_name = odds_item.get("market", "")
            selection_name = odds_item.get("name", "")
            is_main = odds_item.get("main", False)
            
            # Skip if no market name
            if not market_name:
                continue
            
            # Normalize market name
            internal_market = MARKET_NAME_MAP.get(market_name, market_name.lower().replace(" ", "_"))
            
            # Determine if this is a player prop (based on exact market ID)
            is_player = market_name in PLAYER_MARKET_KEYWORDS
            
            # Parse price
            price_str = odds_item.get("price", "")
            if not price_str:
                continue
            try:
                clean_price = price_str.strip()
                if clean_price.startswith(('+', '-')) or clean_price.isdigit():
                    price = int(clean_price)
                else:
                    logger.debug(f"Invalid price format: {price_str}")
                    continue
            except (ValueError, TypeError):
                logger.debug(f"Failed to parse price: {price_str}")
                continue
            if price == 0:
                logger.debug(f"Skipping zero price for {market_name}")
                continue
            
            # Extract selection details
            selection = odds_item.get("selection", {})
            side = selection.get("side", "")
            line = selection.get("line")
            
            # Initialize player data
            player_id = None
            player_name = None
            position = None
            team_abbr = None
            
            if is_player:
                player_data = odds_item.get("player", {})
                player_name = player_data.get("name", "")
                position = player_data.get("position", "")
                
                team_data = player_data.get("team", {})
                team_abbr = team_data.get("abbreviation", "")
                
                # Match to our player cache
                if player_name:
                    normalized_name = normalize_name(player_name)
                    cache_entry = player_cache.get(normalized_name)
                    if cache_entry:
                        player_id = cache_entry["player_id"]
                        if not team_abbr:
                            team_abbr = cache_entry.get("team_abbr", "")
                        if not position:
                            position = cache_entry.get("position", "")
                    else:
                        logger.debug(f"Player not found in cache: {player_name} ({normalized_name})")
                        continue  # Skip unknown players
                        
            # Extract links (both desktop and mobile)
            links = odds_item.get("links", {})
            desktop_link = links.get("desktop")
            mobile_link = links.get("mobile")
            sgp_id = odds_item.get("sgp")
            
            # Create normalized odds entry
            normalized_odds.append(NormalizedOdds(
                event_id=event_id,
                market=internal_market,
                book=book_name,
                price=price,
                side=side,
                line=line,
                player_id=player_id,
                player_name=player_name,
                position=position,
                team_abbr=team_abbr,
                links={
                    "desktop": desktop_link,
                    "mobile": mobile_link
                },
                sgp_id=sgp_id,
                selection_name=selection_name,
                is_main=is_main
            ))
    
    return normalized_odds, events_info

def build_market_primary_key(market_odds: List[NormalizedOdds], events_info: Dict[str, Dict], scope: str = "pregame") -> Dict[str, Any]:
    """
    Build market-level primary keys for props table rendering.
    Groups all sportsbooks for a specific market + line combination.
    """
    if not market_odds:
        return {}
    
    # Group by market + line + event
    market_groups = defaultdict(lambda: defaultdict(list))
    
    for odds in market_odds:
        key = (odds.market, odds.line, odds.event_id)
        market_groups[key]["odds"].append(odds)
    
    market_data = {}
    
    for (market, line, event_id), group in market_groups.items():
        odds_list = group["odds"]
        if not odds_list:
            continue
            
        sample_odds = odds_list[0]
        event_info = events_info.get(event_id, {})
        
        # Build Redis key
        line_str = f"{line:.1f}" if line is not None else "pk"
        
        if sample_odds.player_id:
            # Player prop key
            key = f"odds:{SPORT_CODE}:props:{market}:primary:{scope}"
        else:
            # Game prop key  
            key = f"odds:{SPORT_CODE}:event:{event_id}:{scope}"
        
        # Group odds by sportsbook and side
        books_data = defaultdict(lambda: defaultdict(dict))
        
        for odds in odds_list:
            if not odds.side:
                # For markets without sides (like player totals), use a default
                side_key = "yes" if "double" in market or "triple" in market else "total"
            else:
                side_key = odds.side.lower()
            
            books_data[odds.book][side_key] = {
                "price": odds.price,
                "desktop_link": odds.links.get("desktop"),
                "mobile_link": odds.links.get("mobile"),
                "sgp_id": odds.sgp_id,
                "last_update": now_iso()
            }
        
        # Calculate metrics for two-sided markets
        metrics = {}
        sides = set()
        for book_odds in books_data.values():
            sides.update(book_odds.keys())
        
        sides_list = list(sides)
        if len(sides_list) == 2:
            metrics = compute_side_metrics(books_data, sides_list[0], sides_list[1])
        
        # Determine best odds with line-aware logic
        best_data = {}
        
        for side in sides:
            side_books = []
            for book, book_data in books_data.items():
                if side in book_data:
                    side_books.append({
                        "book": book,
                        "price": book_data[side]["price"],
                        "line": line,
                        "desktop_link": book_data[side]["desktop_link"],
                        "mobile_link": book_data[side]["mobile_link"]
                    })
            
            if side_books:
                if side.lower() == "over":
                    # For OVER: prioritize lowest line, then best price
                    best_books = sorted(side_books, key=lambda x: (x["line"] if x["line"] is not None else float('inf'), -x["price"]))
                elif side.lower() == "under":
                    # For UNDER: prioritize highest line, then best price
                    best_books = sorted(side_books, key=lambda x: (-(x["line"] if x["line"] is not None else 0), -x["price"]))
                else:
                    # For YES/NO: prioritize best price only
                    best_books = sorted(side_books, key=lambda x: -x["price"])
                
                # Handle ties - if multiple books have same best line+price, list them all
                best_book = best_books[0]
                
                def lines_equal(line1, line2):
                    """Safe line comparison handling None values."""
                    if line1 is None and line2 is None:
                        return True
                    if line1 is None or line2 is None:
                        return False
                    return line1 == line2
                
                tied_books = [b for b in best_books 
                             if lines_equal(b["line"], best_book["line"]) and b["price"] == best_book["price"]]
                
                if len(tied_books) == 1:
                    best_data[side] = {
                        "book": best_book["book"],
                        "price": best_book["price"],
                        "desktop_link": best_book["desktop_link"],
                        "mobile_link": best_book["mobile_link"]
                    }
                else:
                    # Multiple tied books
                    book_names = [b["book"] for b in tied_books]
                    best_data[side] = {
                        "book": ", ".join(book_names),
                        "price": best_book["price"],
                        "desktop_link": tied_books[0]["desktop_link"],  # Use first one
                        "mobile_link": tied_books[0]["mobile_link"]
                    }
                
                # Add metrics to best data
                if side in metrics:
                    best_data[side].update(metrics[side])
        
        # Build payload
        payload = {
            "market": market,
            "line": line_str,
            "event_id": event_id,
            "home_team": event_info.get("home_team", ""),
            "away_team": event_info.get("away_team", ""),
            "commence_time": event_info.get("date", ""),
            "live": event_info.get("live", False),
            "books": dict(books_data),
            "best": best_data,
            "metrics": metrics,
            "last_update": now_iso()
        }
        
        # Add player info for player props
        if sample_odds.player_id:
            payload.update({
                "player_id": sample_odds.player_id,
                "player_name": sample_odds.player_name,
                "position": sample_odds.position,
                "team": sample_odds.team_abbr
            })
        
        market_data[key] = payload
    
    return market_data

def store_market_keys(market_data: Dict[str, Dict], ing: BaseIngestor, pipe) -> None:
    """Store market-level keys in Redis."""
    for key, payload in market_data.items():
        payload_json = json.dumps(payload, default=str)
        
        # Determine TTL based on scope
        scope = "live" if payload.get("live", False) else "pregame"
        ttl = 90 if scope == "live" else 1800  # 90s for live, 30min for pregame
        
        pipe.setex(key, ttl, payload_json)
        logger.debug(f"Stored market key: {key} ({len(payload_json)} bytes)")

def run_ingestion():
    """Main ingestion loop - fetch all sportsbooks and merge data."""
    logger.info("Starting OddsBlaze WNBA ingestion")
    
    # Load player cache
    try:
        player_cache = _load_cache_or_warm("wnba")
        logger.info(f"Loaded WNBA player cache: {len(player_cache)} players")
    except Exception as e:
        logger.error(f"Failed to load WNBA player cache: {e}")
        return
        
    # Initialize ingestor
    ing = BaseIngestor("wnba", "wnba", ttl_sec=1800)  # 30 minutes
    
    all_normalized = []
    all_events_info = {}
    
    # Fetch from all sportsbooks
    for sbook in SPORTSBOOKS:
        try:
            logger.info(f"📥 Fetching WNBA odds from {sbook}")
            data = fetch_sportsbook_odds(sbook)
            
            if data:
                normalized, events_info = normalize_sportsbook_data(data, player_cache)
                all_normalized.extend(normalized)
                all_events_info.update(events_info)
                logger.info(f"✅ {sbook}: {len(normalized)} odds processed")
            else:
                logger.warning(f"⚠️  No data from {sbook}")
                
            # Rate limiting - stagger requests
            time.sleep(0.5)
            
        except Exception as e:
            logger.error(f"❌ Error processing {sbook}: {e}")
    
    if not all_normalized:
        logger.warning("No WNBA odds data to process")
        return
    
    logger.info(f"🔄 Processing {len(all_normalized)} total WNBA odds")
    
    # Group odds by market for primary keys
    market_groups = defaultdict(list)
    for odds in all_normalized:
        market_key = (odds.market, odds.line, odds.event_id)
        market_groups[market_key].append(odds)
    
    # Build and store market keys
    with ing.pipeline() as pipe:
        total_keys = 0
        
        for market_key, odds_list in market_groups.items():
            try:
                market_data = build_market_primary_key(odds_list, all_events_info)
                store_market_keys(market_data, ing, pipe)
                total_keys += len(market_data)
                
            except Exception as e:
                logger.error(f"Error processing market {market_key}: {e}")
        
        # Execute pipeline
        pipe.execute()
        logger.info(f"✅ Stored {total_keys} WNBA market keys")
    
    # Build index keys
    try:
        build_index_keys(all_normalized, all_events_info, ing)
    except Exception as e:
        logger.error(f"Error building WNBA index keys: {e}")
    
    logger.info("🏀 WNBA OddsBlaze ingestion completed successfully")

def build_index_keys(normalized_odds: List[NormalizedOdds], events_info: Dict[str, Dict], ing: BaseIngestor):
    """Build index keys for navigation and filtering."""
    
    # Collect unique values
    events = set()
    markets = set()
    players_by_event = defaultdict(set)
    
    for odds in normalized_odds:
        events.add(odds.event_id)
        markets.add(odds.market)
        
        if odds.player_id:
            players_by_event[odds.event_id].add(odds.player_id)
    
    with ing.pipeline() as pipe:
        # Events index
        events_data = []
        for event_id in events:
            event_info = events_info.get(event_id, {})
            events_data.append({
                "event_id": event_id,
                "home_team": event_info.get("home_team", ""),
                "away_team": event_info.get("away_team", ""),
                "date": event_info.get("date", ""),
                "live": event_info.get("live", False)
            })
        
        pipe.setex(f"idx:{SPORT_CODE}:events:pregame", 1800, json.dumps(events_data))
        
        # Markets index
        pipe.setex(f"idx:{SPORT_CODE}:props:markets", 1800, json.dumps(list(markets)))
        
        # Players by event
        for event_id, player_ids in players_by_event.items():
            pipe.setex(f"idx:{SPORT_CODE}:props:players_by_event:{event_id}", 1800, json.dumps(list(player_ids)))
        
        pipe.execute()
        
    logger.info(f"📋 Built WNBA index keys: {len(events)} events, {len(markets)} markets")

def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(description="WNBA OddsBlaze Data Ingestor")
    parser.add_argument("--test", action="store_true", help="Run test mode")
    parser.add_argument("--sportsbook", type=str, help="Test specific sportsbook")
    
    args = parser.parse_args()
    
    if args.test:
        if args.sportsbook:
            logger.info(f"🧪 Testing WNBA fetch from {args.sportsbook}")
            data = fetch_sportsbook_odds(args.sportsbook)
            if data:
                print(f"✅ Successfully fetched WNBA data from {args.sportsbook}")
                print(f"Events: {len(data.get('events', []))}")
            else:
                print(f"❌ Failed to fetch WNBA data from {args.sportsbook}")
        else:
            logger.info("🧪 Running WNBA test ingestion")
            run_ingestion()
    else:
        logger.info("🏀 Starting production WNBA ingestion")
        run_ingestion()

if __name__ == "__main__":
    main()
