#!/usr/bin/env python3
"""
API endpoint to fetch live game odds (totals, spreads) from Redis.

This complements the hit rate profiles by providing real-time game context.

Usage (Next.js):
    POST /api/nba/game-odds
    {
      "event_id": "fb65d0c2-c484-5c1f-b4e0-a52ad34c461f"
    }
    
    OR
    
    {
      "game_id": "0022500291"  // NBA game ID
    }
    
    Response:
    {
      "event_id": "fb65d0c2-c484-5c1f-b4e0-a52ad34c461f",
      "game_id": "0022500291",
      "total": {
        "line": 225.5,
        "over_price": "-110",
        "under_price": "-110"
      },
      "spread": {
        "home": {
          "team": "IND",
          "line": -5.5,
          "price": "-110"
        },
        "away": {
          "team": "DET",
          "line": +5.5,
          "price": "-110"
        }
      },
      "moneyline": {
        "home": "-220",
        "away": "+180"
      }
    }
"""

import json
import os
from typing import Dict, Any, Optional, List

import redis
from dotenv import load_dotenv
from loguru import logger
from supabase import Client, create_client

# Load environment
load_dotenv("/opt/oddsmash/.env", override=False)

# ============================================================================
# Configuration
# ============================================================================

UPSTASH_URL = os.environ.get("UPSTASH_REDIS_REST_URL", "")
UPSTASH_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")

SUPABASE_URL = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
SUPABASE_KEY = (
    os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    or os.getenv("SUPABASE_KEY")
    or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
)

# Redis key for primary odds
REDIS_KEY_PRIMARY = "props:nba:rows:prim"

# Game-level market names (adjust based on your odds provider)
GAME_MARKETS = {
    "total": ["game_total", "total_points", "total"],
    "spread": ["spread", "point_spread", "game_spread"],
    "moneyline": ["moneyline", "money_line", "h2h"],
}


# ============================================================================
# Redis Client
# ============================================================================

_REDIS_CLIENT: Optional[redis.Redis] = None


def get_redis_client() -> redis.Redis:
    """Get or create Redis client."""
    global _REDIS_CLIENT
    
    if _REDIS_CLIENT is None:
        if not UPSTASH_URL or not UPSTASH_TOKEN:
            raise RuntimeError("UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN must be set")
        
        _REDIS_CLIENT = redis.from_url(
            UPSTASH_URL,
            password=UPSTASH_TOKEN,
            decode_responses=True,
        )
        logger.info(f"Redis client initialized: {UPSTASH_URL.split('@')[-1]}")
    
    return _REDIS_CLIENT


# ============================================================================
# Supabase Client
# ============================================================================

_SB_CLIENT: Optional[Client] = None


def get_supabase_client() -> Client:
    """Get or create Supabase client."""
    global _SB_CLIENT
    
    if _SB_CLIENT is None:
        if not SUPABASE_URL or not SUPABASE_KEY:
            raise RuntimeError("Supabase credentials not found in environment")
        
        _SB_CLIENT = create_client(SUPABASE_URL, SUPABASE_KEY)
        logger.info(f"Supabase client initialized: {SUPABASE_URL}")
    
    return _SB_CLIENT


# ============================================================================
# Event ID Mapping
# ============================================================================

def get_event_id_from_game_id(sb_client: Client, game_id: str) -> Optional[str]:
    """
    Get OddsBlaze event_id from NBA game_id.
    
    This requires a mapping table or matching via hit_rate_profiles.
    
    Args:
        sb_client: Supabase client
        game_id: NBA game ID (e.g., "0022500291")
    
    Returns:
        Event ID from odds API or None
    """
    try:
        # Get event_id from any hit rate profile for this game
        # (All props for same game share the same event_id)
        response = sb_client.table("nba_hit_rate_profiles") \
            .select("odds_selection_id") \
            .eq("game_id", game_id) \
            .limit(1) \
            .execute()
        
        if not response.data:
            return None
        
        # Extract event_id from the Redis data (we'd need to query Redis)
        # For now, return None - frontend should use event_id directly
        return None
    
    except Exception as e:
        logger.error(f"Error getting event_id for game {game_id}: {e}")
        return None


