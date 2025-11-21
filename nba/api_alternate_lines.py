#!/usr/bin/env python3
"""
API endpoint to fetch alternate betting lines from Redis.

This is a Next.js API route handler that fetches alternate lines for a given
player prop using the selection ID (SID) stored in nba_hit_rate_profiles.

Usage (Next.js):
    Place this in: /api/nba/alternate-lines/route.ts
    
    POST /api/nba/alternate-lines
    {
      "player_id": 201939,
      "market": "player_points",
      "game_id": "0022500291"
    }
    
    Response:
    {
      "player_id": 201939,
      "player_name": "Stephen Curry",
      "market": "player_points",
      "primary_line": 25.5,
      "alternate_lines": [
        { "line": 23.5, "over_price": "-120", "under_price": "+100" },
        { "line": 24.5, "over_price": "-135", "under_price": "+115" },
        { "line": 25.5, "over_price": "-150", "under_price": "+130" },
        { "line": 26.5, "over_price": "-165", "under_price": "+145" },
        { "line": 27.5, "over_price": "-180", "under_price": "+160" }
      ]
    }
"""

import json
import os
from typing import List, Dict, Any, Optional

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

# Redis key for alternate lines: props:nba:rows:alt:{sid}
REDIS_ALT_KEY_PREFIX = "props:nba:rows:alt:"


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
# API Logic
# ============================================================================

def get_selection_id(
    sb_client: Client,
    player_id: int,
    market: str,
    game_id: str
) -> Optional[str]:
    """
    Fetch the selection ID (SID) from nba_hit_rate_profiles.
    
    Args:
        sb_client: Supabase client
        player_id: NBA player ID
        market: Market type (e.g., 'player_points')
        game_id: Game ID
    
    Returns:
        Selection ID (SID) or None
    """
    try:
        response = sb_client.table("nba_hit_rate_profiles") \
            .select("odds_selection_id, line, team_abbr") \
            .eq("player_id", player_id) \
            .eq("market", market) \
            .eq("game_id", game_id) \
            .single() \
            .execute()
        
        if response.data:
            return response.data.get("odds_selection_id")
        
        return None
    
    except Exception as e:
        logger.error(f"Error fetching selection ID: {e}")
        return None


def fetch_alternate_lines_from_redis(
    redis_client: redis.Redis,
    selection_id: str
) -> List[Dict[str, Any]]:
    """
    Fetch alternate lines from Redis for a given selection ID.
    
    Args:
        redis_client: Redis connection
        selection_id: Selection ID (SID)
    
    Returns:
        List of alternate lines with prices
    """
    try:
        # Construct Redis key
        redis_key = f"{REDIS_ALT_KEY_PREFIX}{selection_id}"
        
        # Fetch all alternate lines (hash field: line value, hash value: JSON data)
        alt_lines_raw = redis_client.hgetall(redis_key)
        
        if not alt_lines_raw:
            logger.warning(f"No alternate lines found for SID: {selection_id}")
            return []
        
        # Parse alternate lines
        alternate_lines = []
        for line_str, json_str in alt_lines_raw.items():
            try:
                line_data = json.loads(json_str)
                
                # Extract prices
                over_price = None
                under_price = None
                
                if "o" in line_data:
                    over_price = line_data["o"].get("p") if isinstance(line_data["o"], dict) else None
                if "u" in line_data:
                    under_price = line_data["u"].get("p") if isinstance(line_data["u"], dict) else None
                
                alternate_lines.append({
                    "line": float(line_str),
                    "over_price": over_price,
                    "under_price": under_price,
                })
            
            except (json.JSONDecodeError, ValueError) as e:
                logger.warning(f"Failed to parse alternate line {line_str}: {e}")
                continue
        
        # Sort by line value
        alternate_lines.sort(key=lambda x: x["line"])
        
        logger.info(f"Found {len(alternate_lines)} alternate lines for SID: {selection_id}")
        return alternate_lines
    
    except Exception as e:
        logger.error(f"Error fetching alternate lines from Redis: {e}")
        return []


def get_player_name(sb_client: Client, player_id: int) -> str:
    """Fetch player name from database."""
    try:
        response = sb_client.table("nba_players_hr") \
            .select("name") \
            .eq("nba_player_id", player_id) \
            .single() \
            .execute()
        
        return response.data.get("name", "Unknown") if response.data else "Unknown"
    
    except Exception:
        return "Unknown"


# ============================================================================
# Main Handler (for Next.js API route)
# ============================================================================

def handler(request_body: Dict[str, Any]) -> Dict[str, Any]:
    """
    Main API handler for fetching alternate lines.
    
    Args:
        request_body: {
            "player_id": int,
            "market": str,
            "game_id": str
        }
    
    Returns:
        Response dict with alternate lines or error
    """
    # Validate inputs
    player_id = request_body.get("player_id")
    market = request_body.get("market")
    game_id = request_body.get("game_id")
    
    if not player_id or not market or not game_id:
        return {
            "error": "player_id, market, and game_id are required",
            "status": 400
        }
    
    try:
        # Initialize clients
        sb_client = get_supabase_client()
        redis_client = get_redis_client()
        
        # Step 1: Get selection ID from database
        selection_id = get_selection_id(sb_client, player_id, market, game_id)
        
        if not selection_id:
            return {
                "error": f"No hit rate profile found for player {player_id}, market {market}, game {game_id}",
                "status": 404
            }
        
        # Step 2: Fetch alternate lines from Redis
        alternate_lines = fetch_alternate_lines_from_redis(redis_client, selection_id)
        
        # Step 3: Get player name
        player_name = get_player_name(sb_client, player_id)
        
        # Step 4: Get primary line from hit rate profile
        profile = sb_client.table("nba_hit_rate_profiles") \
            .select("line") \
            .eq("player_id", player_id) \
            .eq("market", market) \
            .eq("game_id", game_id) \
            .single() \
            .execute()
        
        primary_line = profile.data.get("line") if profile.data else None
        
        return {
            "player_id": player_id,
            "player_name": player_name,
            "market": market,
            "game_id": game_id,
            "primary_line": primary_line,
            "alternate_lines": alternate_lines,
            "status": 200
        }
    
    except Exception as e:
        logger.error(f"Error in alternate lines handler: {e}")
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
        "player_id": 201939,  # Stephen Curry
        "market": "player_points",
        "game_id": "0022500291"
    }
    
    logger.info("Testing alternate lines API...")
    response = handler(test_request)
    
    print("\n" + "=" * 70)
    print("API RESPONSE")
    print("=" * 70)
    print(json.dumps(response, indent=2))









