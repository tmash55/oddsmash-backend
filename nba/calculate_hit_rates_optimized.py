#!/usr/bin/env python3
"""
NBA Hit Rate Profile Calculator - OPTIMIZED VERSION

Features:
- Hit rate percentages (last 5, 10, 20 games, season)
- H2H (head-to-head) hit rates vs upcoming opponent
- Game logs with teammates out and supporting stats
- Line quality assessment (sharp/soft/trap)
- Back-to-back detection
- Closing lines capture to staging table

Performance improvements:
1. Pre-load all NBA players into memory (eliminates per-player lookups)
2. Batch fetch box scores for all players at once
3. Cache game results and teammates out (massive reduction in queries)
4. Batch upserts instead of individual writes
5. Skip expensive game log enrichment for non-essential markets (optional)

Usage:
    python calculate_hit_rates_optimized.py              # Calculate for all
    python calculate_hit_rates_optimized.py --dry-run    # Preview
    python calculate_hit_rates_optimized.py --fast       # Skip detailed game logs
"""

import os
import sys
import json
import argparse
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime, timedelta, timezone
from collections import defaultdict
from functools import lru_cache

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

# DEPRECATED: Old hitrate key - no longer written by SSE consumer
# Kept for reference only, use primaryline:* keys instead
REDIS_KEY_HITRATE = "hitrate:nba:v2"

# Database table for hit rate profiles
# Change to "nba_hit_rate_profiles" to revert to the old table
HITRATE_PROFILES_TABLE = "nba_hit_rate_profiles_v2"

# =============================================================================
# NEW: Props Discovery Index Keys
# =============================================================================
# Primary line pointer per player/market (canonical line for hit rates)
# primaryline:nba:{event_id}:{market}:{player_id} → JSON {sel_key, line, source_book, ...}
PRIMARYLINE_PREFIX = "primaryline:nba"

# Best odds snapshot per selection
# bestodds:nba:{event_id}:{market}:{sel_key} → JSON {best_book, best_price, ...}
BESTODDS_PREFIX = "bestodds:nba"

# Active events SET (for efficient filtering)
ACTIVE_EVENTS_KEY = "active_events:nba"

# =============================================================================
# Edge Calculation Filters (match SSE consumer)
# =============================================================================
# Books to EXCLUDE from best odds / edge calculations
EXCLUDED_BOOKS_FOR_EDGE = {
    "polymarket",
    "kalshi",
    "predictit",
}

# Odds thresholds - exclude extreme odds from best price calculations
MAX_NEGATIVE_ODDS = -500  # Exclude odds more negative than this (e.g., -9900)
MAX_POSITIVE_ODDS = 500   # Exclude odds more positive than this (e.g., +9900)

# Stricter thresholds for selecting a "main" line (avoid extreme alternates)
LINE_SELECTION_MAX_NEGATIVE_ODDS = -300
LINE_SELECTION_MAX_POSITIVE_ODDS = 300


def is_valid_odds_for_edge(price: int, book: str) -> bool:
    """
    Check if odds should be included in edge/best price calculations.
    Returns False for prediction markets and extreme odds.
    """
    # Exclude specific books
    if book and book.lower() in EXCLUDED_BOOKS_FOR_EDGE:
        return False
    
    # Exclude extreme odds
    if price is not None and (price < MAX_NEGATIVE_ODDS or price > MAX_POSITIVE_ODDS):
        return False
    
    return True


def is_valid_odds_for_line_selection(price: int, book: str) -> bool:
    """
    Stricter filter for selecting a primary line.
    Excludes prediction markets and extreme alternates.
    """
    if book and book.lower() in EXCLUDED_BOOKS_FOR_EDGE:
        return False
    if price is None or price < LINE_SELECTION_MAX_NEGATIVE_ODDS or price > LINE_SELECTION_MAX_POSITIVE_ODDS:
        return False
    return True


def build_stable_key(eid: str, ent: str, mkt: str) -> str:
    """
    Build a stable key for hit rate lookups (no line included).
    This key never changes when lines move.
    Must match the function in ingestor_nba_oddsblaze_v2.py
    """
    import hashlib
    raw = f"{eid}|{ent}|{mkt}"
    return hashlib.sha1(raw.encode()).hexdigest()


# ============================================================
# LINE SELECTION - BALANCED ODDS APPROACH
# ============================================================

def parse_american_odds_for_balance(odds_str) -> Optional[float]:
    """Parse American odds string to numeric value for balance calculation."""
    if odds_str is None:
        return None
    try:
        # Handle string or int
        odds_str = str(odds_str).replace("+", "")
        return float(odds_str)
    except (ValueError, TypeError):
        return None


def select_best_balanced_line(
    hitrate_data: dict,
    last_known_line: Optional[float] = None,
    stable_key: str = ""
) -> tuple[Optional[float], str]:
    """
    Select the best line based on odds balance (closest to -110 on both sides).
    
    This approach finds the line with the most balanced odds, which typically
    indicates the "true" or "main" line that sportsbooks are most confident in.
    
    A line with -110/-110 odds has a balance score of 0 (perfect).
    A line with -150/+130 odds has a balance score of |(-150) - (-110)| + |(+130) - (-110)| = 40 + 240 = 280
    
    Priority:
    1. Line with best balance (closest to -110/-110)
    2. Last known line from previous calculation
    3. First available line
    
    Args:
        hitrate_data: Hitrate record from Redis (contains lines array)
        last_known_line: Last line used in previous hit rate calculation
        stable_key: Stable key for logging
    
    Returns:
        Tuple of (selected line value, source description)
    """
    lines_array = hitrate_data.get("lines", [])
    
    if not lines_array:
        # No lines available, use last known
        if last_known_line is not None:
            return last_known_line, "last_known"
        return None, "none"
    
    # Find line with best balance (closest to -110 on both sides)
    best_line = None
    best_balance_score = float('inf')
    best_source = "balanced"
    
    for line_entry in lines_array:
        line_val = line_entry.get("ln")
        best_prices = line_entry.get("best", {})
        
        # Get best over and under prices for this line
        over_data = best_prices.get("over", {})
        under_data = best_prices.get("under", {})
        
        over_price = parse_american_odds_for_balance(over_data.get("price") if over_data else None)
        under_price = parse_american_odds_for_balance(under_data.get("price") if under_data else None)
        
        # Skip if we don't have both sides
        if over_price is None or under_price is None:
            continue
        
        # Calculate balance score (lower is better)
        # Perfect balance is -110/-110 = score of 0
        balance_score = abs(over_price - (-110)) + abs(under_price - (-110))
        
        if balance_score < best_balance_score:
            best_balance_score = balance_score
            best_line = line_val
            # Track which books have this line for logging
            books = line_entry.get("books", {})
            if books:
                best_source = f"balanced({list(books.keys())[0]})"
    
    # If we found a balanced line, use it
    if best_line is not None:
        return best_line, best_source
    
    # Fallback to last known line
    if last_known_line is not None:
        return last_known_line, "last_known"
    
    # Fallback to primary_ln from SSE consumer
    primary_ln = hitrate_data.get("primary_ln")
    if primary_ln is not None:
        return primary_ln, "primary_fallback"
    
    # Final fallback: first line in array
    if lines_array:
        fallback_line = lines_array[0].get("ln")
        available_books = ", ".join(lines_array[0].get("books", {}).keys())
        return fallback_line, f"first_line({available_books})"
    
    return None, "none"


# Alias for backwards compatibility
select_line_by_book_priority = select_best_balanced_line


MARKET_TO_COLUMN = {
    "player_points": "pts",
    "player_rebounds": "reb",
    "player_assists": "ast",
    "player_threes_made": "fg3m",
    "player_blocks": "blk",
    "player_steals": "stl",
    "player_turnovers": "tov",
    # Combo stats - full names (preferred)
    "player_points_rebounds_assists": "pra",
    "player_points_rebounds": "pr",
    "player_points_assists": "pa",
    "player_rebounds_assists": "ra",
    "player_blocks_steals": "bs",
}

COMBO_STATS = {
    # Full names (preferred)
    "player_points_rebounds_assists": ["pts", "reb", "ast"],
    "player_points_rebounds": ["pts", "reb"],
    "player_points_assists": ["pts", "ast"],
    "player_rebounds_assists": ["reb", "ast"],
    "player_blocks_steals": ["blk", "stl"],
}

# Batch sizes
PLAYER_BATCH_SIZE = 50
UPSERT_BATCH_SIZE = 100

# Fallback line recency window
FALLBACK_LINE_MAX_DAYS = 7


# ============================================================
# GLOBAL CACHES (populated once, used many times)
# ============================================================

# Cache for all NBA players (loaded once)
_PLAYERS_CACHE: Dict[str, Dict] = {}  # odds_player_id -> player record
_PLAYERS_BY_ID_CACHE: Dict[int, Dict] = {}  # nba_player_id -> player record
_PLAYERS_BY_NAME_CACHE: Dict[str, Dict] = {}  # normalized name -> player record (fallback)

# Cache for game results
_GAME_RESULTS_CACHE: Dict[str, Tuple[Optional[str], Optional[int]]] = {}

# Cache for teammates out per game
_TEAMMATES_OUT_CACHE: Dict[str, List[int]] = {}  # f"{game_id}_{team_id}" -> [player_ids]

# Cache for player season averages
_PLAYER_AVG_CACHE: Dict[str, Optional[float]] = {}  # f"{player_id}_{stat}" -> avg

# Cache for upcoming games by team (fallback, less accurate)
_UPCOMING_GAMES_CACHE: Dict[int, Dict] = {}  # team_id -> game_info

# Cache for event_id to game mapping (preferred, accurate)
_EVENT_TO_GAME_CACHE: Dict[str, Dict] = {}  # odds_event_id -> game_info

# Cache for team colors and info
_TEAMS_CACHE: Dict[int, Dict] = {}  # team_id -> team info (colors, name, abbr)

# Cache for DVP (Defense vs Position) data
_DVP_CACHE: Dict[tuple, Dict] = {}  # (team_id, position) -> DVP stats/ranks

# Cache for fuzzy name matches (to avoid repeated fuzzy searches)
_FUZZY_NAME_CACHE: Dict[str, Optional[Dict]] = {}  # normalized_name -> player or None


# ============================================================
# LINE QUALITY (same as before)
# ============================================================

def american_odds_to_decimal(odds: any) -> Optional[float]:
    """Convert American odds to decimal. Handles both string and int inputs."""
    if odds is None:
        return None
    try:
        # Handle integer input (from Redis hitrate data)
        if isinstance(odds, (int, float)):
            odds_val = int(odds)
            if odds_val >= 0:
                return 1 + (odds_val / 100)
            else:
                return 1 + (100 / abs(odds_val))
        
        # Handle string input
        odds_str = str(odds).strip()
        if not odds_str:
            return None
        if odds_str.startswith('+'):
            return 1 + (int(odds_str[1:]) / 100)
        elif odds_str.startswith('-'):
            return 1 + (100 / int(odds_str[1:]))
        else:
            return float(odds_str)
    except (ValueError, ZeroDivisionError):
        return None


def round_to_half(value: float) -> float:
    """Round a number to the nearest 0.5 (e.g., 1.3 -> 1.5, 2.7 -> 2.5, 3.0 -> 3.0)."""
    if value is None:
        return None
    return round(value * 2) / 2


def calculate_line_quality(over_price: any, under_price: any, book_count: int = 1) -> str:
    """
    Calculate line quality based on odds and book count.
    Handles both string and integer price inputs.
    """
    # Helper to check if price is extremely negative (trap line)
    def is_extreme_favorite(price) -> bool:
        if price is None:
            return False
        if isinstance(price, (int, float)):
            return price <= -1000  # -1000 or worse
        if isinstance(price, str):
            try:
                return int(price) <= -1000
            except:
                return False
        return False
    
    if book_count == 1:
        # Single book - check for trap lines
        if is_extreme_favorite(over_price) or is_extreme_favorite(under_price):
            return 'trap'
        return 'soft'
    
    over_decimal = american_odds_to_decimal(over_price) if over_price else None
    under_decimal = american_odds_to_decimal(under_price) if under_price else None
    
    if over_decimal and under_decimal:
        if 1.75 <= over_decimal <= 2.15 and 1.75 <= under_decimal <= 2.15:
            return 'sharp'
    
    if (over_decimal and over_decimal < 1.10) or (under_decimal and under_decimal < 1.10):
        return 'trap'
    
    return 'soft'


def count_books(line_data: Dict[str, Any]) -> int:
    books = line_data.get("books", {})
    if isinstance(books, dict):
        return sum(1 for b in books.values() if isinstance(b, dict) and ("o" in b or "u" in b))
    return 1


# ============================================================
# REDIS CLIENT
# ============================================================

def get_redis_client() -> redis.Redis:
    upstash_url = os.getenv("UPSTASH_REDIS_REST_URL", "")
    upstash_token = os.getenv("UPSTASH_REDIS_REST_TOKEN", "")
    
    if not upstash_url or not upstash_token:
        raise RuntimeError("UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN required")
    
    host = upstash_url.replace("https://", "").replace("http://", "").split(":")[0]
    
    client = redis.Redis(host=host, port=6379, password=upstash_token, ssl=True, decode_responses=True)
    logger.info(f"Redis client initialized: {host}")
    return client


# ============================================================
# SUPABASE CLIENT
# ============================================================

_SB_CLIENT: Optional[Client] = None