# ============================================================================
# Fetch Game Odds
# ============================================================================

def fetch_game_odds_from_redis(
    redis_client: redis.Redis,
    event_id: str
) -> Dict[str, Any]:
    """
    Fetch all game-level odds for an event.
    
    Args:
        redis_client: Redis connection
        event_id: OddsBlaze event ID
    
    Returns:
        Dict with total, spread, moneyline odds
    """
    try:
        # Fetch all primary lines
        all_lines = redis_client.hgetall(REDIS_KEY_PRIMARY)
        
        result = {
            "total": None,
            "spread": None,
            "moneyline": None,
        }
        
        # Parse and filter for this event's game-level markets
        for sid, json_str in all_lines.items():
            try:
                line_data = json.loads(json_str)
                
                # Check if this line is for our event
                if line_data.get("eid") != event_id:
                    continue
                
                market = line_data.get("mkt", "")
                
                # Total
                if market in GAME_MARKETS["total"]:
                    best = line_data.get("best", {})
                    result["total"] = {
                        "line": float(line_data.get("ln", 0)),
                        "over_price": best.get("o", {}).get("price") if isinstance(best.get("o"), dict) else None,
                        "under_price": best.get("u", {}).get("price") if isinstance(best.get("u"), dict) else None,
                    }
                
                # Spread
                elif market in GAME_MARKETS["spread"]:
                    team = line_data.get("team")
                    line_value = float(line_data.get("ln", 0))
                    best = line_data.get("best", {})
                    
                    if not result["spread"]:
                        result["spread"] = {}
                    
                    # Determine home/away based on team
                    # (You'd need game data to know which team is home)
                    result["spread"][team] = {
                        "team": team,
                        "line": line_value,
                        "price": best.get("o", {}).get("price") if isinstance(best.get("o"), dict) else None,
                    }
                
                # Moneyline
                elif market in GAME_MARKETS["moneyline"]:
                    team = line_data.get("team")
                    best = line_data.get("best", {})
                    
                    if not result["moneyline"]:
                        result["moneyline"] = {}
                    
                    result["moneyline"][team] = best.get("o", {}).get("price") if isinstance(best.get("o"), dict) else None
            
            except (json.JSONDecodeError, ValueError, KeyError) as e:
                continue
        
        return result
    
    except Exception as e:
        logger.error(f"Error fetching game odds from Redis: {e}")
        return {"total": None, "spread": None, "moneyline": None}


# ============================================================================
# Main Handler
# ============================================================================

def handler(request_body: Dict[str, Any]) -> Dict[str, Any]:
    """
    Main API handler for fetching game odds.
    
    Args:
        request_body: {
            "event_id": str (required) OR "game_id": str
        }
    
    Returns:
        Response dict with game odds or error
    """
    event_id = request_body.get("event_id")
    game_id = request_body.get("game_id")
    
    if not event_id and not game_id:
        return {
            "error": "Either event_id or game_id is required",
            "status": 400
        }
    
    try:
        # If only game_id provided, try to get event_id
        if not event_id and game_id:
            sb_client = get_supabase_client()
            event_id = get_event_id_from_game_id(sb_client, game_id)
            
            if not event_id:
                return {
                    "error": f"Could not find event_id for game_id: {game_id}",
                    "status": 404
                }
        
        # Fetch odds from Redis
        redis_client = get_redis_client()
        odds = fetch_game_odds_from_redis(redis_client, event_id)
        
        return {
            "event_id": event_id,
            "game_id": game_id,
            "total": odds["total"],
            "spread": odds["spread"],
            "moneyline": odds["moneyline"],
            "status": 200
        }
    
    except Exception as e:
        logger.error(f"Error in game odds handler: {e}")
        return {
            "error": str(e),
            "status": 500
        }


# ============================================================================
# For testing locally
# ============================================================================

if __name__ == "__main__":
    # Test with a sample request
    test_request = {
        "event_id": "fb65d0c2-c484-5c1f-b4e0-a52ad34c461f"
    }
    
    logger.info("Testing game odds API...")
    response = handler(test_request)
    
    print("\n" + "=" * 70)
    print("API RESPONSE")
    print("=" * 70)
    print(json.dumps(response, indent=2))









