#!/usr/bin/env python3
"""
NBA Hit Rate Profile Calculator

This script:
1. Fetches primary odds lines from Redis (props:nba:rows:prim)
2. Matches with historical box scores from Supabase
3. Calculates hit rates (L5, L10, L20, Season)
4. Stores results in nba_hit_rate_profiles table for fast frontend queries

Usage:
    python calculate_hit_rates.py              # Calculate for all upcoming games
    python calculate_hit_rates.py --dry-run    # Preview calculations
    python calculate_hit_rates.py --market player_points  # Specific market only
"""

import os
import sys
import json
import argparse
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime, timedelta, timezone
from collections import defaultdict

import redis
import pandas as pd
from loguru import logger
from supabase import create_client, Client
from postgrest.exceptions import APIError
from dotenv import load_dotenv

# Load environment variables
load_dotenv("/opt/oddsmash/.env", override=False)


# ============================================================
# CONFIGURATION
# ============================================================

# SSE consumer hitrate key (v2 to match sse_consumer_nba.py)
# NOTE: This script is deprecated - use calculate_hit_rates_optimized.py instead
REDIS_KEY_HITRATE = "hitrate:nba:v2"


def build_stable_key(eid: str, ent: str, mkt: str) -> str:
    """
    Build a stable key for hit rate lookups (no line included).
    This key never changes when lines move.
    Must match the function in ingestor_nba_oddsblaze_v2.py
    """
    import hashlib
    raw = f"{eid}|{ent}|{mkt}"
    return hashlib.sha1(raw.encode()).hexdigest()

# Market to database column mapping
# NOTE: Database uses "pts" not "points" (see BOX_COL_RENAMES in ingest_daily_boxscores.py)
MARKET_TO_COLUMN = {
    "player_points": "pts",  # Database column is "pts"
    "player_rebounds": "reb",
    "player_assists": "ast",
    "player_threes_made": "fg3m",
    "player_blocks": "blk",
    "player_steals": "stl",
    "player_turnovers": "tov",
    "player_points_rebounds_assists": "pra",  # Calculated: pts + reb + ast
    "player_points_rebounds": "pr",  # Calculated: pts + reb
    "player_points_assists": "pa",  # Calculated: pts + ast
    "player_rebounds_assists": "ra",  # Calculated: reb + ast
    "player_blocks_steals": "bs",  # Calculated: blk + stl
}

# Markets that require calculation (combo stats)
# NOTE: combo stats use "pts" not "points"
COMBO_STATS = {
    "player_points_rebounds_assists": ["pts", "reb", "ast"],
    "player_points_rebounds": ["pts", "reb"],
    "player_points_assists": ["pts", "ast"],
    "player_rebounds_assists": ["reb", "ast"],
    "player_blocks_steals": ["blk", "stl"],
}


# ============================================================
# LINE QUALITY ASSESSMENT
# ============================================================

def american_odds_to_decimal(odds_str: str) -> Optional[float]:
    """Convert American odds (e.g., '-150', '+120') to decimal."""
    if not odds_str:
        return None
    
    try:
        odds_str = odds_str.strip()
        if odds_str.startswith('+'):
            return 1 + (int(odds_str[1:]) / 100)
        elif odds_str.startswith('-'):
            return 1 + (100 / int(odds_str[1:]))
        else:
            # Already decimal or invalid format
            return float(odds_str)
    except (ValueError, ZeroDivisionError):
        return None


def convert_both_odds_to_decimal(
    over_price: Optional[str],
    under_price: Optional[str]
) -> tuple[Optional[float], Optional[float]]:
    """
    Convert both over and under odds to decimal format.
    
    Args:
        over_price: Over odds (e.g., "-150")
        under_price: Under odds (e.g., "+130")
    
    Returns:
        Tuple of (over_price_decimal, under_price_decimal)
        Higher decimal = better odds for bettor
    """
    over_decimal = american_odds_to_decimal(over_price) if over_price else None
    under_decimal = american_odds_to_decimal(under_price) if under_price else None
    
    return over_decimal, under_decimal


def calculate_line_quality(
    over_price: Optional[str],
    under_price: Optional[str],
    book_count: int = 1
) -> str:
    """
    Determine line quality based on odds pricing and book count.
    
    Args:
        over_price: Over odds (e.g., "-150")
        under_price: Under odds (e.g., "+130")
        book_count: Number of books offering this line
    
    Returns:
        'sharp' = competitive odds (close to -110/-110)
        'soft' = high juice but reasonable
        'trap' = extreme juice or single-book line
    """
    # If only one book and extreme juice, it's a trap
    if book_count == 1:
        # Check if either side has extreme juice
        if over_price and (over_price.startswith('-10') or over_price.startswith('-11') or over_price.startswith('-12')):
            # Over is heavily juiced (-1000+)
            over_decimal = american_odds_to_decimal(over_price)
            if over_decimal and over_decimal < 1.10:  # Implies > -1000 odds
                return 'trap'
        
        if under_price and (under_price.startswith('-10') or under_price.startswith('-11') or under_price.startswith('-12')):
            # Under is heavily juiced
            under_decimal = american_odds_to_decimal(under_price)
            if under_decimal and under_decimal < 1.10:
                return 'trap'
        
        # Single book but reasonable odds
        return 'soft'
    
    # Multiple books - check odds quality
    over_decimal = american_odds_to_decimal(over_price) if over_price else None
    under_decimal = american_odds_to_decimal(under_price) if under_price else None
    
    # Standard vig is around -110 (1.909 decimal)
    # We'll accept -130 to +110 as "sharp" (1.769 to 2.10 decimal)
    sharp_min = 1.75
    sharp_max = 2.15
    
    # If both sides are within sharp range, it's sharp
    if over_decimal and under_decimal:
        if sharp_min <= over_decimal <= sharp_max and sharp_min <= under_decimal <= sharp_max:
            return 'sharp'
    
    # If either side has extreme juice (< 1.10 = worse than -1000), it's a trap
    if (over_decimal and over_decimal < 1.10) or (under_decimal and under_decimal < 1.10):
        return 'trap'
    
    # Otherwise it's soft (high juice but not extreme)
    return 'soft'


