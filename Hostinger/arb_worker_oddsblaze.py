#!/usr/bin/env python3
"""
OddsBlaze Arbitrage Worker
Fetches pre-calculated arbitrage opportunities from OddsBlaze API
"""

import os
import json
import time
import argparse
from datetime import datetime, timezone
from typing import Dict, List, Any, Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import redis
from dotenv import load_dotenv
from loguru import logger

# --------------- Config ---------------
logger.add("/opt/oddsmash/logs/arb_oddsblaze.log", rotation="10 MB", retention="7 days")
load_dotenv("/opt/oddsmash/.env", override=False)

# OddsBlaze Config
ODDSBLAZE_ARB_URL = "https://arbs.oddsblaze.com/"
ODDSBLAZE_API_KEY = os.environ["ODDSBLAZE_API_KEY"]
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "15"))

# Redis Config
UPSTASH_URL = os.environ["UPSTASH_REDIS_REST_URL"]
UPSTASH_TOKEN = os.environ["UPSTASH_REDIS_REST_TOKEN"]

# Output Config
OUTPUT_KEY = "feature:arbitrage_opportunities_oddsblaze"  # New key for testing
TTL_SECONDS = 3 * 3600  # 3 hours
MIN_ARB_PCT = 0.5  # minimum % to track

def build_session() -> requests.Session:
    """Build HTTP session with retries and compression."""
    s = requests.Session()
    
    retry_strategy = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
    )
    adapter = HTTPAdapter(max_retries=retry_strategy)
    s.mount("http://", adapter)
    s.mount("https://", adapter)
    
    s.headers.update({
        "Accept": "application/json",
        "Accept-Encoding": "gzip, deflate",
        "User-Agent": "OddSmash-Arb/1.0"
    })
    
    return s

SESSION = build_session()

def get_redis_client():
    """Create Redis client for Upstash."""
    return redis.Redis(
        host=UPSTASH_URL.replace("https://", "").split(":")[0],
        port=6379,
        password=UPSTASH_TOKEN,
        ssl=True,
        decode_responses=True,
    )