def supabase_client() -> Client:
    global _SB_CLIENT
    if _SB_CLIENT is None:
        url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
        key = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY") or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
        if not url or not key:
            raise RuntimeError("Supabase credentials missing")
        _SB_CLIENT = create_client(url, key)
        logger.info(f"Supabase client initialized: {url}")
    return _SB_CLIENT


# ============================================================
# CACHE POPULATION (run once at startup)
# ============================================================

def normalize_name(name: str) -> str:
    """Normalize player name for matching."""
    if not name:
        return ""
    import unicodedata
    
    # Remove accents/diacritics (e.g., Jokić -> Jokic, Dončić -> Doncic)
    normalized = unicodedata.normalize('NFKD', name)
    normalized = ''.join(c for c in normalized if not unicodedata.combining(c))
    
    # Lowercase and strip
    normalized = normalized.lower().strip()
    
    # Remove periods (P.J. -> PJ)
    normalized = normalized.replace(".", "")
    
    # Remove apostrophes (O'Neal -> ONeal)
    normalized = normalized.replace("'", "")
    
    # Remove hyphens (Gilgeous-Alexander -> Gilgeous Alexander)
    normalized = normalized.replace("-", " ")
    
    # Remove common suffixes
    for suffix in [" jr", " sr", " iii", " ii", " iv", " v"]:
        if normalized.endswith(suffix):
            normalized = normalized[:-len(suffix)]
    
    # Normalize whitespace
    normalized = " ".join(normalized.split())
    
    return normalized.strip()


def populate_players_cache(sb_client: Client) -> None:
    """Load active NBA players into memory (runs once)."""
    global _PLAYERS_CACHE, _PLAYERS_BY_ID_CACHE, _PLAYERS_BY_NAME_CACHE
    
    logger.info("📦 Pre-loading active NBA players into cache...")
    
    # Only fetch active players - reduces from 5000+ to ~600 records
    # Inactive players won't have props anyway
    response = sb_client.table("nba_players_hr") \
        .select("*") \
        .eq("status", "active") \
        .execute()
    
    all_players = response.data or []
    
    logger.info(f"📦 Loaded {len(all_players)} active players from database")
    
    for player in all_players:
        # Index by odds_player_id (primary lookup)
        if player.get("odds_player_id"):
            _PLAYERS_CACHE[player["odds_player_id"]] = player
        
        # Index by nba_player_id for lookups
        if player.get("nba_player_id"):
            _PLAYERS_BY_ID_CACHE[player["nba_player_id"]] = player
        
        # Index by normalized name for fallback matching
        if player.get("name"):
            normalized = normalize_name(player["name"])
            # Only add if not already present (first match wins)
            if normalized not in _PLAYERS_BY_NAME_CACHE:
                _PLAYERS_BY_NAME_CACHE[normalized] = player
    
    logger.info(f"✅ Cached {len(_PLAYERS_CACHE)} players with odds IDs, {len(_PLAYERS_BY_NAME_CACHE)} by name, {len(_PLAYERS_BY_ID_CACHE)} total")
    
    # Debug: show some sample cached names
    sample_names = sorted(_PLAYERS_BY_NAME_CACHE.keys())[:10]
    logger.debug(f"Sample cached names: {sample_names}")
    
    # Debug: Check Giannis specifically
    giannis_normalized = normalize_name("Giannis Antetokounmpo")
    if giannis_normalized in _PLAYERS_BY_NAME_CACHE:
        giannis = _PLAYERS_BY_NAME_CACHE[giannis_normalized]
        logger.info(f"🏀 DEBUG: Giannis in name cache! odds_player_id={giannis.get('odds_player_id')}, injury_status={giannis.get('injury_status')}")
    else:
        logger.warning(f"🏀 DEBUG: Giannis NOT in name cache! Looking for: '{giannis_normalized}'")


# Market to DVP rank column mapping
# Note: Must include all variations/aliases of market names
MARKET_TO_DVP_RANK = {
    "player_points": "pts_rank",
    "player_rebounds": "reb_rank",
    "player_assists": "ast_rank",
    "player_three_pointers_made": "fg3m_rank",
    "player_threes_made": "fg3m_rank",  # Alias for 3PM
    "player_3pm": "fg3m_rank",  # Another common alias
    "player_threes": "fg3m_rank",  # Yet another alias
    # Combo stats - full names
    "player_points_rebounds_assists": "pra_rank",
    "player_points_rebounds": "pr_rank",
    "player_points_assists": "pa_rank",
    "player_rebounds_assists": "ra_rank",
    "player_blocks_steals": "bs_rank",
    # Other stats
    "player_steals": "stl_rank",
    "player_blocks": "blk_rank",
    "player_turnovers": "tov_rank",
    # Double-under markets (some systems use doubles)
    "player_double_double": None,  # No direct DVP for this
    "player_triple_double": None,  # No direct DVP for this
}


def populate_teams_cache(sb_client: Client) -> None:
    """Load all NBA teams with colors (runs once)."""
    global _TEAMS_CACHE
    
    logger.info("📦 Pre-loading NBA teams into cache...")
    
    # Table columns: team_id, name, abbreviation, nickname, city, state, ...
    response = sb_client.table("nba_teams") \
        .select("team_id, name, abbreviation, nickname, city, primary_color, secondary_color, accent_color") \
        .execute()
    
    for team in response.data:
        _TEAMS_CACHE[team["team_id"]] = {
            "team_id": team["team_id"],
            "name": team.get("name"),  # e.g., "Miami Heat"
            "abbreviation": team.get("abbreviation"),  # e.g., "MIA"
            "nickname": team.get("nickname"),  # e.g., "Heat"
            "city": team.get("city"),  # e.g., "Miami"
            "primary_color": team.get("primary_color"),
            "secondary_color": team.get("secondary_color"),
            "accent_color": team.get("accent_color"),
        }
    
    logger.info(f"✅ Cached {len(_TEAMS_CACHE)} teams with colors")


def populate_dvp_cache(sb_client: Client) -> None:
    """Load DVP (Defense vs Position) data for all teams (runs once)."""
    global _DVP_CACHE
    
    logger.info("📦 Pre-loading DVP data into cache...")
    
    # Fetch all DVP records for current season
    response = sb_client.table("nba_team_defense_by_position") \
        .select("*") \
        .eq("season", "2025-26") \
        .execute()
    
    for row in response.data:
        team_id = row["team_id"]
        position = row["position"]
        
        # Key by (team_id, position)
        _DVP_CACHE[(team_id, position)] = row
    
    logger.info(f"✅ Cached {len(_DVP_CACHE)} DVP entries (team/position combinations)")


def get_dvp_for_matchup(
    opponent_team_id: int,
    player_position: str,
    market: str
) -> tuple:
    """
    Get DVP rank and label for a matchup.
    
    Args:
        opponent_team_id: The opposing team's ID
        player_position: Player's position (PG, SG, SF, PF, C, G, F)
        market: The market type (player_points, player_rebounds, etc.)
    
    Returns:
        Tuple of (dvp_rank, dvp_label)
        - dvp_rank: 1-30 (1 = toughest defense, 30 = easiest)
        - dvp_label: "tough", "neutral", or "favorable"
    """
    if not opponent_team_id or not player_position:
        return None, None
    
    # Map generic positions to DVP positions
    # DVP table uses: G, F, C (and sometimes PG, SG, SF, PF, C)
    position_mapping = {
        "PG": "G", "SG": "G", "G": "G",
        "SF": "F", "PF": "F", "F": "F",
        "C": "C",
    }
    
    # Try exact position first, then mapped position
    dvp_position = player_position
    dvp_data = _DVP_CACHE.get((opponent_team_id, dvp_position))
    
    if not dvp_data and player_position in position_mapping:
        dvp_position = position_mapping[player_position]
        dvp_data = _DVP_CACHE.get((opponent_team_id, dvp_position))
    
    if not dvp_data:
        return None, None
    
    # Get the rank column for this market
    rank_column = MARKET_TO_DVP_RANK.get(market)
    if rank_column is None:
        # Market not mapped or explicitly set to None (e.g., double/triple doubles)
        return None, None
    
    dvp_rank = dvp_data.get(rank_column)
    if dvp_rank is None:
        return None, None
    
    # Calculate label based on rank
    # Lower rank = tougher defense (1-10), Higher rank = easier matchup (21-30)
    if dvp_rank <= 10:
        dvp_label = "tough"
    elif dvp_rank <= 20:
        dvp_label = "neutral"
    else:
        dvp_label = "favorable"
    
    return dvp_rank, dvp_label


def populate_upcoming_games_cache(sb_client: Client) -> None:
    """Load upcoming games for all teams (runs once)."""
    global _UPCOMING_GAMES_CACHE
    
    logger.info("📦 Pre-loading upcoming games into cache...")
    
    today = datetime.now(timezone.utc).date().isoformat()
    
    response = sb_client.table("nba_games_hr") \
        .select("*") \
        .gte("game_date", today) \
        .order("game_date", desc=False) \
        .limit(100) \
        .execute()
    
    # Group by team (first upcoming game for each team)
    for game in response.data:
        home_team_id = game["home_team_id"]
        away_team_id = game["away_team_id"]
        
        # Home team's upcoming game
        if home_team_id not in _UPCOMING_GAMES_CACHE:
            _UPCOMING_GAMES_CACHE[home_team_id] = {
                "game_id": game["game_id"],
                "game_date": game["game_date"],
                "opponent_team_id": away_team_id,
                "opponent_team_name": game.get("away_team_name"),
                "opponent_team_abbr": game.get("away_team_tricode"),
                "is_home": True,
                "home_away": "H",
                "spread": game.get("home_spread"),
                "total": game.get("total_points"),
                "national_broadcast": game.get("national_broadcast"),
                "is_primetime": game.get("is_primetime", False),
                # NEW: Denormalized fields
                "home_team_name": game.get("home_team_name"),
                "away_team_name": game.get("away_team_name"),
                "game_status": game.get("game_status", "Scheduled"),
            }
        
        # Away team's upcoming game
        if away_team_id not in _UPCOMING_GAMES_CACHE:
            _UPCOMING_GAMES_CACHE[away_team_id] = {
                "game_id": game["game_id"],
                "game_date": game["game_date"],
                "opponent_team_id": home_team_id,
                "opponent_team_name": game.get("home_team_name"),
                "opponent_team_abbr": game.get("home_team_tricode"),
                "is_home": False,
                "home_away": "A",
                "spread": game.get("away_spread"),
                "total": game.get("total_points"),
                "national_broadcast": game.get("national_broadcast"),
                "is_primetime": game.get("is_primetime", False),
                # NEW: Denormalized fields
                "home_team_name": game.get("home_team_name"),
                "away_team_name": game.get("away_team_name"),
                "game_status": game.get("game_status", "Scheduled"),
            }
    
    logger.info(f"✅ Cached upcoming games for {len(_UPCOMING_GAMES_CACHE)} teams")


def populate_event_to_game_cache(sb_client: Client) -> None:
    """
    Load mapping of odds_event_id → game info for upcoming games.
    
    This is the PREFERRED lookup method - it uses the event_id from Redis
    to find the exact game, avoiding mismatches when a team plays multiple
    games (e.g., back-to-backs, or today + tomorrow).
    """
    global _EVENT_TO_GAME_CACHE
    
    logger.info("📦 Pre-loading event_id → game mapping...")
    
    today = datetime.now(timezone.utc).date().isoformat()
    
    # Fetch upcoming games that have odds_event_id populated
    response = sb_client.table("nba_games_hr") \
        .select("*") \
        .gte("game_date", today) \
        .not_.is_("odds_event_id", "null") \
        .order("game_date", desc=False) \
        .limit(200) \
        .execute()
    
    for game in response.data:
        event_id = game.get("odds_event_id")
        if not event_id:
            continue
        
        home_team_id = game["home_team_id"]
        away_team_id = game["away_team_id"]
        
        # Store game info keyed by event_id
        # We store it twice - once for home perspective, once for away
        # But actually we just need the game_id and basic info
        _EVENT_TO_GAME_CACHE[event_id] = {
            "game_id": game["game_id"],
            "game_date": game["game_date"],
            "home_team_id": home_team_id,
            "away_team_id": away_team_id,
            "home_team_name": game.get("home_team_name"),
            "away_team_name": game.get("away_team_name"),
            "home_team_abbr": game.get("home_team_tricode"),
            "away_team_abbr": game.get("away_team_tricode"),
            "home_spread": game.get("home_spread"),
            "away_spread": game.get("away_spread"),
            "total": game.get("total_points"),
            "national_broadcast": game.get("national_broadcast"),
            "is_primetime": game.get("is_primetime", False),
            "game_status": game.get("game_status", "Scheduled"),  # NEW: For denormalization
        }
    
    logger.info(f"✅ Cached {len(_EVENT_TO_GAME_CACHE)} event_id → game mappings")