def count_books(line_data: Dict[str, Any]) -> int:
    """
    Count how many sportsbooks are offering the primary line.
    
    Args:
        line_data: Raw Redis hitrate data (hitrate:nba:v2 format)
    
    Returns:
        Number of books offering the primary line
    """
    primary_ln = line_data.get("primary_ln")
    if primary_ln is None:
        return 1
    
    # Find the line entry matching primary_ln
    lines_array = line_data.get("lines", [])
    for line_entry in lines_array:
        if line_entry.get("ln") == primary_ln:
            books = line_entry.get("books", {})
            return len(books) if isinstance(books, dict) else 1
    
    return 1  # Default to 1 if we can't determine


# ============================================================
# REDIS CLIENT
# ============================================================

def get_redis_client() -> redis.Redis:
    """Initialize Redis client for Upstash (matching VPS config)."""
    upstash_url = os.getenv("UPSTASH_REDIS_REST_URL", "")
    upstash_token = os.getenv("UPSTASH_REDIS_REST_TOKEN", "")
    
    if not upstash_url or not upstash_token:
        raise RuntimeError("UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN must be set in environment")
    
    # Parse URL
    host = upstash_url.replace("https://", "").replace("http://", "").split(":")[0]
    
    client = redis.Redis(
        host=host,
        port=6379,
        password=upstash_token,
        ssl=True,
        decode_responses=True,
    )
    
    logger.info(f"Redis client initialized: {host}")
    return client


# ============================================================
# SUPABASE CLIENT
# ============================================================

_SB_CLIENT: Optional[Client] = None


def _supabase_creds() -> tuple[str, str]:
    """Load Supabase credentials from environment."""
    url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
    key = (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        or os.getenv("SUPABASE_KEY")
        or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
    )
    if not url or not key:
        raise RuntimeError(
            "Supabase creds missing. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY "
            "in /opt/oddsmash/.env (NEXT_PUBLIC_* fallbacks allowed for dev)."
        )
    if key == os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY") and not (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY")
    ):
        logger.warning(
            "Using ANON key for Supabase writes; prefer SUPABASE_SERVICE_ROLE_KEY."
        )
    return url, key


def supabase_client() -> Client:
    """Initialize and return Supabase client (lazy initialization)."""
    global _SB_CLIENT
    if _SB_CLIENT is None:
        url, key = _supabase_creds()
        _SB_CLIENT = create_client(url, key)
        logger.info(f"Supabase client initialized: {url}")
    return _SB_CLIENT


# ============================================================
# DATA FETCHING
# ============================================================