def fetch_arbitrage_opportunities() -> Optional[Dict[str, Any]]:
    """Fetch arbitrage opportunities from OddsBlaze."""
    params = {"key": ODDSBLAZE_API_KEY}
    
    try:
        logger.info("Fetching arbitrage opportunities from OddsBlaze...")
        resp = SESSION.get(ODDSBLAZE_ARB_URL, params=params, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        
        logger.info(f"Successfully fetched {len(data.get('arbs', []))} arbitrage opportunities")
        return data
        
    except requests.RequestException as e:
        logger.error(f"Failed to fetch arbitrage data: {e}")
        return None
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JSON response: {e}")
        return None

def determine_sport_from_market(market: str, event_data: Dict[str, Any]) -> str:
    """Determine sport from market name and event context."""
    market_lower = market.lower()
    
    # NFL indicators
    if any(keyword in market_lower for keyword in ["passing", "rushing", "receiving", "touchdown"]):
        return "NFL"
    
    # MLB indicators  
    if any(keyword in market_lower for keyword in ["hits", "strikeouts", "home runs", "rbi"]):
        return "MLB"
    
    # WNBA indicators
    if any(keyword in market_lower for keyword in ["points", "rebounds", "assists"]) and "basketball" in str(event_data):
        return "WNBA"
        
    # Default fallback based on event context or market patterns
    return "UNKNOWN"

def _sport_code(sport_label: str) -> str:
    """Map display sport to internal code used in Redis keys."""
    sl = (sport_label or "").lower()
    if sl == "nfl":
        return "nfl"
    if sl == "mlb":
        return "mlb"
    if sl == "wnba":
        return "wnba"
    # Try to infer from label variants
    if "football" in sl:
        return "nfl"
    if "baseball" in sl:
        return "mlb"
    if "wnba" in sl:
        return "wnba"
    return sl or "unknown"

def _map_market_code(sport_code: str, market: str) -> Optional[str]:
    """Best-effort normalize OddsBlaze market name to internal market code used in props keys."""
    m = (market or "").lower()
    sc = sport_code
    # NFL
    if sc == "nfl":
        nfl_map = {
            "passing yards": "passing_yards",
            "pass yards": "passing_yards",
            "rushing yards": "rushing_yards",
            "receiving yards": "receiving_yards",
            "receptions": "receptions",
            "pass touchdowns": "passing_tds",
            "interceptions": "pass_interceptions",
            "rush attempts": "rush_attempts",
            "pass attempts": "pass_attempts",
            "passing attempts": "pass_attempts",
            "player passing attempts": "pass_attempts",
            "pass completions": "pass_completions",
            "passing completions": "pass_completions",
            "player passing completions": "pass_completions",
            "longest reception": "longest_reception",
            "longest rush": "longest_rush",
            "anytime touchdown": "anytime_td",
        }
        for k, v in nfl_map.items():
            if k in m:
                return v
    # MLB
    if sc == "mlb":
        mlb_map = {
            "hits": "hits",
            "rbis": "rbis",
            "runs": "runs",
            "home runs": "home_runs",
            "strikeouts": "pitcher_strikeouts",
            "batting strikeouts": "strikeouts",
            "walks": "walks",
            "total bases": "total_bases",
            "singles": "singles",
            "doubles": "doubles",
            "triples": "triples",
            "earned runs": "pitcher_earned_runs",
            "innings pitched": "pitcher_innings_pitched",
        }
        for k, v in mlb_map.items():
            if k in m:
                return v
    # WNBA
    if sc == "wnba":
        wnba_map = {
            "points": "points",
            "rebounds": "rebounds",
            "assists": "assists",
            "threes": "threes_made",
            "3-pointers": "threes_made",
            "double-double": "double_double",
            "triple-double": "triple_double",
            "pra": "points_rebounds_assists",
        }
        for k, v in wnba_map.items():
            if k in m:
                return v
    return None

def normalize_arbitrage_data(arb_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Normalize OddsBlaze arbitrage data to our format."""
    if not arb_data or "arbs" not in arb_data:
        return []
    
    updated_at = arb_data.get("updated", datetime.now(timezone.utc).isoformat())
    normalized_arbs = []
    
    for arb in arb_data["arbs"]:
        try:
            # Extract basic info
            arb_id = arb.get("id", "")
            arb_pct = arb.get("pct", 0)
            market = arb.get("market", "")
            
            # Skip if below minimum threshold
            if arb_pct < MIN_ARB_PCT:
                continue
            
            # Extract event info
            event = arb.get("event", {})
            event_id = event.get("id", "")
            teams = event.get("teams", {})
            home_team = teams.get("home", {}).get("abbreviation", "")
            away_team = teams.get("away", {}).get("abbreviation", "")
            start_time = event.get("date", "")
            is_live = event.get("live", False)
            
            # Extract odds (should be exactly 2 sides for arbitrage)
            odds_list = arb.get("odds", [])
            if len(odds_list) != 2:
                logger.warning(f"Arbitrage {arb_id} has {len(odds_list)} odds, expected 2")
                continue
            
            # Process the two sides
            side1, side2 = odds_list[0], odds_list[1]
            
            # Determine which is over/under, yes/no, or side A/B
            side1_selection = side1.get("selection", {})
            side2_selection = side2.get("selection", {})
            
            side1_side = side1_selection.get("side", "").lower()
            side2_side = side2_selection.get("side", "").lower()
            
            # Parse prices
            try:
                side1_price = int(side1.get("price", "").replace("+", ""))
                side2_price = int(side2.get("price", "").replace("+", ""))
            except (ValueError, TypeError):
                logger.warning(f"Invalid price format in arbitrage {arb_id}")
                continue
            
            # Determine sport (display label) then internal sport code for keys
            sport_label = determine_sport_from_market(market, event)
            sport_code = _sport_code(sport_label)
            
            # Calculate stake percentages (simple version)
            side1_decimal = (side1_price / 100 + 1) if side1_price > 0 else (100 / abs(side1_price) + 1)
            side2_decimal = (side2_price / 100 + 1) if side2_price > 0 else (100 / abs(side2_price) + 1)
            
            side1_prob = 1 / side1_decimal
            side2_prob = 1 / side2_decimal
            total_prob = side1_prob + side2_prob
            
            side1_stake_pct = (side1_prob / total_prob) * 100
            side2_stake_pct = (side2_prob / total_prob) * 100
            
            # Build normalized opportunity
            player_name = side1_selection.get("name") or side2_selection.get("name") or ""
            # Cleaner human description
            desc_market = market
            desc_line = side1_selection.get("line") or side2_selection.get("line")
            desc = f"{player_name} {desc_market} {desc_line} — Over {side1.get('sportsbook',{}).get('id','')} {side1_price} vs Under {side2.get('sportsbook',{}).get('id','')} {side2_price}"
            normalized_arb = {
                "sport": sport_label,
                "event_id": event_id,
                "description": desc,
                "market_key": market,
                "line": side1_selection.get("line") or side2_selection.get("line"),
                "arb_percentage": round(arb_pct, 2),
                
                # Side 1 (over/yes/first option)
                "over_book": side1.get("sportsbook", {}).get("id", ""),
                "over_odds": side1_price,
                "over_sid": None,  # OddsBlaze doesn't provide sids in arb endpoint
                "over_link": side1.get("links", {}).get("desktop"),
                "over_mobile_link": side1.get("links", {}).get("mobile"),
                "over_stake_pct": round(side1_stake_pct, 2),
                "over_selection": side1.get("name", ""),
                
                # Side 2 (under/no/second option)
                "under_book": side2.get("sportsbook", {}).get("id", ""),
                "under_odds": side2_price,
                "under_sid": None,  # OddsBlaze doesn't provide sids in arb endpoint
                "under_link": side2.get("links", {}).get("desktop"),
                "under_mobile_link": side2.get("links", {}).get("mobile"),
                "under_stake_pct": round(side2_stake_pct, 2),
                "under_selection": side2.get("name", ""),
                
                # Game/event info
                "game": f"{away_team} @ {home_team}" if away_team and home_team else "",
                "start_time": start_time,
                "is_live": is_live,
                
                # Metadata
                "pointer": arb_id,
                "found_at": updated_at,  # Use API update time as found time
                "last_seen": datetime.now(timezone.utc).isoformat(),
                "source": "oddsblaze_api"
            }

            # Enhanced pointer for drilldown to market-level key with filters
            market_code = _map_market_code(sport_code, market)
            scope = "live" if is_live else "pregame"
            if market_code and sport_code in ("nfl", "mlb", "wnba"):
                pointer_obj = {
                    "type": "market_filter",
                    "key": f"odds:{sport_code}:props:{market_code}:primary:{scope}",
                    "filters": {
                        "player_name": player_name,
                        "line": normalized_arb["line"],
                        "event_id": event_id
                    }
                }
            else:
                # Fallback to event-level key drilldown (aggregated event payload)
                pointer_obj = {
                    "type": "event_filter",
                    "key": f"odds:{sport_code}:event:{event_id}:{scope}",
                    "filters": {
                        "market": market,
                        "player_name": player_name,
                        "line": normalized_arb["line"]
                    }
                }

            # Attach new pointer fields (keep original vendor pointer separately)
            normalized_arb["vendor_pointer"] = normalized_arb.pop("pointer") if "pointer" in normalized_arb else arb_id
            normalized_arb["pointer_type"] = pointer_obj["type"]
            normalized_arb["pointer_key"] = pointer_obj["key"]
            normalized_arb["pointer_filters"] = pointer_obj["filters"]
            # Also include the whole object for convenience
            normalized_arb["pointer_ex"] = pointer_obj
            
            normalized_arbs.append(normalized_arb)
            
        except Exception as e:
            logger.warning(f"Failed to normalize arbitrage opportunity: {e}")
            continue
    
    return normalized_arbs

def load_existing_opportunities(redis_client) -> Dict[str, Dict[str, Any]]:
    """Load existing opportunities for history tracking."""
    existing = {}
    try:
        existing_raw = redis_client.get(OUTPUT_KEY)
        if existing_raw:
            for opp in json.loads(existing_raw):
                pointer = opp.get("pointer")
                if pointer:
                    existing[pointer] = opp
    except Exception as e:
        logger.warning(f"Failed to load existing opportunities: {e}")
    
    return existing

def merge_with_history(new_opportunities: List[Dict[str, Any]], existing: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge new opportunities with existing history to preserve found_at times."""
    for opp in new_opportunities:
        pointer = opp.get("pointer")
        if pointer in existing:
            # Preserve original found_at time
            opp["found_at"] = existing[pointer].get("found_at", opp["found_at"])
    
    return new_opportunities

def save_opportunities(opportunities: List[Dict[str, Any]], redis_client):
    """Save opportunities to Redis."""
    # Sort by arbitrage percentage (highest first)
    opportunities.sort(key=lambda x: x.get("arb_percentage", 0), reverse=True)
    
    try:
        redis_client.set(OUTPUT_KEY, json.dumps(opportunities), ex=TTL_SECONDS)
        logger.info(f"Saved {len(opportunities)} arbitrage opportunities to Redis")
        
        # Log top opportunities
        for i, opp in enumerate(opportunities[:5]):
            logger.info(f"  #{i+1}: {opp['arb_percentage']}% - {opp['description']} ({opp['sport']})")
            
    except Exception as e:
        logger.error(f"Failed to save opportunities to Redis: {e}")

def run_arbitrage_worker():
    """Main arbitrage worker function."""
    logger.info("Starting OddsBlaze arbitrage worker")
    
    try:
        # Test Redis connection
        redis_client = get_redis_client()
        redis_client.ping()
        logger.info("✅ Connected to Redis")
        
        # Fetch arbitrage data from OddsBlaze
        arb_data = fetch_arbitrage_opportunities()
        if not arb_data:
            logger.warning("No arbitrage data received from OddsBlaze")
            return
        
        # Normalize the data
        opportunities = normalize_arbitrage_data(arb_data)
        logger.info(f"Normalized {len(opportunities)} arbitrage opportunities")
        
        # Load existing opportunities for history
        existing = load_existing_opportunities(redis_client)
        
        # Merge with history
        opportunities = merge_with_history(opportunities, existing)
        
        # Save to Redis
        save_opportunities(opportunities, redis_client)
        
        # Summary stats
        by_sport = {}
        total_pct = 0
        for opp in opportunities:
            sport = opp.get("sport", "UNKNOWN")
            by_sport[sport] = by_sport.get(sport, 0) + 1
            total_pct += opp.get("arb_percentage", 0)
        
        avg_pct = total_pct / len(opportunities) if opportunities else 0
        
        logger.info(f"Arbitrage summary:")
        logger.info(f"  Total opportunities: {len(opportunities)}")
        logger.info(f"  Average arb %: {avg_pct:.2f}%")
        logger.info(f"  By sport: {by_sport}")
        
    except redis.ConnectionError:
        logger.error("❌ Redis connection failed")
    except Exception as e:
        logger.error(f"❌ Arbitrage worker failed: {e}")

def main():
    """Entry point with argument parsing."""
    global MIN_ARB_PCT
    
    parser = argparse.ArgumentParser(description="OddsBlaze Arbitrage Worker")
    parser.add_argument("--test", action="store_true", help="Test mode - single run")
    parser.add_argument("--min-pct", type=float, default=MIN_ARB_PCT, help="Minimum arbitrage percentage")
    
    args = parser.parse_args()
    
    # Override minimum percentage if specified
    MIN_ARB_PCT = args.min_pct
    
    if args.test:
        logger.info("Running in test mode")
    
    run_arbitrage_worker()

if __name__ == "__main__":
    main()