def get_game_info_for_player(event_id: Optional[str], team_id: int) -> Optional[Dict]:
    """
    Get game info for a player, using event_id if available (preferred),
    falling back to team-based lookup (legacy).
    
    Args:
        event_id: The odds event_id from Redis (may be None)
        team_id: The player's team_id (for fallback lookup)
    
    Returns:
        Game info dict with game_id, game_date, opponent info, etc.
    """
    # PREFERRED: Use event_id to get exact game
    if event_id:
        if event_id not in _EVENT_TO_GAME_CACHE:
            logger.warning(f"⚠️ Event_id {event_id} not found in cache; skipping team fallback to avoid mismatches")
            return None
        game = _EVENT_TO_GAME_CACHE[event_id]
        
        # Determine if this team is home or away
        is_home = game["home_team_id"] == team_id
        
        return {
            "game_id": game["game_id"],
            "game_date": game["game_date"],
            "opponent_team_id": game["away_team_id"] if is_home else game["home_team_id"],
            "opponent_team_name": game["away_team_name"] if is_home else game["home_team_name"],
            "opponent_team_abbr": game["away_team_abbr"] if is_home else game["home_team_abbr"],
            "is_home": is_home,
            "home_away": "H" if is_home else "A",
            "spread": game["home_spread"] if is_home else game["away_spread"],
            "total": game["total"],
            "national_broadcast": game["national_broadcast"],
            "is_primetime": game["is_primetime"],
            # NEW: Denormalized fields to avoid JOINs
            "home_team_name": game.get("home_team_name"),
            "away_team_name": game.get("away_team_name"),
            "game_status": game.get("game_status", "Scheduled"),
        }
    
    # FALLBACK: Use team-based lookup (may be wrong for back-to-backs)
    if not event_id and team_id and team_id in _UPCOMING_GAMES_CACHE:
        return _UPCOMING_GAMES_CACHE[team_id]
    
    return None


def populate_game_results_cache(sb_client: Client, game_ids: List[str]) -> None:
    """Batch load game results for specific games."""
    global _GAME_RESULTS_CACHE
    
    # Filter out already cached
    missing = [gid for gid in game_ids if gid not in _GAME_RESULTS_CACHE]
    
    if not missing:
        return
    
    logger.debug(f"📦 Loading {len(missing)} game results into cache...")
    
    # Batch fetch
    response = sb_client.table("nba_games_hr") \
        .select("game_id,home_team_id,away_team_id,home_team_score,away_team_score") \
        .in_("game_id", missing[:500]) \
        .execute()
    
    for game in response.data:
        _GAME_RESULTS_CACHE[str(game["game_id"])] = game


def populate_teammates_out_cache(sb_client: Client, game_team_pairs: List[Tuple[str, int]]) -> None:
    """Batch load teammates out for specific game/team combinations."""
    global _TEAMMATES_OUT_CACHE
    
    # Filter out already cached
    missing_keys = [f"{gid}_{tid}" for gid, tid in game_team_pairs if f"{gid}_{tid}" not in _TEAMMATES_OUT_CACHE]
    
    if not missing_keys:
        return
    
    # Get unique game IDs
    game_ids = list(set(gid for gid, _ in game_team_pairs))
    
    logger.debug(f"📦 Loading teammates out for {len(game_ids)} games...")
    
    response = sb_client.table("game_players_out") \
        .select("game_id,team_id,player_id") \
        .in_("game_id", game_ids[:500]) \
        .execute()
    
    # Group by game_id + team_id
    grouped = defaultdict(list)
    for row in response.data:
        key = f"{row['game_id']}_{row['team_id']}"
        grouped[key].append(row["player_id"])
    
    # Update cache
    for key, player_ids in grouped.items():
        _TEAMMATES_OUT_CACHE[key] = player_ids


# ============================================================
# CACHED LOOKUPS (use caches instead of DB queries)
# ============================================================

def get_player_by_odds_id(odds_player_id: str) -> Optional[Dict]:
    """Fast player lookup from cache by odds_player_id."""
    return _PLAYERS_CACHE.get(odds_player_id)


def get_player_by_name(player_name: str) -> Optional[Dict]:
    """
    Fallback player lookup by name.
    
    Uses fuzzy matching to handle slight name differences.
    Results are cached to avoid repeated fuzzy searches.
    """
    global _FUZZY_NAME_CACHE
    
    if not player_name:
        return None
    
    normalized = normalize_name(player_name)
    
    # Check if we already did a fuzzy lookup for this name
    if normalized in _FUZZY_NAME_CACHE:
        return _FUZZY_NAME_CACHE[normalized]
    
    # First try: exact normalized match (fastest)
    if normalized in _PLAYERS_BY_NAME_CACHE:
        _FUZZY_NAME_CACHE[normalized] = _PLAYERS_BY_NAME_CACHE[normalized]
        return _PLAYERS_BY_NAME_CACHE[normalized]
    
    # Second try: fuzzy match using rapidfuzz
    try:
        from rapidfuzz import process, fuzz
        
        # Get best match with score threshold
        result = process.extractOne(
            normalized,
            _PLAYERS_BY_NAME_CACHE.keys(),
            scorer=fuzz.ratio,
            score_cutoff=80  # 80% similarity threshold
        )
        
        if result:
            matched_name, score, _ = result
            player = _PLAYERS_BY_NAME_CACHE[matched_name]
            _FUZZY_NAME_CACHE[normalized] = player
            return player
    except ImportError:
        # Fallback if rapidfuzz not installed: simple partial match
        search_parts = normalized.split()
        
        for cached_name, player in _PLAYERS_BY_NAME_CACHE.items():
            cached_parts = cached_name.split()
            # Match if first and last name match
            if len(cached_parts) >= 2 and len(search_parts) >= 2:
                if cached_parts[0] == search_parts[0] and cached_parts[-1] == search_parts[-1]:
                    _FUZZY_NAME_CACHE[normalized] = player
                    return player
    
    # No match found - cache the failure too
    _FUZZY_NAME_CACHE[normalized] = None
    return None


def get_player_by_odds_id_or_name(odds_player_id: str, player_name: str) -> Optional[Dict]:
    """
    Try to find player by odds_player_id first, fallback to name matching.
    
    This replicates the original behavior of match_odds_player_to_nba().
    """
    # First try: exact match on odds_player_id
    player = get_player_by_odds_id(odds_player_id)
    if player:
        return player
    
    # Fallback: match by normalized name
    player = get_player_by_name(player_name)
    if player:
        logger.debug(f"  → Matched '{player_name}' by name instead of odds_player_id")
        return player
    
    # Debug: Log failed matches for investigation
    if player_name and "giannis" in player_name.lower():
        logger.warning(f"⚠️ DEBUG: Failed to match Giannis!")
        logger.warning(f"   odds_player_id from Redis: {odds_player_id}")
        logger.warning(f"   player_name from Redis: {player_name}")
        logger.warning(f"   normalized: {normalize_name(player_name)}")
        # Check if his name is in our cache
        normalized = normalize_name(player_name)
        if normalized in _PLAYERS_BY_NAME_CACHE:
            logger.warning(f"   Found in name cache!")
        else:
            logger.warning(f"   NOT in name cache. Sample cache keys: {list(_PLAYERS_BY_NAME_CACHE.keys())[:5]}")
    
    return None


def get_player_by_nba_id(nba_player_id: int) -> Optional[Dict]:
    """Fast player lookup from cache by nba_player_id."""
    return _PLAYERS_BY_ID_CACHE.get(nba_player_id)


def get_upcoming_game_cached(team_id: int) -> Optional[Dict]:
    """Fast upcoming game lookup from cache."""
    return _UPCOMING_GAMES_CACHE.get(team_id)


def get_game_result_cached(game_id: str, team_id: int) -> Tuple[Optional[str], Optional[int]]:
    """Get game result from cache."""
    game = _GAME_RESULTS_CACHE.get(str(game_id))
    if not game:
        return None, None
    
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


def get_teammates_out_cached(game_id: str, team_id: int, exclude_player_id: int) -> List[int]:
    """Get teammates out from cache."""
    key = f"{game_id}_{team_id}"
    player_ids = _TEAMMATES_OUT_CACHE.get(key, [])
    return [pid for pid in player_ids if pid != exclude_player_id]


# ============================================================
# BATCH BOX SCORE FETCHING
# ============================================================

def batch_fetch_box_scores(
    sb_client: Client,
    player_ids: List[int],
    season: str = "2025-26"
) -> Dict[int, pd.DataFrame]:
    """
    Fetch box scores for multiple players at once.
    
    Returns dict mapping player_id -> DataFrame
    """
    logger.info(f"📦 Batch fetching box scores for {len(player_ids)} players...")
    
    all_box_scores = {}
    
    # Process in batches
    for i in range(0, len(player_ids), PLAYER_BATCH_SIZE):
        batch = player_ids[i:i + PLAYER_BATCH_SIZE]
        
        response = sb_client.table("nba_player_box_scores") \
            .select("*") \
            .in_("player_id", batch) \
            .eq("season", season) \
            .neq("season_type", "Preseason") \
            .order("game_date", desc=True) \
            .execute()
        
        # Group by player_id
        grouped = defaultdict(list)
        for row in response.data:
            grouped[row["player_id"]].append(row)
        
        # Convert to DataFrames
        for player_id, rows in grouped.items():
            df = pd.DataFrame(rows)
            
            # Calculate combo stats
            if "pts" in df.columns and "reb" in df.columns and "ast" in df.columns:
                df["pra"] = df["pts"] + df["reb"] + df["ast"]
                df["pr"] = df["pts"] + df["reb"]
                df["pa"] = df["pts"] + df["ast"]
                df["ra"] = df["reb"] + df["ast"]
            
            if "blk" in df.columns and "stl" in df.columns:
                df["bs"] = df["blk"] + df["stl"]
            
            all_box_scores[player_id] = df
    
    logger.info(f"✅ Loaded box scores for {len(all_box_scores)} players")
    return all_box_scores


# ============================================================
# BATCH SEASON AVERAGE CALCULATION
# ============================================================

def batch_calculate_season_averages(
    box_scores_dict: Dict[int, pd.DataFrame]
) -> Dict[str, float]:
    """
    Pre-calculate season averages for all players/stats.
    
    Returns dict: f"{player_id}_{stat}" -> average
    """
    averages = {}
    
    for player_id, df in box_scores_dict.items():
        if df.empty:
            continue
        
        # Calculate for each stat
        for stat in ["pts", "reb", "ast", "fg3m", "blk", "stl", "tov", "pra", "pr", "pa", "ra", "bs"]:
            if stat in df.columns:
                values = df[stat].dropna()
                if not values.empty:
                    averages[f"{player_id}_{stat}"] = round(values.mean(), 1)
    
    return averages


def fetch_teammate_season_averages(
    sb_client: Client,
    teammate_ids: List[int],
    existing_averages: Dict[str, float]
) -> Dict[str, float]:
    """
    Fetch season averages for teammates who are not already in the averages dict.
    
    This fills in the missing averages for players who were out (DNP).
    """
    if not teammate_ids:
        return existing_averages
    
    # Filter to only teammates we don't have averages for yet
    stats_to_fetch = ["pts", "reb", "ast", "fg3m", "blk", "stl", "tov"]
    missing_ids = []
    
    for tid in teammate_ids:
        # Check if we already have at least pts average for this player
        if f"{tid}_pts" not in existing_averages:
            missing_ids.append(tid)
    
    if not missing_ids:
        return existing_averages
    
    logger.debug(f"📦 Fetching season averages for {len(missing_ids)} teammates...")
    
    # Batch fetch in chunks of 100
    for i in range(0, len(missing_ids), 100):
        chunk = missing_ids[i:i+100]
        
        try:
            response = sb_client.table("nba_player_box_scores") \
                .select("player_id,pts,reb,ast,fg3m,blk,stl,tov") \
                .in_("player_id", chunk) \
                .neq("season_type", "Preseason") \
                .execute()
            
            # Group by player and calculate averages
            player_stats = defaultdict(lambda: defaultdict(list))
            for row in response.data:
                pid = row["player_id"]
                for stat in stats_to_fetch:
                    if row.get(stat) is not None:
                        player_stats[pid][stat].append(row[stat])
            
            # Calculate averages
            for pid, stats in player_stats.items():
                for stat, values in stats.items():
                    if values:
                        existing_averages[f"{pid}_{stat}"] = round(sum(values) / len(values), 1)
                
                # Also calculate combo stats
                if "pts" in stats and "reb" in stats and "ast" in stats:
                    pts_vals = stats["pts"]
                    reb_vals = stats["reb"]
                    ast_vals = stats["ast"]
                    if len(pts_vals) == len(reb_vals) == len(ast_vals):
                        pra = [p + r + a for p, r, a in zip(pts_vals, reb_vals, ast_vals)]
                        existing_averages[f"{pid}_pra"] = round(sum(pra) / len(pra), 1)
                        
                        pr = [p + r for p, r in zip(pts_vals, reb_vals)]
                        existing_averages[f"{pid}_pr"] = round(sum(pr) / len(pr), 1)
                        
                        pa = [p + a for p, a in zip(pts_vals, ast_vals)]
                        existing_averages[f"{pid}_pa"] = round(sum(pa) / len(pa), 1)
                        
                        ra = [r + a for r, a in zip(reb_vals, ast_vals)]
                        existing_averages[f"{pid}_ra"] = round(sum(ra) / len(ra), 1)
                
                if "blk" in stats and "stl" in stats:
                    blk_vals = stats["blk"]
                    stl_vals = stats["stl"]
                    if len(blk_vals) == len(stl_vals):
                        bs = [b + s for b, s in zip(blk_vals, stl_vals)]
                        existing_averages[f"{pid}_bs"] = round(sum(bs) / len(bs), 1)
                        
        except Exception as e:
            logger.warning(f"Failed to fetch teammate averages: {e}")
    
    return existing_averages


# ============================================================
# HIT RATE CALCULATION (same logic, optimized)
# ============================================================