def fetch_primary_lines_from_redis(redis_client: redis.Redis, market_filter: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Fetch all primary odds lines from Redis.
    
    Args:
        redis_client: Redis connection
        market_filter: Optional market filter (e.g., 'player_points')
    
    Returns:
        List of parsed odds lines
    """
    logger.info(f"Fetching lines from Redis hitrate key: {REDIS_KEY_HITRATE}")
    
    try:
        # HGETALL returns dict of {stable_key: json_string}
        all_lines = redis_client.hgetall(REDIS_KEY_HITRATE)
        
        logger.info(f"Found {len(all_lines)} total lines in Redis")
        
        # Debug: Track what markets we're seeing
        seen_markets = defaultdict(int)
        skipped_markets = defaultdict(int)
        sample_line_dumped = False
        
        parsed_lines = []
        for sid, json_str in all_lines.items():
            try:
                line_data = json.loads(json_str)
                
                # Debug: Dump first line to see structure
                if not sample_line_dumped:
                    logger.info(f"\n📝 Sample Redis line structure:")
                    logger.info(f"SID: {sid}")
                    logger.info(f"Data keys: {list(line_data.keys())}")
                    logger.info(f"Sample: {json.dumps(line_data, indent=2)[:500]}...")
                    sample_line_dumped = True
                
                # Track all markets we see (using abbreviated key "mkt")
                market = line_data.get("mkt")
                seen_markets[market] += 1
                
                # Filter by market if specified
                if market_filter and market != market_filter:
                    continue
                
                # Only process player props (skip game markets)
                if market not in MARKET_TO_COLUMN:
                    skipped_markets[market] += 1
                    continue
                
                # Extract player ID from "ent" field (format: "pid:uuid")
                ent = line_data.get("ent", "")
                odds_player_id = ent.replace("pid:", "") if ent.startswith("pid:") else ent
                
                # Extract live status (now at top level in hitrate:nba:v2)
                is_live = line_data.get("live", False)
                game_date = None  # Will be fetched from game info
                
                # Extract best odds (for over/under prices)
                best = line_data.get("best", {})
                over_price = None
                under_price = None
                if isinstance(best, dict):
                    if "o" in best and isinstance(best["o"], dict):
                        over_price = best["o"].get("price")
                    if "u" in best and isinstance(best["u"], dict):
                        under_price = best["u"].get("price")
                
                # Count number of books offering this line
                book_count = count_books(line_data)
                
                # Determine line quality
                line_quality = calculate_line_quality(over_price, under_price, book_count)
                
                # Build stable key (eid + ent + mkt, no line)
                eid = line_data.get("eid", "")
                stable_key = build_stable_key(eid, ent, market)
                
                # Get primary line (best line for hitrate calculation)
                primary_ln = line_data.get("primary_ln")
                if primary_ln is None:
                    continue
                
                parsed_lines.append({
                    "sid": sid,
                    "stable_key": stable_key,  # Never changes when lines move
                    "event_id": eid,
                    "player_name": line_data.get("player"),  # Player name
                    "odds_player_id": odds_player_id,  # OddsBlaze player ID (UUID)
                    "team_abbr": line_data.get("team"),  # Team abbreviation
                    "market": market,
                    "line": float(primary_ln),
                    "over_price": over_price,
                    "under_price": under_price,
                    "book_count": book_count,
                    "line_quality": line_quality,
                    "is_live": is_live,
                    "game_date": game_date,
                    "raw_data": line_data,  # Keep for debugging
                })
            except (json.JSONDecodeError, KeyError, ValueError) as e:
                logger.warning(f"Failed to parse line {sid}: {e}")
                continue
        
        logger.info(f"✅ Parsed {len(parsed_lines)} player prop lines")
        
        # Log all markets seen in Redis
        logger.info(f"\n📊 Markets found in Redis (total: {len(seen_markets)}):")
        for market, count in sorted(seen_markets.items(), key=lambda x: x[1], reverse=True)[:20]:
            logger.info(f"  - {market}: {count} lines")
        
        # Log markets that were skipped
        if skipped_markets:
            logger.info(f"\n⚠️  Markets skipped (not in MARKET_TO_COLUMN):")
            for market, count in sorted(skipped_markets.items(), key=lambda x: x[1], reverse=True)[:10]:
                logger.info(f"  - '{market}': {count} lines")
        
        # Group by market for summary (parsed lines)
        by_market = defaultdict(int)
        for line in parsed_lines:
            by_market[line["market"]] += 1
        
        if by_market:
            logger.info("\n✅ Successfully matched markets:")
            for market, count in sorted(by_market.items()):
                logger.info(f"  - {market}: {count}")
        
        return parsed_lines
    
    except Exception as exc:
        logger.error(f"Failed to fetch Redis data: {exc}")
        raise


def match_odds_player_to_nba(
    sb_client: Client, 
    odds_player_id: str,
    player_name: str
) -> Optional[Dict[str, Any]]:
    """
    Match OddsBlaze player_id to nba_players_hr record.
    
    Args:
        sb_client: Supabase client
        odds_player_id: OddsBlaze player ID (UUID)
        player_name: Player name for fallback matching
    
    Returns:
        Player record from nba_players_hr or None
    """
    try:
        # First try: exact match on odds_player_id
        response = sb_client.table("nba_players_hr") \
            .select("*") \
            .eq("odds_player_id", odds_player_id) \
            .limit(1) \
            .execute()
        
        if response.data:
            return response.data[0]
        
        # Fallback: fuzzy match on name (basic)
        # TODO: Implement better fuzzy matching if needed
        response = sb_client.table("nba_players_hr") \
            .select("*") \
            .ilike("name", f"%{player_name}%") \
            .limit(1) \
            .execute()
        
        if response.data:
            logger.warning(f"Matched '{player_name}' by name instead of odds_player_id")
            return response.data[0]
        
        return None
    
    except Exception as exc:
        logger.error(f"Error matching player {player_name}: {exc}")
        return None


def fetch_player_box_scores(
    sb_client: Client,
    player_id: int,
    season: str = "2025-26",
    limit: int = 100
) -> pd.DataFrame:
    """
    Fetch historical box scores for a player.
    
    Excludes preseason games - only includes Regular Season, Playoffs, Play-In, etc.
    
    Args:
        sb_client: Supabase client
        player_id: NBA player ID
        season: Season filter
        limit: Max number of games to fetch
    
    Returns:
        DataFrame with box scores sorted by date (most recent first)
    """
    try:
        response = sb_client.table("nba_player_box_scores") \
            .select("*") \
            .eq("player_id", player_id) \
            .eq("season", season) \
            .neq("season_type", "Preseason") \
            .order("game_date", desc=True) \
            .limit(limit) \
            .execute()
        
        if not response.data:
            return pd.DataFrame()
        
        df = pd.DataFrame(response.data)
        
        # Calculate combo stats if needed (using "pts" not "points")
        if "pts" in df.columns and "reb" in df.columns and "ast" in df.columns:
            df["pra"] = df["pts"] + df["reb"] + df["ast"]
            df["pr"] = df["pts"] + df["reb"]
            df["pa"] = df["pts"] + df["ast"]
            df["ra"] = df["reb"] + df["ast"]
        
        if "blk" in df.columns and "stl" in df.columns:
            df["bs"] = df["blk"] + df["stl"]
        
        return df
    
    except Exception as exc:
        logger.error(f"Error fetching box scores for player {player_id}: {exc}")
        return pd.DataFrame()


def check_back_to_back(
    sb_client: Client,
    player_id: int,
    upcoming_game_date: str
) -> bool:
    """
    Check if player is on a back-to-back (played the day before).
    
    Args:
        sb_client: Supabase client
        player_id: NBA player ID
        upcoming_game_date: Date of upcoming game (YYYY-MM-DD)
    
    Returns:
        True if player played yesterday, False otherwise
    """
    try:
        # Calculate yesterday's date
        from datetime import datetime, timedelta
        game_date = datetime.fromisoformat(upcoming_game_date).date()
        yesterday = (game_date - timedelta(days=1)).isoformat()
        
        # Check if player has a box score from yesterday
        response = sb_client.table("nba_player_box_scores") \
            .select("game_id") \
            .eq("player_id", player_id) \
            .eq("game_date", yesterday) \
            .limit(1) \
            .execute()
        
        return len(response.data) > 0
    
    except Exception as exc:
        logger.warning(f"Error checking back-to-back for player {player_id}: {exc}")
        return False


def fetch_upcoming_game_info(
    sb_client: Client,
    player_id: int,
    team_id: int
) -> Optional[Dict[str, Any]]:
    """
    Fetch the next upcoming game for a player's team.
    
    Args:
        sb_client: Supabase client
        player_id: NBA player ID
        team_id: Team ID
    
    Returns:
        Game info dict or None
    """
    try:
        today = datetime.now(timezone.utc).date().isoformat()
        
        # Find next game for this team (home or away)
        response = sb_client.table("nba_games_hr") \
            .select("*") \
            .gte("game_date", today) \
            .or_(f"home_team_id.eq.{team_id},away_team_id.eq.{team_id}") \
            .order("game_date", desc=False) \
            .limit(1) \
            .execute()
        
        if not response.data:
            return None
        
        game = response.data[0]
        
        # Determine opponent
        is_home = game["home_team_id"] == team_id
        opponent_id = game["away_team_id"] if is_home else game["home_team_id"]
        opponent_name = game["away_team_name"] if is_home else game["home_team_name"]
        opponent_abbr = game.get("away_team_tricode") if is_home else game.get("home_team_tricode")
        
        return {
            "game_id": game["game_id"],
            "game_date": game["game_date"],
            "opponent_team_id": opponent_id,
            "opponent_team_name": opponent_name,
            "opponent_team_abbr": opponent_abbr,
            "is_home": is_home,
            "home_away": "H" if is_home else "A",
            "spread": game.get("home_spread") if is_home else game.get("away_spread"),
            "total": game.get("total_points"),
            "national_broadcast": game.get("national_broadcast"),
            "is_primetime": game.get("is_primetime", False),
        }
    
    except Exception as exc:
        logger.error(f"Error fetching upcoming game for team {team_id}: {exc}")
        return None


# ============================================================
# HIT RATE CALCULATION
# ============================================================

def calculate_hit_rates(
    box_scores: pd.DataFrame,
    stat_column: str,
    line: float,
    windows: List[int] = [5, 10, 20]
) -> Dict[str, Any]:
    """
    Calculate hit rates for Over bets across different game windows.
    
    Args:
        box_scores: DataFrame with player's historical games (sorted desc by date)
        stat_column: Column name to analyze (e.g., 'points', 'reb')
        line: The betting line to compare against
        windows: List of game windows to calculate (e.g., [5, 10, 20])
    
    Returns:
        Dict with hit_rate percentages and averages for each window + season
    """
    if box_scores.empty or stat_column not in box_scores.columns:
        return {
            f"last_{w}_pct": None for w in windows
        } | {
            f"last_{w}_avg": None for w in windows
        } | {
            "season_pct": None,
            "season_avg": None,
            "hit_streak": 0,
            "total_games": 0,
        }
    
    # Remove NaN values
    valid_scores = box_scores[stat_column].dropna()
    
    if valid_scores.empty:
        return {
            f"last_{w}_pct": None for w in windows
        } | {
            f"last_{w}_avg": None for w in windows
        } | {
            "season_pct": None,
            "season_avg": None,
            "hit_streak": 0,
            "total_games": 0,
        }
    
    # Calculate hits (where actual > line for Over)
    hits = (valid_scores > line).astype(int)
    
    results = {}
    
    # Calculate for each window
    for window in windows:
        window_data = valid_scores.head(window)
        window_hits = hits.head(window)
        
        if len(window_data) > 0:
            results[f"last_{window}_pct"] = round((window_hits.sum() / len(window_hits)) * 100, 1)
            results[f"last_{window}_avg"] = round(window_data.mean(), 2)
        else:
            results[f"last_{window}_pct"] = None
            results[f"last_{window}_avg"] = None
    
    # Season totals
    results["season_pct"] = round((hits.sum() / len(hits)) * 100, 1) if len(hits) > 0 else None
    results["season_avg"] = round(valid_scores.mean(), 2) if len(valid_scores) > 0 else None
    results["total_games"] = len(valid_scores)
    
    # Calculate hit streak (consecutive games where actual > line, starting from most recent)
    streak = 0
    for hit in hits:
        if hit == 1:
            streak += 1
        else:
            break
    results["hit_streak"] = streak
    
    return results


def get_player_season_avg(
    sb_client: Client,
    player_id: int,
    season: str = "2025-26",
    stat: str = "pts"  # Can be single stat or combo market name
) -> Optional[float]:
    """
    Calculate a player's season average for a stat or combo market.
    
    Excludes preseason games - only includes Regular Season, Playoffs, Play-In, etc.
    
    Handles both single stats (pts, reb, ast) and combo markets (PRA, PR, PA, RA, BS).
    
    Args:
        sb_client: Supabase client
        player_id: NBA player ID
        season: Season to query
        stat: Stat column or market name (e.g., 'pts', 'reb', 'player_points_rebounds_assists')
    
    Returns:
        Average value or None
    """
    try:
        # Map combo markets to the stats they need
        combo_market_stats = {
            "player_points_rebounds_assists": ["pts", "reb", "ast"],
            "player_points_rebounds": ["pts", "reb"],
            "player_points_assists": ["pts", "ast"],
            "player_rebounds_assists": ["reb", "ast"],
            "player_blocks_steals": ["blk", "stl"],
        }
        
        # Check if this is a combo market
        if stat in combo_market_stats:
            stats_needed = combo_market_stats[stat]
            
            # Fetch all required columns
            response = sb_client.table("nba_player_box_scores") \
                .select(",".join(stats_needed)) \
                .eq("player_id", player_id) \
                .eq("season", season) \
                .neq("season_type", "Preseason") \
                .execute()
            
            if not response.data:
                return None
            
            # Calculate sum for each game, then average
            game_totals = []
            for row in response.data:
                # Sum the stats for this game
                game_total = sum(row.get(s, 0) or 0 for s in stats_needed)
                if game_total > 0 or all(row.get(s) is not None for s in stats_needed):
                    game_totals.append(game_total)
            
            if not game_totals:
                return None
            
            return round(sum(game_totals) / len(game_totals), 1)
        
        # Single stat (original logic)
        else:
            response = sb_client.table("nba_player_box_scores") \
                .select(stat) \
                .eq("player_id", player_id) \
                .eq("season", season) \
                .neq("season_type", "Preseason") \
                .execute()
            
            if not response.data:
                return None
            
            values = [row[stat] for row in response.data if row.get(stat) is not None]
            
            if not values:
                return None
            
            return round(sum(values) / len(values), 1)
    
    except Exception as exc:
        logger.debug(f"Could not calculate season avg for player {player_id}, stat {stat}: {exc}")
        return None


def get_teammates_out(
    sb_client: Client,
    game_id: str,
    team_id: int,
    player_id: int,
    season: str = "2025-26",
    market: str = "player_points"
) -> List[Dict[str, Any]]:
    """
    Get list of teammates who were out for a specific game.
    
    Returns each teammate's season average for the relevant stat based on market.
    For combo markets (PRA, PR, PA, RA, BS), calculates the combined average.
    
    Args:
        sb_client: Supabase client
        game_id: Game ID
        team_id: Player's team ID
        player_id: Player ID (to exclude from results)
        season: Season for calculating averages
        market: Market to get averages for (e.g., 'player_points', 'player_points_rebounds_assists')
    
    Returns:
        List of teammates out with their season averages for this market
    """
    try:
        # Get all players out for this game on this team
        response = sb_client.table("game_players_out") \
            .select("player_id") \
            .eq("game_id", game_id) \
            .eq("team_id", team_id) \
            .neq("player_id", player_id) \
            .execute()
        
        if not response.data:
            return []
        
        teammate_ids = [p["player_id"] for p in response.data]
        
        if not teammate_ids:
            return []
        
        # Get player names from nba_players_hr
        players_response = sb_client.table("nba_players_hr") \
            .select("nba_player_id,name") \
            .in_("nba_player_id", teammate_ids) \
            .execute()
        
        if not players_response.data:
            return []
        
        # Get season averages for each teammate
        # Pass the market name (handles both single stats and combos)
        teammates = []
        for player in players_response.data:
            pid = player["nba_player_id"]
            
            # For combo markets, pass the market name (e.g., 'player_points_rebounds_assists')
            # For single markets, pass the stat column (e.g., 'pts')
            if market in COMBO_STATS:
                avg = get_player_season_avg(sb_client, pid, season, market)
            else:
                stat_column = MARKET_TO_COLUMN.get(market, "pts")
                avg = get_player_season_avg(sb_client, pid, season, stat_column)
            
            teammates.append({
                "player_id": pid,
                "name": player["name"],
                "avg": avg,
            })
        
        return teammates
    
    except Exception as exc:
        logger.warning(f"Could not fetch teammates out for game {game_id}: {exc}")
        return []


def get_game_result_and_margin(
    sb_client: Client,
    game_id: str,
    team_id: int
) -> Tuple[Optional[str], Optional[int]]:
    """
    Get game result (W/L) and margin for a team.
    
    Args:
        sb_client: Supabase client
        game_id: Game ID
        team_id: Team ID
    
    Returns:
        Tuple of (win_loss, margin) or (None, None)
    """
    try:
        response = sb_client.table("nba_games_hr") \
            .select("home_team_id,away_team_id,home_team_score,away_team_score") \
            .eq("game_id", game_id) \
            .limit(1) \
            .execute()
        
        if not response.data:
            return None, None
        
        game = response.data[0]
        home_score = game.get("home_team_score")
        away_score = game.get("away_team_score")
        
        if home_score is None or away_score is None:
            return None, None
        
        is_home = game["home_team_id"] == team_id
        team_score = home_score if is_home else away_score
        opp_score = away_score if is_home else home_score
        
        margin = team_score - opp_score
        win_loss = "W" if margin > 0 else "L"
        
        return win_loss, margin
    
    except Exception as exc:
        logger.warning(f"Could not fetch game result for {game_id}: {exc}")
        return None, None


def build_game_logs_json(
    sb_client: Client,
    box_scores: pd.DataFrame,
    market: str,
    stat_column: str,
    player_id: int,
    limit: int = 10
) -> List[Dict[str, Any]]:
    """
    Build a JSON array of recent game logs with market-specific stats.
    
    All markets include:
    - Basic game info (date, opponent, home/away)
    - Market stat value
    - Minutes played
    - Teammates out (with their avg for THIS market)
    - Win/loss and margin
    
    Market-specific supporting stats:
    - player_points: shooting stats (fgm, fga, fg3m, fg3a, ftm, fta, usage)
    - player_rebounds: rebounding stats (oreb, dreb, potential rebounds)
    - player_assists: passing stats (ast, turnovers, usage)
    - etc.
    
    Args:
        sb_client: Supabase client
        box_scores: DataFrame with player's box scores
        market: Market name (e.g., 'player_points')
        stat_column: The stat column to include
        player_id: Player ID
        limit: Max number of games to include
    
    Returns:
        List of game log dicts (most recent first)
    """
    if box_scores.empty:
        return []
    
    logs = []
    
    for _, row in box_scores.head(limit).iterrows():
        game_id = str(row.get("game_id", ""))
        team_id = row.get("team_id")
        season = row.get("season", "2025-26")
        
        # Get minutes (handle both 'minutes' and 'min' column names)
        minutes_val = row.get("minutes") if pd.notna(row.get("minutes")) else row.get("min")
        minutes_str = str(minutes_val) if pd.notna(minutes_val) else None
        
        # Base data for all markets
        base_log = {
            "game_id": str(game_id) if game_id else None,
            "date": str(row.get("game_date", "")) if pd.notna(row.get("game_date")) else None,
            "opponent_team_id": int(row.get("opponent_team_id")) if pd.notna(row.get("opponent_team_id")) else None,
            "home_away": str(row.get("home_away", "")) if pd.notna(row.get("home_away")) else None,
            "market_stat": float(row.get(stat_column)) if pd.notna(row.get(stat_column)) else None,
            "minutes": minutes_str,
        }
        
        # Get game result and margin (for all markets)
        win_loss = None
        margin = None
        try:
            win_loss, margin = get_game_result_and_margin(sb_client, game_id, team_id)
        except Exception as e:
            logger.debug(f"Could not fetch game result for {game_id}: {e}")
        
        # Get teammates out with market-specific averages (for all markets)
        teammates_out = []
        try:
            teammates_out = get_teammates_out(sb_client, game_id, team_id, player_id, season, market)
        except Exception as e:
            logger.debug(f"Could not fetch teammates out for game {game_id}: {e}")
        
        # Build market-specific supporting stats
        supporting_stats = {}
        
        if market == "player_points":
            # Points: shooting stats
            try:
                supporting_stats = {
                    "fgm": int(row.get("fgm")) if pd.notna(row.get("fgm")) else None,
                    "fga": int(row.get("fga")) if pd.notna(row.get("fga")) else None,
                    "fg3m": int(row.get("fg3m")) if pd.notna(row.get("fg3m")) else None,
                    "fg3a": int(row.get("fg3a")) if pd.notna(row.get("fg3a")) else None,
                    "ftm": int(row.get("ftm")) if pd.notna(row.get("ftm")) else None,
                    "fta": int(row.get("fta")) if pd.notna(row.get("fta")) else None,
                    "usage": round(float(row.get("usage_pct")), 1) if pd.notna(row.get("usage_pct")) else None,
                }
            except Exception as e:
                logger.debug(f"Error building shooting stats for game {game_id}: {e}")
        
        elif market == "player_rebounds":
            # Rebounds: rebounding stats
            try:
                supporting_stats = {
                    "oreb": int(row.get("oreb")) if pd.notna(row.get("oreb")) else None,
                    "dreb": int(row.get("dreb")) if pd.notna(row.get("dreb")) else None,
                    "reb": int(row.get("reb")) if pd.notna(row.get("reb")) else None,
                    "potential_reb": int(row.get("potential_reb")) if pd.notna(row.get("potential_reb")) else None,
                    "potential_def_reb": int(row.get("potential_def_reb")) if pd.notna(row.get("potential_def_reb")) else None,
                    "potential_off_reb": int(row.get("potential_off_reb")) if pd.notna(row.get("potential_off_reb")) else None,
                }
            except Exception as e:
                logger.debug(f"Error building rebounding stats for game {game_id}: {e}")
        
        elif market == "player_assists":
            # Assists: passing stats
            try:
                supporting_stats = {
                    "ast": int(row.get("ast")) if pd.notna(row.get("ast")) else None,
                    "passes": int(row.get("passes")) if pd.notna(row.get("passes")) else None,
                    "potential_assists": int(row.get("potential_assists")) if pd.notna(row.get("potential_assists")) else None,
                    "tov": int(row.get("tov")) if pd.notna(row.get("tov")) else None,
                }
            except Exception as e:
                logger.debug(f"Error building passing stats for game {game_id}: {e}")
        
        elif market == "player_threes_made":
            # Threes: 3-point shooting stats
            try:
                supporting_stats = {
                    "fg3m": int(row.get("fg3m")) if pd.notna(row.get("fg3m")) else None,
                    "fg3a": int(row.get("fg3a")) if pd.notna(row.get("fg3a")) else None,
                    "fg3_pct": round(float(row.get("fg3_pct")) * 100, 1) if pd.notna(row.get("fg3_pct")) else None,
                }
            except Exception as e:
                logger.debug(f"Error building 3pt stats for game {game_id}: {e}")
        
        elif market in ["player_blocks", "player_steals"]:
            # Defensive stats
            try:
                supporting_stats = {
                    "blk": int(row.get("blk")) if pd.notna(row.get("blk")) else None,
                    "stl": int(row.get("stl")) if pd.notna(row.get("stl")) else None,
                }
            except Exception as e:
                logger.debug(f"Error building defensive stats for game {game_id}: {e}")
        
        elif market == "player_points_rebounds_assists":
            # PRA: Show all three stats + shooting
            try:
                supporting_stats = {
                    "pts": int(row.get("pts")) if pd.notna(row.get("pts")) else None,
                    "reb": int(row.get("reb")) if pd.notna(row.get("reb")) else None,
                    "ast": int(row.get("ast")) if pd.notna(row.get("ast")) else None,
                    "fgm": int(row.get("fgm")) if pd.notna(row.get("fgm")) else None,
                    "fga": int(row.get("fga")) if pd.notna(row.get("fga")) else None,
                    "oreb": int(row.get("oreb")) if pd.notna(row.get("oreb")) else None,
                    "dreb": int(row.get("dreb")) if pd.notna(row.get("dreb")) else None,
                }
            except Exception as e:
                logger.debug(f"Error building PRA stats for game {game_id}: {e}")
        
        elif market == "player_points_rebounds":
            # PR: Show points + rebounds + shooting
            try:
                supporting_stats = {
                    "pts": int(row.get("pts")) if pd.notna(row.get("pts")) else None,
                    "reb": int(row.get("reb")) if pd.notna(row.get("reb")) else None,
                    "fgm": int(row.get("fgm")) if pd.notna(row.get("fgm")) else None,
                    "fga": int(row.get("fga")) if pd.notna(row.get("fga")) else None,
                    "oreb": int(row.get("oreb")) if pd.notna(row.get("oreb")) else None,
                    "dreb": int(row.get("dreb")) if pd.notna(row.get("dreb")) else None,
                }
            except Exception as e:
                logger.debug(f"Error building PR stats for game {game_id}: {e}")
        
        elif market == "player_points_assists":
            # PA: Show points + assists + shooting
            try:
                supporting_stats = {
                    "pts": int(row.get("pts")) if pd.notna(row.get("pts")) else None,
                    "ast": int(row.get("ast")) if pd.notna(row.get("ast")) else None,
                    "fgm": int(row.get("fgm")) if pd.notna(row.get("fgm")) else None,
                    "fga": int(row.get("fga")) if pd.notna(row.get("fga")) else None,
                    "passes": int(row.get("passes")) if pd.notna(row.get("passes")) else None,
                }
            except Exception as e:
                logger.debug(f"Error building PA stats for game {game_id}: {e}")
        
        elif market == "player_rebounds_assists":
            # RA: Show rebounds + assists
            try:
                supporting_stats = {
                    "reb": int(row.get("reb")) if pd.notna(row.get("reb")) else None,
                    "ast": int(row.get("ast")) if pd.notna(row.get("ast")) else None,
                    "oreb": int(row.get("oreb")) if pd.notna(row.get("oreb")) else None,
                    "dreb": int(row.get("dreb")) if pd.notna(row.get("dreb")) else None,
                    "passes": int(row.get("passes")) if pd.notna(row.get("passes")) else None,
                }
            except Exception as e:
                logger.debug(f"Error building RA stats for game {game_id}: {e}")
        
        elif market == "player_blocks_steals":
            # BS: Show blocks + steals
            try:
                supporting_stats = {
                    "blk": int(row.get("blk")) if pd.notna(row.get("blk")) else None,
                    "stl": int(row.get("stl")) if pd.notna(row.get("stl")) else None,
                }
            except Exception as e:
                logger.debug(f"Error building BS stats for game {game_id}: {e}")
        
        # Build complete log entry (same structure for all markets now)
        complete_log = base_log | {
            "supporting_stats": supporting_stats if supporting_stats else {},
            "teammates_out": teammates_out if teammates_out else [],
            "win_loss": win_loss,
            "margin": f"+{margin}" if margin and margin > 0 else str(margin) if margin is not None else None,
        }
        logs.append(complete_log)
    
    return logs


# ============================================================
# DATABASE OPERATIONS
# ============================================================

def upsert_hit_rate_profile(
    sb_client: Client,
    profile: Dict[str, Any],
    dry_run: bool = False
) -> bool:
    """
    Upsert a hit rate profile to the database.
    
    Args:
        sb_client: Supabase client
        profile: Hit rate profile data
        dry_run: If True, just log without inserting
    
    Returns:
        True if successful
    """
    if dry_run:
        logger.info(f"[DRY RUN] Would upsert profile: {profile['player_id']} - {profile['market']} - Line: {profile['line']}")
        return True
    
    try:
        sb_client.table("nba_hit_rate_profiles") \
            .upsert(profile, on_conflict="player_id,market,game_id") \
            .execute()
        return True
    except APIError as exc:
        logger.error(f"Failed to upsert profile for player {profile['player_id']}: {exc}")
        return False


# ============================================================
# MAIN CALCULATION LOGIC
# ============================================================

def calculate_all_hit_rates(
    redis_client: redis.Redis,
    sb_client: Client,
    market_filter: Optional[str] = None,
    dry_run: bool = False
) -> Dict[str, int]:
    """
    Main function to calculate and store hit rates for all players with odds.
    
    Args:
        redis_client: Redis connection
        sb_client: Supabase client
        market_filter: Optional market to filter (e.g., 'player_points')
        dry_run: If True, don't write to database
    
    Returns:
        Summary stats
    """
    logger.info("=" * 70)
    logger.info("NBA HIT RATE CALCULATION")
    logger.info("=" * 70)
    
    # Step 1: Fetch primary lines from Redis
    odds_lines = fetch_primary_lines_from_redis(redis_client, market_filter)
    
    if not odds_lines:
        logger.warning("No odds lines found in Redis")
        return {"processed": 0, "success": 0, "failed": 0, "skipped": 0}
    
    # Step 2: Process each line
    stats = {
        "processed": 0,
        "success": 0,
        "failed": 0,
        "skipped": 0,
        "no_player_match": 0,
        "no_box_scores": 0,
    }
    
    for i, odds_line in enumerate(odds_lines, 1):
        stats["processed"] += 1
        
        market = odds_line["market"]
        line = odds_line["line"]
        player_name = odds_line["player_name"]
        odds_player_id = odds_line["odds_player_id"]
        odds_selection_id = odds_line.get("stable_key")  # Stable key for hitrate lookup (never changes when lines move)
        event_id = odds_line.get("event_id")  # Event ID for fetching game totals/spreads
        over_price = odds_line.get("over_price")
        under_price = odds_line.get("under_price")
        book_count = odds_line.get("book_count", 1)
        line_quality = odds_line.get("line_quality", "unknown")
        
        # Convert both odds to decimal for sorting/filtering
        over_price_decimal, under_price_decimal = convert_both_odds_to_decimal(over_price, under_price)
        
        logger.info(f"[{i}/{len(odds_lines)}] Processing: {player_name} - {market} ({line}) [Quality: {line_quality}, Books: {book_count}, Odds: {over_price}/{under_price}]")
        
        # Match to NBA player
        nba_player = match_odds_player_to_nba(sb_client, odds_player_id, player_name)
        
        if not nba_player:
            logger.warning(f"⚠️  No NBA player match for '{player_name}' (odds_id: {odds_player_id})")
            stats["no_player_match"] += 1
            stats["skipped"] += 1
            continue
        
        player_id = nba_player["nba_player_id"]
        team_id = nba_player.get("team_id")
        
        # Fetch box scores
        box_scores = fetch_player_box_scores(sb_client, player_id)
        
        if box_scores.empty:
            logger.warning(f"⚠️  No box scores found for {player_name} (player_id: {player_id})")
            stats["no_box_scores"] += 1
            stats["skipped"] += 1
            continue
        
        logger.debug(f"  → Found {len(box_scores)} games for {player_name}")
        
        # Get the stat column
        stat_column = MARKET_TO_COLUMN.get(market)
        if not stat_column:
            logger.warning(f"⚠️  Unknown market: {market}")
            stats["skipped"] += 1
            continue
        
        # Check if stat column exists in box scores
        if stat_column not in box_scores.columns and market not in COMBO_STATS:
            logger.warning(f"⚠️  Column '{stat_column}' not found in box scores for {player_name} (market: {market})")
            logger.debug(f"  → Available columns: {', '.join(box_scores.columns[:20])}")  # Show first 20 columns
            stats["skipped"] += 1
            continue
        
        logger.debug(f"  → Stat column: {stat_column}, Line: {line}, Games: {len(box_scores)}")
        
        # Calculate hit rates
        hit_rates = calculate_hit_rates(box_scores, stat_column, line, windows=[5, 10, 20])
        
        # Get upcoming game info
        game_info = fetch_upcoming_game_info(sb_client, player_id, team_id) if team_id else None
        
        # Check if player is on a back-to-back
        is_back_to_back = False
        if game_info and game_info.get("game_date"):
            is_back_to_back = check_back_to_back(sb_client, player_id, game_info["game_date"])
        
        # Build game logs (enhanced for player_points, simple for others)
        game_logs = []
        try:
            game_logs = build_game_logs_json(sb_client, box_scores, market, stat_column, player_id, limit=20)
            logger.debug(f"  → Built {len(game_logs)} game log entries")
        except Exception as e:
            logger.warning(f"⚠️  Failed to build game logs for {player_name}: {e}")
            game_logs = []
        
        # Build profile record
        profile = {
            "player_id": player_id,
            "team_id": team_id,
            "market": market,
            "line": line,
            "event_id": event_id,  # Event ID for fetching game totals/spreads from Redis
            "odds_selection_id": odds_selection_id,  # Stable key for hitrate lookup (props:nba:hitrate)
            "over_price": over_price,
            "under_price": under_price,
            "over_price_decimal": over_price_decimal,
            "under_price_decimal": under_price_decimal,
            "book_count": book_count,
            "line_quality": line_quality,
            "opponent_team_id": game_info.get("opponent_team_id") if game_info else None,
            "game_id": game_info.get("game_id") if game_info else None,
            "game_date": game_info.get("game_date") if game_info else None,
            "home_away": game_info.get("home_away") if game_info else None,
            "is_back_to_back": is_back_to_back,
            "national_broadcast": game_info.get("national_broadcast") if game_info else None,
            "is_primetime": game_info.get("is_primetime", False) if game_info else False,
            "last_5_pct": hit_rates.get("last_5_pct"),
            "last_10_pct": hit_rates.get("last_10_pct"),
            "last_20_pct": hit_rates.get("last_20_pct"),
            "season_pct": hit_rates.get("season_pct"),
            "hit_streak": hit_rates.get("hit_streak", 0),
            "last_5_avg": hit_rates.get("last_5_avg"),
            "last_10_avg": hit_rates.get("last_10_avg"),
            "last_20_avg": hit_rates.get("last_20_avg"),
            "season_avg": hit_rates.get("season_avg"),
            "spread": game_info.get("spread") if game_info else None,
            "total": game_info.get("total") if game_info else None,
            "injury_status": nba_player.get("injury_status"),
            "injury_notes": nba_player.get("injury_notes"),
            "team_name": nba_player.get("odds_team_name"),  # Use odds team name if available
            "team_abbr": nba_player.get("odds_team_abbr"),  # Use odds team abbr if available
            "opponent_team_name": game_info.get("opponent_team_name") if game_info else None,
            "opponent_team_abbr": game_info.get("opponent_team_abbr") if game_info else None,
            "position": nba_player.get("position"),
            "jersey_number": nba_player.get("jersey_number"),
            "game_logs": game_logs if game_logs else None,  # Supabase handles JSON conversion for jsonb columns
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        
        # Upsert to database
        if upsert_hit_rate_profile(sb_client, profile, dry_run):
            stats["success"] += 1
            
            # Log with context based on data quality
            total_games = hit_rates.get("total_games", 0)
            if total_games == 0:
                logger.warning(
                    f"⚠️  {player_name}: No valid games for {stat_column} (might not have played or stat not tracked)"
                )
            elif total_games < 5:
                logger.info(
                    f"📊 {player_name}: Only {total_games} games - "
                    f"Season={hit_rates.get('season_pct')}% (Avg: {hit_rates.get('season_avg')})"
                )
            else:
                logger.info(
                    f"✅ {player_name}: L5={hit_rates.get('last_5_pct')}% "
                    f"L10={hit_rates.get('last_10_pct')}% "
                    f"Season={hit_rates.get('season_pct')}% "
                    f"(Avg: {hit_rates.get('season_avg')}, {total_games} games)"
                )
        else:
            stats["failed"] += 1
    
    # Summary
    logger.info("=" * 70)
    logger.info("HIT RATE CALCULATION SUMMARY")
    logger.info("=" * 70)
    logger.info(f"Total Lines Processed: {stats['processed']}")
    logger.info(f"  ✅ Success: {stats['success']}")
    logger.info(f"  ❌ Failed: {stats['failed']}")
    logger.info(f"  ⏭️  Skipped: {stats['skipped']}")
    logger.info(f"     - No player match: {stats['no_player_match']}")
    logger.info(f"     - No box scores: {stats['no_box_scores']}")
    logger.info("=" * 70)
    
    return stats


# ============================================================
# CLI
# ============================================================

def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="Calculate NBA player prop hit rates from Redis odds + Supabase box scores"
    )
    parser.add_argument(
        "--market",
        help="Filter by specific market (e.g., player_points, player_rebounds)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview calculations without writing to database",
    )
    return parser.parse_args()


def main() -> None:
    """Main entry point."""
    args = parse_args()
    
    logger.info("=" * 70)
    logger.info("NBA Hit Rate Profile Calculator")
    logger.info("=" * 70)
    logger.info(f"Mode: {'DRY RUN' if args.dry_run else 'LIVE UPDATE'}")
    logger.info(f"Market Filter: {args.market or 'ALL'}")
    logger.info(f"Time: {datetime.now(timezone.utc).isoformat()}")
    logger.info("=" * 70)
    
    # Initialize clients
    redis_client = get_redis_client()
    sb_client = supabase_client()
    
    # Calculate hit rates
    stats = calculate_all_hit_rates(
        redis_client,
        sb_client,
        market_filter=args.market,
        dry_run=args.dry_run
    )
    
    # Final summary
    logger.info("\n" + "=" * 70)
    if args.dry_run:
        logger.info("✅ Dry run completed - no changes made")
    else:
        logger.info(f"✅ Calculation completed - {stats['success']} profiles updated")
    logger.info("=" * 70)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.warning("\n⚠️  Calculation interrupted by user")
        sys.exit(1)
    except Exception as exc:
        logger.exception(f"❌ Calculation failed: {exc}")
        sys.exit(1)