def calculate_hit_rates(
    box_scores: pd.DataFrame,
    stat_column: str,
    line: float,
    opponent_team_id: int = None
) -> Dict[str, Any]:
    """
    Calculate hit rates for a player/market/line combination.
    
    Args:
        box_scores: DataFrame of player's historical games
        stat_column: Column name for the stat (e.g., 'pts', 'reb')
        line: The betting line to calculate hit rate against
        opponent_team_id: Optional - upcoming opponent's team_id for H2H calculation
    
    Returns:
        Dict with hit rate percentages, averages, and H2H data
    """
    base_result = {
            "last_5_pct": None, "last_10_pct": None, "last_20_pct": None,
            "last_5_avg": None, "last_10_avg": None, "last_20_avg": None,
            "season_pct": None, "season_avg": None, "hit_streak": 0, "total_games": 0,
        "h2h_pct": None, "h2h_avg": None, "h2h_games": 0,
        }
    
    if box_scores.empty or stat_column not in box_scores.columns:
        return base_result
    
    valid_scores = box_scores[stat_column].dropna()
    if valid_scores.empty:
        return base_result
    
    hits = (valid_scores > line).astype(int)
    
    results = {}
    for window in [5, 10, 20]:
        window_data = valid_scores.head(window)
        window_hits = hits.head(window)
        
        if len(window_data) > 0:
            results[f"last_{window}_pct"] = round((window_hits.sum() / len(window_hits)) * 100, 1)
            results[f"last_{window}_avg"] = round(window_data.mean(), 2)
        else:
            results[f"last_{window}_pct"] = None
            results[f"last_{window}_avg"] = None
    
    results["season_pct"] = round((hits.sum() / len(hits)) * 100, 1) if len(hits) > 0 else None
    results["season_avg"] = round(valid_scores.mean(), 2) if len(valid_scores) > 0 else None
    results["total_games"] = len(valid_scores)
    
    streak = 0
    for hit in hits:
        if hit == 1:
            streak += 1
        else:
            break
    results["hit_streak"] = streak
    
    # Calculate H2H (head-to-head) stats vs upcoming opponent
    results["h2h_pct"] = None
    results["h2h_avg"] = None
    results["h2h_games"] = 0
    
    if opponent_team_id and "opponent_team_id" in box_scores.columns:
        # Filter to games against this specific opponent
        h2h_mask = box_scores["opponent_team_id"] == opponent_team_id
        h2h_games = box_scores[h2h_mask]
        
        if not h2h_games.empty and stat_column in h2h_games.columns:
            h2h_scores = h2h_games[stat_column].dropna()
            
            if not h2h_scores.empty:
                h2h_hits = (h2h_scores > line).astype(int)
                
                results["h2h_games"] = len(h2h_scores)
                results["h2h_avg"] = round(h2h_scores.mean(), 2)
                
                if len(h2h_hits) > 0:
                    results["h2h_pct"] = round((h2h_hits.sum() / len(h2h_hits)) * 100, 1)
    
    return results


# ============================================================
# SIMPLIFIED GAME LOGS (fast mode)
# ============================================================

def build_simple_game_logs(
    box_scores: pd.DataFrame,
    stat_column: str,
    limit: int = 20
) -> List[Dict[str, Any]]:
    """
    Build simple game logs WITHOUT database lookups.
    
    Used in --fast mode. Skips teammates_out and win_loss.
    """
    if box_scores.empty:
        return []
    
    logs = []
    for _, row in box_scores.head(limit).iterrows():
        logs.append({
            "game_id": str(row.get("game_id", "")),
            "date": str(row.get("game_date", "")) if pd.notna(row.get("game_date")) else None,
            "opponent_team_id": int(row.get("opponent_team_id")) if pd.notna(row.get("opponent_team_id")) else None,
            "home_away": str(row.get("home_away", "")) if pd.notna(row.get("home_away")) else None,
            "market_stat": float(row.get(stat_column)) if pd.notna(row.get(stat_column)) else None,
            "minutes": str(row.get("minutes")) if pd.notna(row.get("minutes")) else None,
        })
    
    return logs


def build_enriched_game_logs(
    sb_client: Client,
    box_scores: pd.DataFrame,
    market: str,
    stat_column: str,
    player_id: int,
    season_averages: Dict[str, float],
    limit: int = 20
) -> List[Dict[str, Any]]:
    """
    Build enriched game logs WITH cached lookups.
    
    Uses caches for game results and teammates out.
    """
    if box_scores.empty:
        return []
    
    # Collect all game/team pairs for cache population
    game_team_pairs = []
    game_ids = []
    
    for _, row in box_scores.head(limit).iterrows():
        game_id = str(row.get("game_id", ""))
        team_id = row.get("team_id")
        if game_id and team_id:
            game_team_pairs.append((game_id, team_id))
            game_ids.append(game_id)
    
    # Batch populate caches
    populate_game_results_cache(sb_client, game_ids)
    populate_teammates_out_cache(sb_client, game_team_pairs)
    
    # Determine stat to use for teammate averages
    if market in COMBO_STATS:
        # For combo stats, use the stat column directly (e.g., "pra" for points+rebounds+assists)
        teammate_stat = stat_column
    else:
        teammate_stat = MARKET_TO_COLUMN.get(market, "pts")
    
    # Collect ALL unique teammate IDs across all games
    all_teammate_ids = set()
    for game_id, team_id in game_team_pairs:
        teammate_ids = get_teammates_out_cached(game_id, team_id, player_id)
        all_teammate_ids.update(teammate_ids)
    
    # Fetch season averages for teammates who are missing from our averages dict
    if all_teammate_ids:
        fetch_teammate_season_averages(sb_client, list(all_teammate_ids), season_averages)
    
    logs = []
    for _, row in box_scores.head(limit).iterrows():
        game_id = str(row.get("game_id", ""))
        team_id = row.get("team_id")
        
        # Base log
        log = {
            "game_id": game_id,
            "date": str(row.get("game_date", "")) if pd.notna(row.get("game_date")) else None,
            "opponent_team_id": int(row.get("opponent_team_id")) if pd.notna(row.get("opponent_team_id")) else None,
            "home_away": str(row.get("home_away", "")) if pd.notna(row.get("home_away")) else None,
            "market_stat": float(row.get(stat_column)) if pd.notna(row.get(stat_column)) else None,
            "minutes": str(row.get("minutes")) if pd.notna(row.get("minutes")) else None,
        }
        
        # Game result (from cache)
        win_loss, margin = get_game_result_cached(game_id, team_id)
        log["win_loss"] = win_loss
        log["margin"] = f"+{margin}" if margin and margin > 0 else str(margin) if margin is not None else None
        
        # Teammates out (from cache) - now with proper averages
        # Sort by avg minutes (most impactful first), then limit to 10
        teammate_ids = get_teammates_out_cached(game_id, team_id, player_id)
        teammate_ids_sorted = sorted(
            teammate_ids,
            key=lambda tid: season_averages.get(f"{tid}_minutes", 0) or 0,
            reverse=True
        )
        teammates_out = []
        for tid in teammate_ids_sorted[:10]:  # Limit to 10 teammates (sorted by minutes)
            player = get_player_by_nba_id(tid)
            if player:
                avg = season_averages.get(f"{tid}_{teammate_stat}")
                teammates_out.append({
                    "player_id": tid,
                    "name": player.get("name", "Unknown"),
                    "avg": avg,
                })
        log["teammates_out"] = teammates_out
        
        # Market-specific supporting stats
        supporting_stats = {}
        if market == "player_points":
            supporting_stats = {
                "fgm": int(row.get("fgm")) if pd.notna(row.get("fgm")) else None,
                "fga": int(row.get("fga")) if pd.notna(row.get("fga")) else None,
                "fg3m": int(row.get("fg3m")) if pd.notna(row.get("fg3m")) else None,
                "fg3a": int(row.get("fg3a")) if pd.notna(row.get("fg3a")) else None,
            }
        elif market == "player_rebounds":
            supporting_stats = {
                "oreb": int(row.get("oreb")) if pd.notna(row.get("oreb")) else None,
                "dreb": int(row.get("dreb")) if pd.notna(row.get("dreb")) else None,
            }
        elif market == "player_assists":
            supporting_stats = {
                "passes": int(row.get("passes")) if pd.notna(row.get("passes")) else None,
                "tov": int(row.get("tov")) if pd.notna(row.get("tov")) else None,
            }
        elif market == "player_points_rebounds_assists":
            supporting_stats = {
                "pts": int(row.get("pts")) if pd.notna(row.get("pts")) else None,
                "reb": int(row.get("reb")) if pd.notna(row.get("reb")) else None,
                "ast": int(row.get("ast")) if pd.notna(row.get("ast")) else None,
            }
        
        log["supporting_stats"] = supporting_stats
        logs.append(log)
    
    return logs


# ============================================================
# BACKFILL DENORMALIZED FIELDS
# ============================================================

def backfill_denormalized_fields(sb_client: Client, dry_run: bool = False) -> int:
    """
    Backfill denormalized fields for records that have null player_name.
    
    This catches records that weren't updated because their Redis keys
    no longer exist (odds removed/locked).
    
    Uses direct SQL UPDATE with JOINs to source tables.
    """
    logger.info("🔄 Backfilling denormalized fields for records with null player_name...")
    
    # Get count of records needing backfill
    count_response = sb_client.table(HITRATE_PROFILES_TABLE) \
        .select("id", count="exact") \
        .is_("player_name", "null") \
        .gte("game_date", (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()) \
        .execute()
    
    records_to_backfill = count_response.count or 0
    
    if records_to_backfill == 0:
        logger.info("✅ No records need backfilling")
        return 0
    
    logger.info(f"📋 Found {records_to_backfill} records with null player_name to backfill")
    
    if dry_run:
        logger.info(f"[DRY RUN] Would backfill {records_to_backfill} records")
        return records_to_backfill
    
    # Fetch records needing backfill with player/team/game info
    records = sb_client.table(HITRATE_PROFILES_TABLE) \
        .select("id, player_id, team_id, game_id, market, opponent_team_id") \
        .is_("player_name", "null") \
        .gte("game_date", (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()) \
        .execute()
    
    if not records.data:
        return 0
    
    updated_count = 0
    batch_size = 50
    
    for i in range(0, len(records.data), batch_size):
        batch = records.data[i:i + batch_size]
        
        for record in batch:
            try:
                player_id = record.get("player_id")
                team_id = record.get("team_id")
                game_id = record.get("game_id")
                market = record.get("market")
                opponent_team_id = record.get("opponent_team_id")
                
                # Get player info from cache
                player = _PLAYERS_BY_ID_CACHE.get(player_id, {})
                
                # Build player name with fallbacks
                player_name = (
                    player.get("name")
                    or (f"{player.get('first_name', '')} {player.get('last_name', '')}".strip() if player.get("first_name") else None)
                )
                
                # Get team colors
                team_data = _TEAMS_CACHE.get(team_id, {})
                
                # Get game info
                game_info = None
                if game_id:
                    # Try to get from games cache
                    for team_games in _UPCOMING_GAMES_CACHE.values():
                        if isinstance(team_games, dict) and team_games.get("game_id") == game_id:
                            game_info = team_games
                            break
                
                # Get DVP info
                player_position = player.get("depth_chart_pos") or player.get("position")
                dvp_rank, dvp_label = get_dvp_for_matchup(opponent_team_id, player_position, market)
                
                # Update the record
                update_data = {
                    "player_name": player_name,
                    "player_depth_chart_pos": player.get("depth_chart_pos"),
                    "primary_color": team_data.get("primary_color"),
                    "secondary_color": team_data.get("secondary_color"),
                    "dvp_rank": dvp_rank,
                    "dvp_label": dvp_label,
                }
                
                # Add game info if available
                if game_info:
                    update_data["home_team_name"] = game_info.get("home_team_name")
                    update_data["away_team_name"] = game_info.get("away_team_name")
                    update_data["game_status"] = game_info.get("game_status")
                
                # Only update if we have a player name
                if player_name:
                    sb_client.table(HITRATE_PROFILES_TABLE) \
                        .update(update_data) \
                        .eq("id", record["id"]) \
                        .execute()
                    updated_count += 1
                    
            except Exception as e:
                logger.warning(f"Failed to backfill record {record.get('id')}: {e}")
                continue
        
        logger.info(f"  Backfilled {min(i + batch_size, len(records.data))}/{len(records.data)} records...")
    
    logger.info(f"✅ Backfilled {updated_count} records with denormalized fields")
    return updated_count


# ============================================================
# BATCH UPSERT
# ============================================================

def batch_upsert_profiles(
    sb_client: Client,
    profiles: List[Dict[str, Any]],
    dry_run: bool = False
) -> int:
    """
    Batch upsert profiles instead of one at a time.
    
    Returns number of successful upserts.
    """
    if dry_run:
        logger.info(f"[DRY RUN] Would upsert {len(profiles)} profiles")
        return len(profiles)
    
    if not profiles:
        return 0
    
    success = 0
    
    for i in range(0, len(profiles), UPSERT_BATCH_SIZE):
        batch = profiles[i:i + UPSERT_BATCH_SIZE]
        
        try:
            sb_client.table(HITRATE_PROFILES_TABLE) \
                .upsert(batch, on_conflict="player_id,market,game_id") \
                .execute()
            success += len(batch)
            logger.debug(f"  → Batch upserted {len(batch)} profiles")
        except APIError as exc:
            logger.error(f"Failed to batch upsert: {exc}")
            # Fallback to individual upserts
            for profile in batch:
                try:
                    sb_client.table(HITRATE_PROFILES_TABLE) \
                        .upsert(profile, on_conflict="player_id,market,game_id") \
                        .execute()
                    success += 1
                except APIError:
                    pass
    
    return success


# ============================================================
# CLOSING LINES STAGING
# ============================================================

def capture_closing_lines_to_staging(
    sb_client: Client,
    profiles: List[Dict[str, Any]],
    dry_run: bool = False,
) -> int:
    """
    Capture current lines to staging table for later merge into box scores.
    
    This captures lines for all profiles that have:
    - A valid game_id
    - A non-null line value
    - A game_date of today (games about to happen)
    
    The staging table is later used to populate closing_ln_* columns
    in nba_player_box_scores after games complete.
    """
    today = datetime.now(timezone.utc).date().isoformat()
    
    rows_to_upsert = []
    
    for profile in profiles:
        # Only capture profiles with actual lines (not preview profiles)
        if profile.get("line") is None:
            continue
        
        game_id = profile.get("game_id")
        if not game_id:
            continue
        
        # Only capture today's games (games that will happen soon)
        game_date = profile.get("game_date")
        if game_date != today:
            continue
        
        rows_to_upsert.append({
            "game_id": game_id,
            "player_id": profile["player_id"],
            "market": profile["market"],
            "line": profile["line"],
            "over_price": profile.get("over_price"),
            "under_price": profile.get("under_price"),
            "event_id": profile.get("event_id"),
            "selection_id": profile.get("odds_selection_id"),
        })
    
    if not rows_to_upsert:
        logger.info("📋 No closing lines to capture (no today's games with lines)")
        return 0
    
    if dry_run:
        logger.info(f"[DRY RUN] Would capture {len(rows_to_upsert)} closing lines to staging")
        return len(rows_to_upsert)
    
    # Batch upsert to staging table
    try:
        # Process in batches
        batch_size = 100
        success = 0
        
        for i in range(0, len(rows_to_upsert), batch_size):
            batch = rows_to_upsert[i:i + batch_size]
            sb_client.table("nba_closing_lines_staging") \
                .upsert(batch, on_conflict="game_id,player_id,market") \
                .execute()
            success += len(batch)
        
        logger.info(f"📋 Captured {success} closing lines to staging table")
        return success
        
    except Exception as exc:
        logger.error(f"Failed to capture closing lines to staging: {exc}")
        return 0


# ============================================================
# REDIS PARSING
# ============================================================

def fetch_existing_lines_from_db(sb_client: Client) -> Dict[str, float]:
    """
    Fetch existing lines from the database for fallback when no preferred books available.
    
    Returns:
        Dict mapping stable_key to last known line
    """
    try:
        logger.info(f"Fetching existing hit rate profiles from {HITRATE_PROFILES_TABLE}...")
        response = sb_client.table(HITRATE_PROFILES_TABLE).select("odds_selection_id, line").execute()
        
        existing_lines = {}
        for record in response.data:
            stable_key = record.get("odds_selection_id")
            line = record.get("line")
            if stable_key and line is not None:
                existing_lines[stable_key] = float(line)
        
        logger.info(f"Loaded {len(existing_lines)} existing lines from database")
        return existing_lines
    except Exception as e:
        logger.warning(f"Failed to fetch existing lines from database: {e}")
        return {}


def fetch_recent_lines_from_db(
    sb_client: Client,
    max_days: int = FALLBACK_LINE_MAX_DAYS,
) -> Dict[Tuple[int, str], Dict[str, Any]]:
    """
    Fetch recent lines by player_id + market for fallback when no odds line exists.
    
    Returns:
        Dict mapping (player_id, market) -> {"line": float, "updated_at": timestamp}
    """
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_days)
        response = sb_client.table(HITRATE_PROFILES_TABLE) \
            .select("player_id,market,line,updated_at,game_date") \
            .gte("updated_at", cutoff.isoformat()) \
            .not_.is_("line", "null") \
            .execute()
        
        recent = {}
        for record in response.data:
            player_id = record.get("player_id")
            market = record.get("market")
            line = record.get("line")
            if not player_id or not market or line is None:
                continue
            
            ts = _parse_updated_at(record.get("updated_at")) or 0.0
            key = (player_id, market)
            
            # Keep the most recently updated line
            if key not in recent or ts > recent[key]["updated_at"]:
                recent[key] = {"line": float(line), "updated_at": ts}
        
        logger.info(f"Loaded {len(recent)} recent fallback lines from database (last {max_days} days)")
        return recent
    except Exception as e:
        logger.warning(f"Failed to fetch recent fallback lines from database: {e}")
        return {}

# =============================================================================
# NEW: Fetch Primary Lines from Index Keys (Props Discovery)
# =============================================================================

def _price_distance_from_110(price: int) -> float:
    """
    Calculate how far a price is from -110 (the "main line" target).
    Lower is better. Works for both positive and negative American odds.
    
    Examples:
        -110 → 0.0 (perfect)
        -105 → 5.0
        -120 → 10.0
        +100 → 10.0
        -450 → 340.0 (very far, likely an alternate)
    """
    if price is None:
        return float('inf')
    
    # Convert to absolute distance from -110
    # For negative odds, distance is |price - (-110)|
    # For positive odds, we map +100 to -100 equivalent distance
    if price < 0:
        return abs(price - (-110))
    else:
        # Positive odds: +100 is roughly equivalent to -100
        # So +100 is 10 away from -110, +150 is further, etc.
        return abs(-100 - (-110)) + (price - 100)


def _parse_updated_at(updated_at: Optional[str]) -> float:
    if not updated_at:
        return 0.0
    try:
        if isinstance(updated_at, (int, float)):
            # Milliseconds since epoch
            if updated_at > 1_000_000_000_000:
                return float(updated_at) / 1000.0
            return float(updated_at)
        return datetime.fromisoformat(str(updated_at)).timestamp()
    except ValueError:
        return 0.0


def _fetch_event_live_map(
    redis_client: redis.Redis,
    event_ids: List[str],
) -> Dict[str, bool]:
    """
    Fetch event metadata and return {event_id: is_live}.
    Reads events:nba:{event_id} JSON written by the SSE consumer.
    """
    live_map: Dict[str, bool] = {}
    if not event_ids:
        return live_map
    
    keys = [f"events:nba:{eid}" for eid in event_ids]
    values = redis_client.mget(keys)
    
    for eid, value in zip(event_ids, values):
        if not value:
            continue
        try:
            data = json.loads(value)
            live_map[eid] = bool(data.get("is_live", False))
        except (json.JSONDecodeError, TypeError):
            continue
    
    return live_map


def fetch_primary_lines_from_indexes(
    redis_client: redis.Redis,
    sb_client: Client,
    market_filter: Optional[str] = None,
    debug_player: Optional[str] = None,
    debug_market: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Fetch primary lines by scanning bestodds:* keys and selecting the line
    closest to -110 for each player+market+event combination.
    
    This ensures we pick the "main" line rather than heavily juiced alternates.
    For example, if a player has:
        - 3.5 rebounds at -450 (alternate)
        - 4.5 rebounds at -223 (alternate)  
        - 5.5 rebounds at -105 (main line)
    We select 5.5 because -105 is closest to -110.
    
    Optimization: Only fetches keys for active events to minimize Redis reads.
    """
    logger.info("📍 Fetching primary lines from bestodds keys (closest to -110)...")
    
    # Step 1: Get active events to filter efficiently
    active_events = redis_client.smembers(ACTIVE_EVENTS_KEY)
    if active_events:
        active_events = {e.decode() if isinstance(e, bytes) else e for e in active_events}
        logger.info(f"   Found {len(active_events)} active events")
    else:
        logger.warning("   No active events found - will scan all bestodds keys")
        active_events = None
    
    # Step 1b: Build live event map so we can exclude in-game lines
    live_event_map: Dict[str, bool] = {}
    if active_events:
        live_event_map = _fetch_event_live_map(redis_client, list(active_events))
    
    # Step 2: Scan for bestodds keys (filtered by active events if available)
    # Pattern: bestodds:nba:{event_id}:{market}:{sel_key}
    # sel_key format: {player_id}:{side}:{line}
    bestodds_keys = []
    
    if active_events:
        # Efficient: Only scan keys for active events
        for event_id in active_events:
            # Skip live events (pregame lines only)
            if live_event_map.get(event_id):
                continue
            # Use SCAN with specific event prefix for each active event
            pattern = f"{BESTODDS_PREFIX}:{event_id}:*"
            cursor = 0
            while True:
                cursor, keys = redis_client.scan(cursor=cursor, match=pattern, count=1000)
                bestodds_keys.extend(keys)
                if cursor == 0:
                    break
    else:
        # Fallback: Scan all bestodds keys
        pattern = f"{BESTODDS_PREFIX}:*"
        cursor = 0
        while True:
            cursor, keys = redis_client.scan(cursor=cursor, match=pattern, count=1000)
            bestodds_keys.extend(keys)
            if cursor == 0:
                break
    
    logger.info(f"   Found {len(bestodds_keys)} bestodds keys")
    
    if not bestodds_keys:
        logger.warning("   No bestodds keys found - SSE consumer may not be running")
        return []
    
    # If active events were not available, build live map from keys we found
    if not live_event_map:
        event_ids_from_keys = set()
        for key in bestodds_keys:
            parts = key.split(":")
            if len(parts) >= 3:
                event_ids_from_keys.add(parts[2])
        live_event_map = _fetch_event_live_map(redis_client, list(event_ids_from_keys))
    
    # Step 3: Batch fetch values in chunks to avoid memory spikes
    MGET_BATCH_SIZE = 2000
    values = []
    for i in range(0, len(bestodds_keys), MGET_BATCH_SIZE):
        batch_keys = bestodds_keys[i:i + MGET_BATCH_SIZE]
        batch_values = redis_client.mget(batch_keys)
        values.extend(batch_values)
    
    logger.info(f"   Fetched {len(values)} values in {(len(bestodds_keys) + MGET_BATCH_SIZE - 1) // MGET_BATCH_SIZE} batches")
    
    # Step 3: Group selections by (event_id, market, player_id)
    # For each group, we'll pick the line closest to -110
    player_market_lines: Dict[tuple, List[Dict]] = defaultdict(list)
    
    for key, value in zip(bestodds_keys, values):
        if not value:
            continue
        
        try:
            # Parse key: bestodds:nba:{event_id}:{market}:{sel_key}
            # sel_key format: {player_id}:{side}:{line}
            parts = key.split(":")
            if len(parts) < 5:
                continue
            
            event_id = parts[2]
            market = parts[3]
            sel_key = ":".join(parts[4:])  # Rejoin in case sel_key has colons

            # Skip live events even if they slip past the active filter
            if live_event_map and live_event_map.get(event_id):
                continue
            
            # Parse sel_key: {player_id}:{side}:{line}
            sel_parts = sel_key.split(":")
            if len(sel_parts) < 3:
                continue
            
            player_id = sel_parts[0]
            side = sel_parts[1]
            line = float(sel_parts[2])
            
            # Apply market filter if specified
            if market_filter and market != market_filter:
                continue
            
            # Skip markets we don't track hit rates for
            if market not in MARKET_TO_COLUMN:
                continue
            
            # Parse the JSON value
            data = json.loads(value)
            
            best_price = data.get("best_price_american") or data.get("best_price")
            if best_price is None:
                continue
            
            # Group key: (event_id, market, player_id)
            group_key = (event_id, market, player_id)
            
            player_market_lines[group_key].append({
                "event_id": event_id,
                "market": market,
                "player_id": player_id,
                "player_name": data.get("player_name", ""),
                "line": line,
                "side": side,
                "sel_key": sel_key,
                "best_price": int(best_price),
                "best_book": data.get("best_book", ""),
                "book_count": data.get("book_count", 1),
                "updated_at": data.get("updated_at"),
            })
            
        except (json.JSONDecodeError, KeyError, IndexError, ValueError) as e:
            logger.debug(f"   Failed to parse bestodds key {key}: {e}")
            continue
    
    logger.info(f"   Found {len(player_market_lines)} unique player+market combinations")
    
    # Step 4: For each group, select the line closest to -110
    parsed_lines = []
    source_stats = defaultdict(int)
    market_stats = defaultdict(int)
    line_selection_stats = {"closest_to_110": 0, "single_line": 0}
    
    debug_target_name = debug_player.lower().strip() if debug_player else None
    debug_market = debug_market.strip() if debug_market else None
    debug_seen = False

    for group_key, lines in player_market_lines.items():
        if not lines:
            continue
        
        # Build per-line candidates, preferring lines with both sides available
        line_candidates: Dict[float, Dict[str, Any]] = {}
        for l in lines:
            if not is_valid_odds_for_line_selection(l["best_price"], l.get("best_book", "")):
                continue
            ln = l["line"]
            entry = line_candidates.setdefault(
                ln,
                {
                    "line": ln,
                    "over_price": None,
                    "under_price": None,
                    "over_book": None,
                    "under_book": None,
                    "over_sel_key": None,
                    "under_sel_key": None,
                    "book_count": 0,
                    "updated_at": 0.0,
                    "player_name": l.get("player_name", ""),
                    "event_id": l.get("event_id"),
                    "market": l.get("market"),
                    "player_id": l.get("player_id"),
                },
            )
            if l["side"] == "over":
                entry["over_price"] = l["best_price"]
                entry["over_book"] = l.get("best_book")
                entry["over_sel_key"] = l.get("sel_key")
            elif l["side"] == "under":
                entry["under_price"] = l["best_price"]
                entry["under_book"] = l.get("best_book")
                entry["under_sel_key"] = l.get("sel_key")
            entry["book_count"] = max(entry["book_count"], int(l.get("book_count") or 0))
            entry["updated_at"] = max(entry["updated_at"], _parse_updated_at(l.get("updated_at")))
        
        if not line_candidates:
            # Skip this player/market entirely if no valid lines
            continue
        
        both_sides = [c for c in line_candidates.values() if c["over_price"] is not None and c["under_price"] is not None]
        
        if both_sides:
            def balance_score(c):
                return _price_distance_from_110(c["over_price"]) + _price_distance_from_110(c["under_price"])
            
            best_line = min(
                both_sides,
                key=lambda c: (
                    balance_score(c),
                    -int(c.get("book_count") or 0),
                    -c.get("updated_at", 0.0),
                ),
            )
        else:
            # Fallback: pick the single-side line closest to -110
            single_sides = [c for c in line_candidates.values() if c["over_price"] is not None or c["under_price"] is not None]
            if not single_sides:
                continue
            
            def single_side_score(c):
                price = c["over_price"] if c["over_price"] is not None else c["under_price"]
                return _price_distance_from_110(price)
            
            best_line = min(
                single_sides,
                key=lambda c: (
                    single_side_score(c),
                    -int(c.get("book_count") or 0),
                    -c.get("updated_at", 0.0),
                ),
            )

        # Optional debug dump for a specific player/market
        if debug_target_name:
            candidate_name = (best_line.get("player_name") or "").lower().strip()
            if candidate_name == debug_target_name and (not debug_market or best_line.get("market") == debug_market):
                debug_seen = True
                logger.info("=" * 70)
                logger.info(f"DEBUG LINES: {best_line.get('player_name')} | {best_line.get('market')}")
                logger.info(f"Group key: {group_key}")
                for c in sorted(line_candidates.values(), key=lambda x: x["line"]):
                    over_price = c.get("over_price")
                    under_price = c.get("under_price")
                    dist_over = _price_distance_from_110(over_price) if over_price is not None else None
                    dist_under = _price_distance_from_110(under_price) if under_price is not None else None
                    logger.info(
                        f"  line={c['line']} over={over_price} under={under_price} "
                        f"over_book={c.get('over_book')} under_book={c.get('under_book')} "
                        f"book_count={c.get('book_count')} updated_at={c.get('updated_at')} "
                        f"dist_over={dist_over} dist_under={dist_under}"
                    )
                sel_side = "over" if best_line.get("over_price") is not None else "under"
                sel_price = best_line.get("over_price") if sel_side == "over" else best_line.get("under_price")
                sel_book = best_line.get("over_book") if sel_side == "over" else best_line.get("under_book")
                logger.info(f"SELECTED: line={best_line['line']} side={sel_side} price={sel_price} book={sel_book}")
                logger.info("=" * 70)
        
        if len(lines) > 1:
            line_selection_stats["closest_to_110"] += 1
        else:
            line_selection_stats["single_line"] += 1
        
        sel_side = "over" if best_line.get("over_price") is not None else "under"
        sel_key = best_line.get("over_sel_key") if sel_side == "over" else best_line.get("under_sel_key")
        sel_price = best_line.get("over_price") if sel_side == "over" else best_line.get("under_price")
        sel_book = best_line.get("over_book") if sel_side == "over" else best_line.get("under_book")
        
        source_stats[sel_book] += 1
        market_stats[best_line["market"]] += 1
        
        parsed_lines.append({
            "event_id": best_line["event_id"],
            "market": best_line["market"],
            "player_name": best_line["player_name"],
            "odds_player_id": best_line["player_id"],  # OddsBlaze UUID
            "line": best_line["line"],
            "side": sel_side,
            "source_book": sel_book,
            "sel_key": sel_key,
            "best_price": sel_price,
            "over_price": best_line.get("over_price"),
            "under_price": best_line.get("under_price"),
            "has_live_odds": True,
            "updated_at": best_line.get("updated_at"),
        })
    
    logger.info(f"✅ Selected {len(parsed_lines)} primary lines (closest to -110)")
    logger.info(f"   - Multi-line selections (closest to -110): {line_selection_stats['closest_to_110']}")
    logger.info(f"   - Single line available: {line_selection_stats['single_line']}")
    
    # Log market breakdown
    logger.info(f"📈 Lines by market:")
    for market, count in sorted(market_stats.items()):
        logger.info(f"   - {market}: {count}")
    
    # Log source breakdown
    logger.info(f"📊 Lines by best book:")
    for source, count in sorted(source_stats.items(), key=lambda x: x[1], reverse=True):
        pct = (count / len(parsed_lines) * 100) if parsed_lines else 0
        logger.info(f"   - {source}: {count} ({pct:.1f}%)")

    if debug_target_name and not debug_seen:
        logger.warning(f"DEBUG: No matching player/market found for debug_player='{debug_player}' debug_market='{debug_market}'")
    
    return parsed_lines


def fetch_primary_lines_from_redis(
    redis_client: redis.Redis,
    sb_client: Client,
    market_filter: Optional[str] = None
) -> List[Dict[str, Any]]:
    """
    DEPRECATED: Use fetch_primary_lines_from_indexes() instead.
    
    This function reads from the old hitrate:nba:v2 key which is no longer
    written by the SSE consumer. Kept for reference only.
    
    Fetch and parse lines from Redis hitrate key using book priority hierarchy.
    """
    logger.info(f"Fetching lines from Redis hitrate key...")
    
    # Fetch existing lines for fallback
    existing_lines = fetch_existing_lines_from_db(sb_client)
    
    all_hitrate = redis_client.hgetall(REDIS_KEY_HITRATE)
    logger.info(f"Found {len(all_hitrate)} total entries in hitrate key")
    
    parsed_lines = []
    source_stats = defaultdict(int)  # Track which sources we're using
    
    for stable_key, json_str in all_hitrate.items():
        try:
            hitrate_data = json.loads(json_str)
            market = hitrate_data.get("mkt")
            
            if market_filter and market != market_filter:
                continue
            
            if market not in MARKET_TO_COLUMN:
                continue
            
            ent = hitrate_data.get("ent", "")
            odds_player_id = ent.replace("pid:", "") if ent.startswith("pid:") else ent
            eid = hitrate_data.get("eid", "")
            
            # Select line based on book priority hierarchy
            last_known_line = existing_lines.get(stable_key)
            selected_line, source_book = select_line_by_book_priority(hitrate_data, last_known_line, stable_key)
            
            if selected_line is None:
                continue
            
            # Determine if we have live odds from Redis or using fallback
            has_live_odds = source_book not in ("last_known", "none", "primary_fallback")
            
            # Get best prices for the selected line from the lines array
            lines_array = hitrate_data.get("lines", [])
            over_price = None
            under_price = None
            book_count = 1
            line_found_in_redis = False
            
            for ln_entry in lines_array:
                if ln_entry.get("ln") == selected_line:
                    line_found_in_redis = True
                    books = ln_entry.get("books", {})
                    book_count = len(books)
                    
                    # Get best prices for this specific line
                    best_over = ln_entry.get("best", {}).get("over")
                    best_under = ln_entry.get("best", {}).get("under")
                    
                    over_price = best_over.get("price") if best_over else None
                    under_price = best_under.get("price") if best_under else None
                    break
            
            # If using last_known but the line wasn't found in Redis, clear prices
            # (This means we're using an old line with no current market data)
            if not line_found_in_redis and source_book == "last_known":
                over_price = None
                under_price = None
                book_count = 0
                has_live_odds = False
            
            line_quality = calculate_line_quality(over_price, under_price, book_count)
            
            # Track source statistics
            source_stats[source_book] += 1
            
            # Generate sel_key for backwards compatibility with old hitrate key
            # Format: player_id:over:line (defaulting to "over" side since old format doesn't track side)
            sel_key = f"{odds_player_id}:over:{selected_line}" if odds_player_id else None
            
            parsed_lines.append({
                "sid": hitrate_data.get("sid", stable_key),
                "stable_key": stable_key,
                "event_id": eid,
                "player_name": hitrate_data.get("player"),
                "odds_player_id": odds_player_id,
                "team_abbr": hitrate_data.get("team"),
                "market": market,
                "line": float(selected_line),
                "over_price": over_price,
                "under_price": under_price,
                "book_count": book_count,
                "line_quality": line_quality,
                "game_date": None,  # Resolved later from event data
                "source_book": source_book,  # Track which book/source was used
                "has_live_odds": has_live_odds,  # False if using last_known line
                "sel_key": sel_key,  # For Props Discovery Redis lookups
            })
        except (json.JSONDecodeError, KeyError, ValueError):
            continue
    
    logger.info(f"✅ Parsed {len(parsed_lines)} player prop lines")
    
    # Log market breakdown
    by_market = defaultdict(int)
    for line in parsed_lines:
        by_market[line["market"]] += 1
    
    logger.info(f"📈 Lines by market:")
    for market, count in sorted(by_market.items()):
        logger.info(f"  - {market}: {count}")
    
    # Log source breakdown (which books were used)
    logger.info(f"📊 Lines by source:")
    for source, count in sorted(source_stats.items(), key=lambda x: x[1], reverse=True):
        pct = (count / len(parsed_lines) * 100) if parsed_lines else 0
        logger.info(f"  - {source}: {count} ({pct:.1f}%)")
    
    return parsed_lines


# ============================================================
# MAIN CALCULATION (OPTIMIZED)
# ============================================================

def calculate_all_hit_rates_optimized(
    redis_client: redis.Redis,
    sb_client: Client,
    market_filter: Optional[str] = None,
    dry_run: bool = False,
    fast_mode: bool = False,
    debug_player: Optional[str] = None,
    debug_market: Optional[str] = None,
) -> Dict[str, int]:
    """
    Main function - OPTIMIZED version.
    
    Improvements:
    1. Pre-load all players into cache
    2. Pre-load upcoming games into cache
    3. Batch fetch box scores
    4. Pre-calculate season averages
    5. Use caches for game results and teammates
    6. Batch upserts
    """
    logger.info("=" * 70)
    logger.info("NBA HIT RATE CALCULATION (OPTIMIZED)")
    logger.info("=" * 70)
    
    # Step 1: Populate caches (runs ONCE)
    populate_players_cache(sb_client)
    populate_teams_cache(sb_client)  # Team colors for denormalization
    populate_dvp_cache(sb_client)  # DVP data for matchup analysis
    populate_upcoming_games_cache(sb_client)
    populate_event_to_game_cache(sb_client)  # Preferred: event_id → game mapping
    
    # Step 2: Fetch primary lines from Redis using Props Discovery index keys
    logger.info("📍 Fetching primary lines from index keys...")
    odds_lines = fetch_primary_lines_from_indexes(
        redis_client,
        sb_client,
        market_filter=market_filter,
        debug_player=debug_player,
        debug_market=debug_market,
    )
    
    if not odds_lines:
        logger.warning("No odds lines found in Redis")
        return {"processed": 0, "success": 0, "failed": 0, "skipped": 0}
    
    # Step 3: Identify unique players (try odds_id first, then name fallback)
    unique_players = {}
    matched_by_odds_id = 0
    matched_by_name = 0
    unmatched_names = set()  # Track unique unmatched names
    seen_cache_keys = set()
    
    for line in odds_lines:
        odds_id = line["odds_player_id"]
        player_name = line["player_name"]
        
        # Create unique key from odds_id + name (in case same player has multiple odds IDs)
        cache_key = f"{odds_id}_{player_name}"
        
        if cache_key not in seen_cache_keys:
            seen_cache_keys.add(cache_key)
            
            # Try odds_player_id first
            player = get_player_by_odds_id(odds_id)
            if player:
                unique_players[cache_key] = player
                matched_by_odds_id += 1
            else:
                # Fallback to name matching
                player = get_player_by_name(player_name)
                if player:
                    unique_players[cache_key] = player
                    matched_by_name += 1
                else:
                    unmatched_names.add(player_name)
    
    logger.info(f"Found {len(unique_players)} unique players matched")
    logger.info(f"  → Matched by odds_id: {matched_by_odds_id}")
    logger.info(f"  → Matched by name: {matched_by_name}")
    
    if unmatched_names:
        logger.warning(f"  → Unmatched players: {len(unmatched_names)}")
        # Show first 10 unmatched for debugging
        sample_unmatched = sorted(unmatched_names)[:10]
        for name in sample_unmatched:
            normalized = normalize_name(name)
            logger.warning(f"     ❌ '{name}' → normalized: '{normalized}'")
    
    # Step 4: Batch fetch box scores for all matched players
    player_ids = list(set(p["nba_player_id"] for p in unique_players.values() if p.get("nba_player_id")))
    logger.info(f"Fetching box scores for {len(player_ids)} unique player IDs...")
    box_scores_dict = batch_fetch_box_scores(sb_client, player_ids)
    
    # Step 5: Pre-calculate season averages
    season_averages = batch_calculate_season_averages(box_scores_dict)
    logger.info(f"Pre-calculated {len(season_averages)} season averages")
    
    # Step 5b: Load recent lines for fallback (when odds are missing)
    recent_lines = fetch_recent_lines_from_db(sb_client, FALLBACK_LINE_MAX_DAYS)
    
    # Step 6: Process each line
    stats = {"processed": 0, "success": 0, "failed": 0, "skipped": 0}
    profiles_to_upsert = []
    
    for i, odds_line in enumerate(odds_lines, 1):
        stats["processed"] += 1
        
        market = odds_line["market"]
        line = odds_line["line"]
        odds_player_id = odds_line["odds_player_id"]
        player_name = odds_line["player_name"]
        
        # Get player from cache (try odds_id first, then name)
        nba_player = get_player_by_odds_id_or_name(odds_player_id, player_name)
        if not nba_player:
            stats["skipped"] += 1
            continue
        
        # Debug: Log Giannis specifically to verify injury status (only once per run)
        if player_name and "giannis" in player_name.lower() and not stats.get('_giannis_logged'):
            logger.info(f"🏀 GIANNIS DEBUG: Found! injury_status={nba_player.get('injury_status')}, injury_notes={nba_player.get('injury_notes')}, nba_player_id={nba_player.get('nba_player_id')}")
            stats['_giannis_logged'] = True
        
        player_id = nba_player["nba_player_id"]
        team_id = nba_player.get("team_id")
        
        # Debug: Track players with missing name field in cache
        if not nba_player.get("name"):
            logger.warning(f"⚠️ Player {player_id} missing 'name' field in cache. "
                          f"first_name={nba_player.get('first_name')}, last_name={nba_player.get('last_name')}, "
                          f"Redis player_name={odds_line.get('player_name')}")
        
        # Get box scores from batch result
        box_scores = box_scores_dict.get(player_id, pd.DataFrame())
        if box_scores.empty:
            stats["skipped"] += 1
            continue
        
        # Get stat column
        stat_column = MARKET_TO_COLUMN.get(market)
        if not stat_column or (stat_column not in box_scores.columns and market not in COMBO_STATS):
            stats["skipped"] += 1
            continue
        
        # Get game info using event_id (preferred) or team fallback
        # Need this BEFORE calculating hit rates for H2H
        # The event_id from Redis tells us exactly which game these odds are for
        event_id = odds_line.get("event_id")
        game_info = get_game_info_for_player(event_id, team_id)
        
        # Check back-to-back (simple check from box scores)
        is_back_to_back = False
        if game_info and len(box_scores) > 0:
            last_game_date = box_scores.iloc[0].get("game_date")
            upcoming_date = game_info.get("game_date")
            if last_game_date and upcoming_date:
                try:
                    last = datetime.fromisoformat(str(last_game_date)).date()
                    upcoming = datetime.fromisoformat(str(upcoming_date)).date()
                    is_back_to_back = (upcoming - last).days == 1
                except:
                    pass
        
        # Calculate hit rates (including H2H vs upcoming opponent)
        opponent_team_id = game_info.get("opponent_team_id") if game_info else None
        hit_rates = calculate_hit_rates(box_scores, stat_column, line, opponent_team_id)
        
        # Fallback: If no line from odds, use recent last-known line; else season avg
        line_from_odds = line is not None
        line_source = None
        if line is None:
            recent = recent_lines.get((player_id, market))
            if recent and recent.get("line") is not None:
                line = float(recent["line"])
                line_source = "last_known"
                logger.debug(f"📊 No odds line for {player_name} {market}, using last known line: {line}")
            elif hit_rates.get("season_avg") is not None:
                line = round_to_half(hit_rates["season_avg"])
                line_source = "season_avg"
                logger.debug(f"📊 No odds line for {player_name} {market}, using season avg: {line}")
        
        # Build game logs
        if fast_mode:
            game_logs = build_simple_game_logs(box_scores, stat_column, limit=20)
        else:
            game_logs = build_enriched_game_logs(
                sb_client, box_scores, market, stat_column, player_id, season_averages, limit=20
            )
        
        # Convert odds to decimal
        over_decimal = american_odds_to_decimal(odds_line.get("over_price"))
        under_decimal = american_odds_to_decimal(odds_line.get("under_price"))
        
        # Get DVP (Defense vs Position) data for matchup analysis
        player_position = nba_player.get("depth_chart_pos") or nba_player.get("position")
        opponent_team_id_for_dvp = game_info.get("opponent_team_id") if game_info else None
        dvp_rank, dvp_label = get_dvp_for_matchup(opponent_team_id_for_dvp, player_position, market)
        
        # Build profile
        profile = {
            "player_id": player_id,
            "team_id": team_id,
            "market": market,
            "line": line,
            "event_id": odds_line.get("event_id"),
            "odds_selection_id": odds_line.get("stable_key"),  # Use stable key (never changes when lines move)
            "sel_key": odds_line.get("sel_key"),  # NEW: Stable selection key for Redis lookups (player_id:side:line)
            "over_price": odds_line.get("over_price"),
            "under_price": odds_line.get("under_price"),
            "over_price_decimal": over_decimal,
            "under_price_decimal": under_decimal,
            "book_count": odds_line.get("book_count", 1),
            "line_quality": odds_line.get("line_quality") if line_from_odds else "estimated",
            "source_book": odds_line.get("source_book") if line_from_odds else (line_source or "season_avg"),
            "has_live_odds": line_from_odds and odds_line.get("has_live_odds", True),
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
            # H2H (head-to-head) stats vs upcoming opponent
            "h2h_pct": hit_rates.get("h2h_pct"),
            "h2h_avg": hit_rates.get("h2h_avg"),
            "h2h_games": hit_rates.get("h2h_games", 0),
            "spread": game_info.get("spread") if game_info else None,
            "total": game_info.get("total") if game_info else None,
            "injury_status": nba_player.get("injury_status"),
            "injury_notes": nba_player.get("injury_notes"),
            "team_name": nba_player.get("odds_team_name"),
            "team_abbr": nba_player.get("odds_team_abbr"),
            "opponent_team_name": game_info.get("opponent_team_name") if game_info else None,
            "opponent_team_abbr": game_info.get("opponent_team_abbr") if game_info else None,
            # Prefer depth_chart_pos (specific: PG, SG, SF, PF, C) over position (generic: G, F, C)
            "position": nba_player.get("depth_chart_pos") or nba_player.get("position"),
            "jersey_number": nba_player.get("jersey_number"),
            "game_logs": game_logs if game_logs else None,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            
            # ======= NEW: Denormalized fields to avoid JOINs in RPC =======
            # Use database name first, with multiple fallbacks
            "player_name": (
                nba_player.get("name")
                or odds_line.get("player_name")
                # Fallback: construct from first_name + last_name
                or (f"{nba_player.get('first_name', '')} {nba_player.get('last_name', '')}".strip() if nba_player.get("first_name") else None)
            ),
            "player_depth_chart_pos": nba_player.get("depth_chart_pos"),
            # Team colors from cache
            "primary_color": _TEAMS_CACHE.get(team_id, {}).get("primary_color"),
            "secondary_color": _TEAMS_CACHE.get(team_id, {}).get("secondary_color"),
            # Game info
            "home_team_name": game_info.get("home_team_name") if game_info else None,
            "away_team_name": game_info.get("away_team_name") if game_info else None,
            "game_status": game_info.get("game_status", "Scheduled") if game_info else None,
            # DVP (Defense vs Position) matchup data
            "dvp_rank": dvp_rank,  # 1-30: 1=tough defense, 30=easy matchup
            "dvp_label": dvp_label,  # "tough", "neutral", or "favorable"
        }
        
        profiles_to_upsert.append(profile)
        
        # Log progress every 100 players
        if i % 100 == 0:
            logger.info(f"[{i}/{len(odds_lines)}] Processed...")
    
    # Step 7: Deduplicate profiles before upserting
    # Key: (player_id, market, game_id) - keep the last one (most recent)
    unique_profiles = {}
    for profile in profiles_to_upsert:
        key = (
            profile["player_id"],
            profile["market"],
            profile.get("game_id") or profile.get("event_id"),
        )
        unique_profiles[key] = profile
    
    deduped_profiles = list(unique_profiles.values())
    logger.info(f"\n📤 Upserting {len(deduped_profiles)} profiles (deduped from {len(profiles_to_upsert)})...")
    success = batch_upsert_profiles(sb_client, deduped_profiles, dry_run)
    stats["success"] = success
    stats["failed"] = len(profiles_to_upsert) - success
    
    # Step 8: Capture closing lines to staging table (for today's games)
    # This data will be merged into box scores after games complete
    staging_count = capture_closing_lines_to_staging(sb_client, deduped_profiles, dry_run)
    stats["staging_captured"] = staging_count
    
    # Step 9: Backfill denormalized fields for records not in Redis
    # (catches records where odds were removed but profile still exists)
    backfill_count = backfill_denormalized_fields(sb_client, dry_run)
    stats["backfilled"] = backfill_count
    
    # Summary
    logger.info("=" * 70)
    logger.info("HIT RATE CALCULATION SUMMARY")
    logger.info("=" * 70)
    logger.info(f"Total Lines Processed: {stats['processed']}")
    logger.info(f"  ✅ Success: {stats['success']}")
    logger.info(f"  ❌ Failed: {stats['failed']}")
    logger.info(f"  ⏭️  Skipped: {stats['skipped']}")
    logger.info(f"  📋 Staging Captured: {stats.get('staging_captured', 0)}")
    logger.info(f"  🔄 Backfilled: {stats.get('backfilled', 0)}")
    logger.info("=" * 70)
    
    return stats


# ============================================================
# SCHEDULED GAMES & PREVIEW PROFILES
# ============================================================

# Cache for games by date
_GAMES_BY_DATE_CACHE: Dict[str, List[Dict]] = {}  # date -> list of games


def get_games_for_dates(sb_client: Client, dates: List[str]) -> Dict[str, List[Dict]]:
    """
    Fetch games for specific dates.
    Returns: {date: [game1, game2, ...]}
    """
    global _GAMES_BY_DATE_CACHE
    
    logger.info(f"📅 Fetching games for dates: {dates}")
    
    response = sb_client.table("nba_games_hr") \
        .select("*") \
        .in_("game_date", dates) \
        .execute()
    
    # Group by date
    for game in response.data:
        date = game["game_date"]
        if date not in _GAMES_BY_DATE_CACHE:
            _GAMES_BY_DATE_CACHE[date] = []
        _GAMES_BY_DATE_CACHE[date].append(game)
    
    logger.info(f"✅ Found {len(response.data)} games across {len(_GAMES_BY_DATE_CACHE)} dates")
    return _GAMES_BY_DATE_CACHE


def get_roster_players_for_teams(sb_client: Client, team_ids: List[int]) -> List[Dict]:
    """
    Get all active players on specified teams.
    Returns list of player records.
    """
    logger.info(f"📋 Fetching rosters for {len(team_ids)} teams...")
    
    response = sb_client.table("nba_players_hr") \
        .select("*") \
        .in_("team_id", team_ids) \
        .eq("status", "active") \
        .execute()
    
    logger.info(f"✅ Found {len(response.data)} active players on rosters")
    return response.data


def build_preview_profile(
    player: Dict,
    market: str,
    game_info: Dict,
    box_scores: pd.DataFrame,
    season_averages: Dict[str, float],
    game_logs: List[Dict],
    stat_column: str,
    fallback_line: Optional[float] = None,
    fallback_source: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Build a preview profile for a player without odds.
    If a fallback line is provided, hit rates are calculated against it.
    """
    player_id = player["nba_player_id"]
    team_id = player.get("team_id")
    
    # Check back-to-back
    is_back_to_back = False
    if game_info and len(box_scores) > 0:
        last_game_date = box_scores.iloc[0].get("game_date")
        upcoming_date = game_info.get("game_date")
        if last_game_date and upcoming_date:
            try:
                last = datetime.fromisoformat(str(last_game_date)).date()
                upcoming = datetime.fromisoformat(str(upcoming_date)).date()
                is_back_to_back = (upcoming - last).days == 1
            except:
                pass
    
    # Get averages from cache (these are still valid without a line)
    season_avg = season_averages.get(f"{player_id}_{stat_column}")
    
    # Calculate averages from box scores
    last_5_avg = None
    last_10_avg = None
    last_20_avg = None
    
    if not box_scores.empty and stat_column in box_scores.columns:
        valid_scores = box_scores[stat_column].dropna()
        if len(valid_scores) >= 5:
            last_5_avg = round(valid_scores.head(5).mean(), 2)
        if len(valid_scores) >= 10:
            last_10_avg = round(valid_scores.head(10).mean(), 2)
        if len(valid_scores) >= 20:
            last_20_avg = round(valid_scores.head(20).mean(), 2)
        if len(valid_scores) > 0:
            season_avg = round(valid_scores.mean(), 2)
    
    line = fallback_line
    line_quality = None
    source_book = None
    has_live_odds = False
    
    # If we have a fallback line, calculate hit rates against it
    hit_rates = {
        "last_5_pct": None, "last_10_pct": None, "last_20_pct": None,
        "last_5_avg": None, "last_10_avg": None, "last_20_avg": None,
        "season_pct": None, "season_avg": season_avg, "hit_streak": None,
        "h2h_pct": None, "h2h_avg": None, "h2h_games": 0,
    }
    
    if line is not None:
        opponent_team_id = game_info.get("opponent_team_id") if game_info else None
        hit_rates = calculate_hit_rates(box_scores, stat_column, line, opponent_team_id)
        line_quality = "estimated"
        source_book = fallback_source or "last_known"
    
    return {
        "player_id": player_id,
        "team_id": team_id,
        "market": market,
        "line": line,
        "event_id": None,
        "odds_selection_id": None,
        "over_price": None,
        "under_price": None,
        "over_price_decimal": None,
        "under_price_decimal": None,
        "book_count": 0,
        "line_quality": line_quality,
        "opponent_team_id": game_info.get("opponent_team_id") if game_info else None,
        "game_id": game_info.get("game_id") if game_info else None,
        "game_date": game_info.get("game_date") if game_info else None,
        "home_away": game_info.get("home_away") if game_info else None,
        "is_back_to_back": is_back_to_back,
        "national_broadcast": game_info.get("national_broadcast") if game_info else None,
        "is_primetime": game_info.get("is_primetime", False) if game_info else False,
        # Hit rate percentages (if we have a fallback line)
        "last_5_pct": hit_rates.get("last_5_pct"),
        "last_10_pct": hit_rates.get("last_10_pct"),
        "last_20_pct": hit_rates.get("last_20_pct"),
        "season_pct": hit_rates.get("season_pct"),
        "hit_streak": hit_rates.get("hit_streak"),
        # Averages ARE included (valuable even without odds)
        "last_5_avg": last_5_avg,
        "last_10_avg": last_10_avg,
        "last_20_avg": last_20_avg,
        "season_avg": hit_rates.get("season_avg"),
        # H2H (only if fallback line is present)
        "h2h_pct": hit_rates.get("h2h_pct"),
        "h2h_avg": hit_rates.get("h2h_avg"),
        "h2h_games": hit_rates.get("h2h_games", 0),
        "spread": game_info.get("spread") if game_info else None,
        "total": game_info.get("total") if game_info else None,
        "injury_status": player.get("injury_status"),
        "injury_notes": player.get("injury_notes"),
        "team_name": player.get("odds_team_name"),
        "team_abbr": player.get("odds_team_abbr"),
        "opponent_team_name": game_info.get("opponent_team_name") if game_info else None,
        "opponent_team_abbr": game_info.get("opponent_team_abbr") if game_info else None,
        "position": player.get("depth_chart_pos") or player.get("position"),
        "jersey_number": player.get("jersey_number"),
        "game_logs": game_logs if game_logs else None,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "source_book": source_book,
        "has_live_odds": has_live_odds,
    }


def create_preview_profiles(
    sb_client: Client,
    dates: List[str],
    markets: List[str],
    season_averages: Dict[str, float],
    box_scores_dict: Dict[int, pd.DataFrame],
    existing_player_game_markets: set,  # Set of (player_id, market, game_id) tuples already processed
    fast_mode: bool = False,
    recent_lines: Optional[Dict[Tuple[int, str], Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Create preview profiles for players on scheduled games who don't have odds.
    
    Args:
        dates: List of dates to create profiles for (e.g., ["2024-11-29", "2024-11-30"])
        markets: List of markets to create profiles for
        existing_player_game_markets: Set of (player_id, market, game_id) already processed
    """
    profiles = []
    
    # Get games for dates
    games_by_date = get_games_for_dates(sb_client, dates)
    
    all_games = []
    for date_games in games_by_date.values():
        all_games.extend(date_games)
    
    if not all_games:
        logger.info("No games found for preview profiles")
        return profiles
    
    # Get unique team IDs
    team_ids = set()
    for game in all_games:
        team_ids.add(game["home_team_id"])
        team_ids.add(game["away_team_id"])
    
    # Get roster players
    roster_players = get_roster_players_for_teams(sb_client, list(team_ids))
    
    # Update players cache with roster players
    for player in roster_players:
        if player.get("nba_player_id"):
            _PLAYERS_BY_ID_CACHE[player["nba_player_id"]] = player
    
    # Build game info lookup - support multiple games per team (back-to-backs)
    team_games_lookup = defaultdict(list)  # team_id -> [game_info, game_info, ...]
    for game in all_games:
        home_team_id = game["home_team_id"]
        away_team_id = game["away_team_id"]
        
        team_games_lookup[home_team_id].append({
            "game_id": game["game_id"],
            "game_date": game["game_date"],
            "opponent_team_id": away_team_id,
            "opponent_team_name": game.get("away_team_name"),
            "opponent_team_abbr": game.get("away_team_tricode"),
            "is_home": True,
            "home_away": "H",
            "spread": game.get("home_spread"),
            "total": game.get("total_points"),
            "national_broadcast": game.get("national_broadcast"),
            "is_primetime": game.get("is_primetime", False),
        })
        
        team_games_lookup[away_team_id].append({
            "game_id": game["game_id"],
            "game_date": game["game_date"],
            "opponent_team_id": home_team_id,
            "opponent_team_name": game.get("home_team_name"),
            "opponent_team_abbr": game.get("home_team_tricode"),
            "is_home": False,
            "home_away": "A",
            "spread": game.get("away_spread"),
            "total": game.get("total_points"),
            "national_broadcast": game.get("national_broadcast"),
            "is_primetime": game.get("is_primetime", False),
        })
    
    # Fetch box scores for players we don't have yet
    missing_player_ids = [p["nba_player_id"] for p in roster_players if p["nba_player_id"] not in box_scores_dict]
    if missing_player_ids:
        logger.info(f"📦 Fetching box scores for {len(missing_player_ids)} additional roster players...")
        additional_box_scores = batch_fetch_box_scores(sb_client, missing_player_ids)
        box_scores_dict.update(additional_box_scores)
        
        # Update season averages
        additional_averages = batch_calculate_season_averages(additional_box_scores)
        season_averages.update(additional_averages)
    
    # Create profiles for each player/market combination
    logger.info(f"📝 Creating preview profiles for {len(roster_players)} players × {len(markets)} markets...")
    
    created_count = 0
    skipped_existing = 0
    
    for player in roster_players:
        player_id = player["nba_player_id"]
        team_id = player.get("team_id")
        
        if not team_id or team_id not in team_games_lookup:
            continue
        
        # Get ALL games for this team (handles back-to-backs)
        team_games = team_games_lookup[team_id]
        box_scores = box_scores_dict.get(player_id, pd.DataFrame())
        
        # Skip if no box scores for this player
        if box_scores.empty:
            continue
        
        # Create profiles for EACH game the team is playing
        for game_info in team_games:
            game_id = game_info.get("game_id")
            
            for market in markets:
                # Skip if already processed (has odds)
                key = (player_id, market, game_id)
                if key in existing_player_game_markets:
                    skipped_existing += 1
                    continue
                
                stat_column = MARKET_TO_COLUMN.get(market)
                if not stat_column:
                    continue
                
                # Build game logs
                if fast_mode:
                    game_logs = build_simple_game_logs(box_scores, stat_column, limit=20)
                else:
                    game_logs = build_enriched_game_logs(
                        sb_client, box_scores, market, stat_column, player_id, season_averages, limit=20
                    )
                
                # Determine fallback line (recent last-known, else season avg)
                fallback_line = None
                fallback_source = None
                if recent_lines:
                    recent_key = (player_id, market)
                    recent = recent_lines.get(recent_key)
                    if recent and recent.get("line") is not None:
                        fallback_line = float(recent["line"])
                        fallback_source = "last_known"
                
                if fallback_line is None and season_averages.get(f"{player_id}_{stat_column}") is not None:
                    fallback_line = round_to_half(season_averages[f"{player_id}_{stat_column}"])
                    fallback_source = "season_avg"
                
                # Create preview profile
                profile = build_preview_profile(
                    player=player,
                    market=market,
                    game_info=game_info,
                    box_scores=box_scores,
                    season_averages=season_averages,
                    game_logs=game_logs,
                    stat_column=stat_column,
                    fallback_line=fallback_line,
                    fallback_source=fallback_source,
                )
                
                profiles.append(profile)
                created_count += 1
    
    logger.info(f"✅ Created {created_count} preview profiles (skipped {skipped_existing} with existing odds)")
    return profiles


# ============================================================
# CLI
# ============================================================

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Calculate NBA hit rates (OPTIMIZED)")
    parser.add_argument("--market", help="Filter by specific market")
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing")
    parser.add_argument("--fast", action="store_true", help="Fast mode: skip detailed game logs")
    parser.add_argument("--include-tomorrow", action="store_true", help="Include tomorrow's games (preview profiles)")
    parser.add_argument("--preview-only", action="store_true", help="Only create preview profiles (no odds required)")
    parser.add_argument("--all", action="store_true", dest="include_all", 
                        help="Include everything: today with/without odds + tomorrow preview profiles")
    parser.add_argument("--debug-player", help="Debug: dump candidate lines for a specific player name (exact match)")
    parser.add_argument("--debug-market", help="Debug: limit candidate line dump to a specific market")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    
    # --all flag enables both today preview + tomorrow
    include_today_preview = args.include_all or args.preview_only
    include_tomorrow = args.include_all or args.include_tomorrow
    skip_odds = args.preview_only  # Only skip odds processing if explicitly preview-only
    
    logger.info("=" * 70)
    logger.info("NBA Hit Rate Profile Calculator (OPTIMIZED)")
    logger.info(f"📊 Target table: {HITRATE_PROFILES_TABLE}")
    logger.info("=" * 70)
    logger.info(f"Mode: {'DRY RUN' if args.dry_run else 'LIVE UPDATE'}")
    logger.info(f"Fast Mode: {args.fast}")
    logger.info(f"Market Filter: {args.market or 'ALL'}")
    logger.info(f"Include All: {args.include_all}")
    logger.info(f"Include Tomorrow: {include_tomorrow}")
    logger.info(f"Include Today Preview: {include_today_preview}")
    logger.info(f"Preview Only: {args.preview_only}")
    logger.info(f"Time: {datetime.now(timezone.utc).isoformat()}")
    logger.info("=" * 70)
    
    redis_client = get_redis_client()
    sb_client = supabase_client()
    
    import time
    start_time = time.time()
    
    total_success = 0
    total_preview = 0
    
    # Step 1: Process players with odds (unless preview-only)
    if not skip_odds:
        stats = calculate_all_hit_rates_optimized(
            redis_client,
            sb_client,
            market_filter=args.market,
            dry_run=args.dry_run,
            fast_mode=args.fast,
            debug_player=args.debug_player,
            debug_market=args.debug_market,
        )
        total_success = stats['success']
    else:
        # Still need to populate caches
        populate_players_cache(sb_client)
        populate_teams_cache(sb_client)  # Team colors for denormalization
        populate_dvp_cache(sb_client)  # DVP data for matchup analysis
        populate_upcoming_games_cache(sb_client)
        populate_event_to_game_cache(sb_client)
    
    # Step 2: Create preview profiles (today without odds + tomorrow)
    if include_today_preview or include_tomorrow:
        logger.info("\n" + "=" * 70)
        logger.info("CREATING PREVIEW PROFILES")
        logger.info("=" * 70)
        
        # Determine dates
        today = datetime.now(timezone.utc).date()
        tomorrow = today + timedelta(days=1)
        
        dates_to_process = []
        if include_today_preview:
            # Include today for players without odds (injured, no lines yet)
            dates_to_process.append(today.isoformat())
        if include_tomorrow:
            dates_to_process.append(tomorrow.isoformat())
        
        logger.info(f"📅 Processing dates: {dates_to_process}")
        
        # Determine markets
        if args.market:
            markets = [args.market]
        else:
            markets = list(MARKET_TO_COLUMN.keys())
        
        # Get existing profiles to avoid duplicates
        # (profiles that already have odds from step 1)
        existing_combos = set()
        if not skip_odds:
            # Fetch today's profiles we just created (ones with odds)
            try:
                response = sb_client.table(HITRATE_PROFILES_TABLE) \
                    .select("player_id,market,game_id") \
                    .gte("game_date", today.isoformat()) \
                    .not_.is_("line", "null") \
                    .execute()
                
                for row in response.data:
                    if row.get("game_id"):
                        existing_combos.add((row["player_id"], row["market"], row["game_id"]))
                
                logger.info(f"📋 Found {len(existing_combos)} existing profiles with odds")
            except Exception as e:
                logger.warning(f"Could not fetch existing profiles: {e}")
        
        # Batch fetch box scores for all players we'll need
        box_scores_dict = {}
        season_averages = {}
        
        # Re-fetch if needed (preview-only mode doesn't run the main calc first)
        if skip_odds:
            # Need to build box_scores_dict from scratch
            all_player_ids = list(_PLAYERS_BY_ID_CACHE.keys())[:500]  # Limit for now
            box_scores_dict = batch_fetch_box_scores(sb_client, all_player_ids)
            season_averages = batch_calculate_season_averages(box_scores_dict)
        
        # Create preview profiles
        preview_profiles = create_preview_profiles(
            sb_client=sb_client,
            dates=dates_to_process,
            markets=markets,
            season_averages=season_averages,
            box_scores_dict=box_scores_dict,
            existing_player_game_markets=existing_combos,
            fast_mode=args.fast,
            recent_lines=fetch_recent_lines_from_db(sb_client, FALLBACK_LINE_MAX_DAYS),
        )
        
        if preview_profiles:
            # Deduplicate
            unique_profiles = {}
            for profile in preview_profiles:
                key = (profile["player_id"], profile["market"], profile.get("game_id"))
                unique_profiles[key] = profile
            
            deduped = list(unique_profiles.values())
            logger.info(f"📤 Upserting {len(deduped)} preview profiles...")
            
            preview_success = batch_upsert_profiles(sb_client, deduped, args.dry_run)
            total_preview = preview_success
    
    elapsed = time.time() - start_time
    
    logger.info("\n" + "=" * 70)
    logger.info(f"✅ Completed in {elapsed:.1f} seconds")
    logger.info(f"   {total_success} profiles with odds")
    logger.info(f"   {total_preview} preview profiles (no odds)")
    logger.info(f"   {total_success + total_preview} total profiles")
    logger.info("=" * 70)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.warning("\n⚠️  Interrupted by user")
        sys.exit(1)
    except Exception as exc:
        logger.exception(f"❌ Failed: {exc}")
        sys.exit(1)
