#!/usr/bin/env python3
"""
NBA SSE Consumer for OddsBlaze Push Feed (Granular Key Architecture)

Key Structure: odds:{sport}:{event_id}:{market}:{book}
Each key contains all selections for that event/market/book combination.

This matches:
- How the push feed delivers data
- How sportsbooks organize markets
- Efficient queries for Odds Screen and Edge Finder

Usage:
    python sse_consumer_nba.py
    python sse_consumer_nba.py --flush-interval 10
    python sse_consumer_nba.py --dry-run --debug
"""

import os
import sys
import json
import time
import redis
import hashlib
import argparse
import logging
import threading
from datetime import datetime, timezone
from typing import Dict, Any, Optional, Set, List
from dotenv import load_dotenv

# SSE client - install with: pip install sseclient
import sseclient
import requests

# =============================================================================
# Configuration
# =============================================================================

load_dotenv()

SPORT = "nba"
LEAGUE = "nba"

# SSE Stream URL
STREAM_BASE_URL = "https://stream.oddsblaze.com/"
ODDSBLAZE_STREAM_KEY = os.environ["ODDSBLAZE_STREAM_KEY"]

# Redis configuration (Upstash)
UPSTASH_URL = os.environ.get("UPSTASH_REDIS_REST_URL", "")
UPSTASH_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")

# Parse Upstash URL to get host
REDIS_HOST = UPSTASH_URL.replace("https://", "").split(":")[0] if UPSTASH_URL else "localhost"
REDIS_PORT = 6379
REDIS_PASSWORD = UPSTASH_TOKEN if UPSTASH_TOKEN else None

# Supabase configuration (line movement persistence)
SUPABASE_URL = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL") or ""
SUPABASE_KEY = (
    os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    or os.getenv("SUPABASE_KEY")
    or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
    or os.getenv("ANON_KEY")
    or ""
)
ENABLE_LINE_MOVEMENT_WRITES = os.getenv("ENABLE_LINE_MOVEMENT_WRITES", "true").lower() == "true"
LINE_MOVEMENT_BATCH_SIZE = int(os.getenv("LINE_MOVEMENT_BATCH_SIZE", "500"))
LINE_MOVEMENT_REQUEST_TIMEOUT = float(os.getenv("LINE_MOVEMENT_REQUEST_TIMEOUT", "10"))

# Key patterns
# odds:{sport}:{event_id}:{market}:{book} → Hash with all selections
KEY_PREFIX = f"odds:{SPORT}"

# Event metadata key
# events:{sport}:{event_id} → JSON with teams, date, live status
EVENTS_KEY_PREFIX = f"events:{SPORT}"

# Active events index (SET of event_ids for fast lookups)
# active_events:{sport} → SET of event_ids
ACTIVE_EVENTS_KEY = f"active_events:{SPORT}"

# Hitrate key for hit rate calculator (v2 to not interrupt production)
# Hash: stable_key -> JSON with consolidated odds data
# DEPRECATED: Will be removed once Props Discovery indexes are validated
HITRATE_KEY = f"hitrate:{SPORT}:v2"

# Flag to disable old hitrate key writes (set to True after validating Props Discovery indexes)
# Once True, the hitrate:nba:v2 key will no longer be written to
DISABLE_HITRATE_V2_WRITES = False

# =============================================================================
# NEW: Index Keys for Props Discovery
# =============================================================================
# These lightweight index keys enable fast lookups without scanning large blobs

# Index: which books have a selection (SET of book names)
# oddsidx:nba:{event_id}:{market}:{sel_key} → SET ["fanduel", "draftkings", ...]
ODDSIDX_PREFIX = f"oddsidx:{SPORT}"

# Best odds snapshot per selection (JSON with best price)
# bestodds:nba:{event_id}:{market}:{sel_key} → JSON {best_book, best_price, ...}
BESTODDS_PREFIX = f"bestodds:{SPORT}"

# Primary line pointer per player/market (canonical line for hit rates)
# primaryline:nba:{event_id}:{market}:{player_id} → JSON {sel_key, line, source_book, ...}
PRIMARYLINE_PREFIX = f"primaryline:{SPORT}"

# =============================================================================
# NEW: Line Ladder Index Keys (for expanded/details view)
# =============================================================================
# These enable the frontend to show all lines + all books for a player/market

# Lines index: all available lines for a player/market (ZSET for sorted lines)
# linesidx:nba:{event_id}:{market}:{player_id} → ZSET {score=line, member=line}
LINESIDX_PREFIX = f"linesidx:{SPORT}"

# Books index per line: which books offer a specific line (SET of books)
# booksidx:nba:{event_id}:{market}:{player_id}:{line} → SET ["fanduel", "draftkings", ...]
BOOKSIDX_PREFIX = f"booksidx:{SPORT}"

# Book priority for primary line selection (first available wins)
BOOK_PRIORITY = ["fanduel", "draftkings", "betmgm", "caesars", "hard-rock", "bet365"]

# =============================================================================
# Edge Calculation Filters
# =============================================================================
# Books to EXCLUDE from best odds / edge calculations
# These are prediction markets or have non-standard odds formats
EXCLUDED_BOOKS_FOR_EDGE = {
    "polymarket",
    "kalshi",
    "predictit",
}

# Odds thresholds - exclude extreme odds from best price calculations
# Standard sportsbook odds rarely go beyond -500/+500 for player props
MAX_NEGATIVE_ODDS = -500  # Exclude odds more negative than this (e.g., -9900)
MAX_POSITIVE_ODDS = 500   # Exclude odds more positive than this (e.g., +9900)

def is_valid_odds_for_edge(price: int, book: str) -> bool:
    """
    Check if odds should be included in edge/best price calculations.
    Returns False for prediction markets and extreme odds.
    """
    # Exclude specific books
    if book.lower() in EXCLUDED_BOOKS_FOR_EDGE:
        return False
    
    # Exclude extreme odds
    if price < MAX_NEGATIVE_ODDS or price > MAX_POSITIVE_ODDS:
        return False
    
    return True

# Pub/Sub channel
UPDATE_CHANNEL = f"odds_updates:{SPORT}"

# Excluded sportsbooks (regional variants we don't need - reduces Redis usage)
EXCLUDED_BOOKS = {
    # BetMGM regional variants
    "betmgm-michigan", "betmgm-arizona", "betmgm-colorado", "betmgm-new-jersey",
    "betmgm-pennsylvania", "betmgm-virginia", "betmgm-west-virginia", "betmgm-indiana",
    "betmgm-iowa", "betmgm-louisiana", "betmgm-tennessee", "betmgm-wyoming",
    # Hard Rock regional variants
    "hard-rock-indiana", "hard-rock-illinois", "hard-rock-arizona", "hard-rock-virginia",
    "hard-rock-tennessee", "hard-rock-ohio",
    # FanDuel regional variants (if any)
    "fanduel-michigan", "fanduel-arizona",
    # DraftKings regional variants (if any)
    "draftkings-michigan", "draftkings-arizona",
    # Caesars regional variants
    "caesars-michigan", "caesars-arizona", "caesars-virginia",
}

# TTL settings (seconds)
KEY_TTL_PREGAME = 86400  # 24 hours for pregame
KEY_TTL_LIVE = 3600      # 1 hour for live events

# Flush settings
DEFAULT_FLUSH_INTERVAL = 10  # Seconds between Redis flushes

# Reconnection settings
INITIAL_RETRY_DELAY = 5
MAX_RETRY_DELAY = 60
RETRY_MULTIPLIER = 2

# Logging setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger(__name__)

# =============================================================================
# Market Mapping (OddsBlaze market names -> our internal names)
# =============================================================================

MARKET_MAP = {
    # Points
    "Player Points": "player_points",
    "Player Points Over/Under": "player_points",
    "Points": "player_points",
    
    # Rebounds
    "Player Rebounds": "player_rebounds",
    "Player Rebounds Over/Under": "player_rebounds",
    "Rebounds": "player_rebounds",
    
    # Assists
    "Player Assists": "player_assists",
    "Player Assists Over/Under": "player_assists",
    "Assists": "player_assists",
    
    # Threes (use player_threes_made to match existing database)
    "Player Threes": "player_threes_made",
    "Player Threes Made": "player_threes_made",
    "Player 3-Pointers Made": "player_threes_made",
    "3-Pointers Made": "player_threes_made",
    "Three Pointers Made": "player_threes_made",
    
    # Steals
    "Player Steals": "player_steals",
    "Steals": "player_steals",
    
    # Blocks
    "Player Blocks": "player_blocks",
    "Blocks": "player_blocks",
    
    # Turnovers
    "Player Turnovers": "player_turnovers",
    "Turnovers": "player_turnovers",
    
    # Combos - use full names to match MARKET_TO_COLUMN in calculate_hit_rates_optimized.py
    "Player Pts + Reb + Ast": "player_points_rebounds_assists",
    "Player Points + Rebounds + Assists": "player_points_rebounds_assists",
    "Pts+Rebs+Asts": "player_points_rebounds_assists",
    "PRA": "player_points_rebounds_assists",
    
    "Player Pts + Reb": "player_points_rebounds",
    "Player Points + Rebounds": "player_points_rebounds",
    "Pts+Rebs": "player_points_rebounds",
    
    "Player Pts + Ast": "player_points_assists",
    "Player Points + Assists": "player_points_assists",
    "Pts+Asts": "player_points_assists",
    
    "Player Reb + Ast": "player_rebounds_assists",
    "Player Rebounds + Assists": "player_rebounds_assists",
    "Rebs+Asts": "player_rebounds_assists",
    
    "Player Blks + Stls": "player_blocks_steals",
    "Player Blocks + Steals": "player_blocks_steals",
    "Blks+Stls": "player_blocks_steals",
    
    # Fantasy Points
    "Player Fantasy Score": "player_fantasy",
    "Fantasy Points": "player_fantasy",
    
    # Double/Triple Doubles
    "Double Double": "player_double_double",
    "Triple Double": "player_triple_double",
    
    # First Field Goal / First Basket (same thing in NBA)
    "First Field Goal": "first_field_goal",
    "First Basket": "first_field_goal",
    "First Basket Scorer": "first_field_goal",
    "First Field Goal Scorer": "first_field_goal",
    
    # TD Scorer (typically NFL/CFB but may appear)
    "First TD Scorer": "player_first_td",
    "Anytime TD Scorer": "player_anytime_td",
    
    # Game Lines
    "Spread": "game_spread",
    "Point Spread": "game_spread",
    "Moneyline": "game_moneyline",
    "Money Line": "game_moneyline",
    "Total": "game_total",
    "Over/Under": "game_total",
    "Game Total": "game_total",
    
    # Team Props
    "Team Total": "team_total",
    "Team Total Points": "team_total",
    "1st Half Spread": "game_1h_spread",
    "1st Half Total": "game_1h_total",
    "1st Half Moneyline": "game_1h_moneyline",
    "1st Quarter Spread": "game_1q_spread",
    "1st Quarter Total": "game_1q_total",
    "1st Quarter Moneyline": "game_1q_moneyline",
    
    # Team First Basket / Field Goal (consolidate home/away into team_*)
    "Home Team First Basket": "team_first_basket",
    "Away Team First Basket": "team_first_basket",
    "Home Team First Field Goal": "team_first_basket",
    "Away Team First Field Goal": "team_first_basket",
    "Team First Basket": "team_first_basket",
    "Team First Field Goal": "team_first_basket",
    
    # Team Race To (consolidate home/away)
    "Home Team Race To 10": "team_race_to_10",
    "Away Team Race To 10": "team_race_to_10",
    "Home Team Race To 15": "team_race_to_15",
    "Away Team Race To 15": "team_race_to_15",
    "Home Team Race To 20": "team_race_to_20",
    "Away Team Race To 20": "team_race_to_20",
    "Home Team Race To 25": "team_race_to_25",
    "Away Team Race To 25": "team_race_to_25",
    
    # Team Totals (consolidate home/away)
    "Home Team Total": "team_total",
    "Away Team Total": "team_total",
    "Home Team Total Points": "team_total",
    "Away Team Total Points": "team_total",
    
    # Minutes
    "Player Minutes": "player_minutes",
    "Minutes": "player_minutes",
    
    # FGM / FGA
    "Player Field Goals Made": "player_fgm",
    "Field Goals Made": "player_fgm",
    "Player Field Goals Attempted": "player_fga",
    
    # Free Throws
    "Player Free Throws Made": "player_ftm",
    "Free Throws Made": "player_ftm",
}

# =============================================================================
# Utility Functions
# =============================================================================

def american_to_decimal(american: str) -> float:
    """Convert American odds to decimal odds."""
    try:
        odds = int(american.replace("+", ""))
        if odds > 0:
            return round(1 + (odds / 100), 4)
        else:
            return round(1 + (100 / abs(odds)), 4)
    except (ValueError, TypeError):
        return 0.0


def normalize_market(raw_market: str) -> str:
    """
    Normalize OddsBlaze market name to our internal format.
    If market is in MARKET_MAP, use the normalized name.
    Otherwise, create a normalized key from the raw market name.
    This ensures we capture ALL markets, even new ones.
    """
    if raw_market in MARKET_MAP:
        return MARKET_MAP[raw_market]
    
    # Fallback: convert to lowercase, replace spaces with underscores
    # "Player First Basket" -> "player_first_basket"
    # "Team Total Points" -> "team_total_points"
    normalized = raw_market.lower().replace(" ", "_").replace("-", "_")
    # Remove any special characters
    normalized = "".join(c for c in normalized if c.isalnum() or c == "_")
    
    # Consolidate home/away team markets into team_* (team name in selection identifies which team)
    # "home_team_first_basket" -> "team_first_basket"
    # "away_team_race_to_10" -> "team_race_to_10"
    if normalized.startswith("home_team_"):
        normalized = "team_" + normalized[10:]  # Remove "home_team_" prefix
    elif normalized.startswith("away_team_"):
        normalized = "team_" + normalized[10:]  # Remove "away_team_" prefix
    
    return normalized


def normalize_book(raw_book: str) -> str:
    """Normalize sportsbook name to lowercase."""
    return raw_book.lower().replace(" ", "-").replace("_", "-")


def make_selection_key(player_name: str, side: str, line: float) -> str:
    """Create a selection key for hash field: player|side|line"""
    # Normalize player name: lowercase, replace spaces with underscores
    normalized_name = player_name.lower().replace(" ", "_").replace(".", "").replace("'", "")
    return f"{normalized_name}|{side}|{line}"


def make_redis_key(event_id: str, market: str, book: str) -> str:
    """Create Redis key: odds:{sport}:{event_id}:{market}:{book}"""
    return f"{KEY_PREFIX}:{event_id}:{market}:{book}"


def compute_checksum(data: dict) -> str:
    """Compute MD5 checksum for change detection."""
    return hashlib.md5(json.dumps(data, sort_keys=True).encode()).hexdigest()


def build_stable_key(event_id: str, entity: str, market: str) -> str:
    """
    Build a stable key for hit rate lookups (no line included).
    This key never changes when lines move.
    Must match the function in ingestor_nba_oddsblaze_v2.py
    """
    raw = f"{event_id}|{entity}|{market}"
    return hashlib.sha1(raw.encode()).hexdigest()


# =============================================================================
# NEW: Index Key Helpers for Props Discovery
# =============================================================================

def make_sel_key(player_id: str, side: str, line: float) -> str:
    """
    Create stable selection key: player_id:side:line
    
    This is the canonical identifier for a player+side+line combination.
    Uses OddsBlaze player UUID for consistency across books.
    
    Example: "885f7e22-26ab-5276-8277-684fe7836b:over:15.5"
    """
    return f"{player_id}:{side}:{line}"


def make_oddsidx_key(event_id: str, market: str, sel_key: str) -> str:
    """
    Create Redis key for odds index (SET of books).
    oddsidx:nba:{event_id}:{market}:{sel_key}
    """
    return f"{ODDSIDX_PREFIX}:{event_id}:{market}:{sel_key}"


def make_bestodds_key(event_id: str, market: str, sel_key: str) -> str:
    """
    Create Redis key for best odds snapshot.
    bestodds:nba:{event_id}:{market}:{sel_key}
    """
    return f"{BESTODDS_PREFIX}:{event_id}:{market}:{sel_key}"


def make_primaryline_key(event_id: str, market: str, player_id: str) -> str:
    """
    Create Redis key for primary line pointer.
    primaryline:nba:{event_id}:{market}:{player_id}
    """
    return f"{PRIMARYLINE_PREFIX}:{event_id}:{market}:{player_id}"


def make_linesidx_key(event_id: str, market: str, player_id: str) -> str:
    """
    Create Redis key for lines index (ZSET of available lines).
    linesidx:nba:{event_id}:{market}:{player_id}
    """
    return f"{LINESIDX_PREFIX}:{event_id}:{market}:{player_id}"


def make_booksidx_key(event_id: str, market: str, player_id: str, line: float) -> str:
    """
    Create Redis key for books index per line (SET of books offering this line).
    booksidx:nba:{event_id}:{market}:{player_id}:{line}
    """
    return f"{BOOKSIDX_PREFIX}:{event_id}:{market}:{player_id}:{line}"


def parse_american_odds(price_str: str) -> Optional[int]:
    """Parse American odds string to integer, returns None if invalid."""
    try:
        return int(price_str.replace("+", ""))
    except (ValueError, TypeError):
        return None


# =============================================================================
# Line Movement Persistence (Supabase)
# =============================================================================

def _coerce_iso_timestamp(value: Any) -> Optional[str]:
    """Normalize vendor timestamp to ISO 8601 UTC string when possible."""
    if value is None:
        return None

    # Epoch (seconds/ms)
    if isinstance(value, (int, float)):
        raw = float(value)
        if raw > 1e12:
            raw /= 1000.0
        try:
            return datetime.fromtimestamp(raw, tz=timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return None

    # ISO-like string
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        # Numeric string epoch
        if text.isdigit():
            return _coerce_iso_timestamp(int(text))
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc).isoformat()
        except ValueError:
            return None

    return None


def _extract_recorded_at(odd: dict, default_iso: str) -> str:
    """Pick best timestamp field from vendor payload; fall back to local now."""
    for key in ("timestamp", "updated", "updated_at", "updatedAt", "created_at", "createdAt", "ts"):
        ts = _coerce_iso_timestamp(odd.get(key))
        if ts:
            return ts
    return default_iso


def _chunked(rows: List[dict], size: int) -> List[List[dict]]:
    if size <= 0:
        size = 500
    return [rows[i:i + size] for i in range(0, len(rows), size)]


class LineMovementWriter:
    """Buffered writer for odds line movement tables in Supabase."""

    HISTORY_ENDPOINT = "/rest/v1/odds_history?on_conflict=market_id,recorded_at"
    SUMMARY_RPC_ENDPOINT = "/rest/v1/rpc/upsert_odds_movement_summary_batch"

    def __init__(self, dry_run: bool = False):
        self.dry_run = dry_run
        self.enabled = ENABLE_LINE_MOVEMENT_WRITES and bool(SUPABASE_URL and SUPABASE_KEY) and not dry_run
        self.lock = threading.Lock()
        self.pending_history: List[dict] = []
        self.pending_summary_rows: List[dict] = []
        self.last_price_by_market: Dict[str, int] = {}
        self.total_history_written = 0
        self.total_summary_upserts = 0
        self.total_errors = 0
        self.session = requests.Session()

        self.headers = {
            "apikey": SUPABASE_KEY,
            "Authorization": f"Bearer {SUPABASE_KEY}",
            "Content-Type": "application/json",
        }

        if ENABLE_LINE_MOVEMENT_WRITES and not self.enabled and not dry_run:
            logger.warning(
                "⚠️  Line movement writes enabled but Supabase creds missing; DB writes disabled. "
                "Expected SUPABASE_URL (or NEXT_PUBLIC_SUPABASE_URL) and "
                "SUPABASE_SERVICE_ROLE_KEY/SUPABASE_KEY/NEXT_PUBLIC_SUPABASE_ANON_KEY/ANON_KEY."
            )
        elif (
            self.enabled
            and (os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY") or os.getenv("ANON_KEY"))
            and not (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY"))
        ):
            logger.warning("Using ANON key for line movement writes; prefer SUPABASE_SERVICE_ROLE_KEY.")
        elif self.enabled:
            logger.info("📈 Line movement writer enabled (Supabase odds_history + odds_movement_summary)")

    def record_price_change(self, row: dict) -> None:
        if not self.enabled:
            return
        with self.lock:
            market_id = row["market_id"]
            price = row["price"]
            if self.last_price_by_market.get(market_id) == price:
                return
            self.last_price_by_market[market_id] = price
            if len(self.last_price_by_market) > 250000:
                # Safety valve for very long-running processes.
                self.last_price_by_market.clear()

            self.pending_history.append({
                "market_id": market_id,
                "sportsbook": row["sportsbook"],
                "event_id": row["event_id"],
                "market_type": row["market_type"],
                "selection_name": row["selection_name"],
                "selection_line": row["selection_line"],
                "price": price,
                "recorded_at": row["recorded_at"],
            })
            self.pending_summary_rows.append({
                "market_id": market_id,
                "event_id": row["event_id"],
                "sportsbook": row["sportsbook"],
                "market_type": row["market_type"],
                "selection_name": row["selection_name"],
                "selection_line": row["selection_line"],
                "price": price,
                "recorded_at": row["recorded_at"],
            })

    def flush(self) -> int:
        if not self.enabled:
            return 0

        with self.lock:
            if not self.pending_history and not self.pending_summary_rows:
                return 0
            history_rows = list(self.pending_history)
            summary_rows = list(self.pending_summary_rows)
            self.pending_history.clear()
            self.pending_summary_rows.clear()

        history_ok = self._flush_history(history_rows) if history_rows else True
        summary_ok = self._flush_summary(summary_rows) if summary_rows else True

        if not history_ok or not summary_ok:
            with self.lock:
                if not history_ok:
                    self.pending_history[0:0] = history_rows
                if not summary_ok:
                    self.pending_summary_rows[0:0] = summary_rows
            self.total_errors += 1
            return 0

        return len(history_rows) + len(summary_rows)

    def _flush_history(self, rows: List[dict]) -> bool:
        try:
            for batch in _chunked(rows, LINE_MOVEMENT_BATCH_SIZE):
                response = self.session.post(
                    f"{SUPABASE_URL}{self.HISTORY_ENDPOINT}",
                    headers={**self.headers, "Prefer": "resolution=ignore-duplicates,return=minimal"},
                    json=batch,
                    timeout=LINE_MOVEMENT_REQUEST_TIMEOUT,
                )
                if response.status_code >= 300:
                    logger.error(f"Line movement history insert failed ({response.status_code}): {response.text[:400]}")
                    return False
                self.total_history_written += len(batch)
            return True
        except Exception as exc:
            logger.error(f"Line movement history flush error: {exc}")
            return False

    def _flush_summary(self, rows: List[dict]) -> bool:
        try:
            for batch in _chunked(rows, LINE_MOVEMENT_BATCH_SIZE):
                response = self.session.post(
                    f"{SUPABASE_URL}{self.SUMMARY_RPC_ENDPOINT}",
                    headers={**self.headers, "Prefer": "return=minimal"},
                    json={"rows": batch},
                    timeout=LINE_MOVEMENT_REQUEST_TIMEOUT,
                )
                if response.status_code >= 300:
                    logger.error(f"Line movement summary upsert failed ({response.status_code}): {response.text[:400]}")
                    return False
                self.total_summary_upserts += len(batch)
            return True
        except Exception as exc:
            logger.error(f"Line movement summary flush error: {exc}")
            return False

    def get_stats(self) -> dict:
        with self.lock:
            return {
                "enabled": self.enabled,
                "pending_history": len(self.pending_history),
                "pending_summary": len(self.pending_summary_rows),
                "history_written": self.total_history_written,
                "summary_upserts": self.total_summary_upserts,
                "errors": self.total_errors,
            }


# =============================================================================
# State Manager - Granular Key Architecture
# =============================================================================

class GranularStateManager:
    """
    Manages odds state with granular keys:
    odds:{sport}:{event_id}:{market}:{book}
    
    Each key contains all selections for that event/market/book.
    Buffers updates and flushes to Redis in batches.
    
    Also maintains a consolidated hitrate key for the hit rate calculator:
    hitrate:{sport}:v2 → Hash of stable_key -> consolidated odds data
    """
    
    def __init__(self):
        # In-memory state: redis_key -> {selection_key: selection_data}
        self.keys: Dict[str, Dict[str, dict]] = {}
        
        # Checksums for change detection: redis_key -> checksum
        self.checksums: Dict[str, str] = {}
        
        # Dirty keys that need to be written
        self.dirty_keys: Set[str] = set()
        
        # Event metadata: event_id -> {is_live, teams, date}
        self.events: Dict[str, dict] = {}
        
        # Dirty events that need metadata written
        self.dirty_events: Set[str] = set()
        
        # Event checksums for change detection
        self.event_checksums: Dict[str, str] = {}
        
        # Hitrate data: (event_id, entity, market) -> aggregated data per book/line
        # Structure: { (eid, ent, mkt): { line: { book: {side: price, ...} } } }
        self.hitrate_data: Dict[tuple, Dict] = {}
        
        # Dirty hitrate keys
        self.dirty_hitrate: Set[tuple] = set()
        
        # Hitrate checksums
        self.hitrate_checksums: Dict[str, str] = {}
        
        # Reverse lookup: odd_id -> (redis_key, selection_key, player_name, market)
        # Used to quickly find and remove selections when locked=true arrives
        self.odd_id_lookup: Dict[str, tuple] = {}
        
        # =================================================================
        # NEW: Props Discovery Index Tracking
        # =================================================================
        
        # Odds index: (event_id, market, sel_key) -> set of books
        # Will be SADD'd to oddsidx:* keys on flush
        self.oddsidx_pending: Dict[tuple, Set[str]] = {}
        
        # Best odds cache: (event_id, market, sel_key) -> {best_book, best_price, ...}
        # Tracks best price across all books for each selection
        self.bestodds_cache: Dict[tuple, dict] = {}
        
        # Primary line cache: (event_id, market, player_id) -> {sel_key, line, source_book, ...}
        # Tracks canonical line per player based on book priority
        self.primaryline_cache: Dict[tuple, dict] = {}
        
        # =================================================================
        # NEW: Line Ladder Index Tracking (for expanded/details view)
        # =================================================================
        
        # Lines index: (event_id, market, player_id) -> set of lines
        # Will be ZADD'd to linesidx:* keys on flush (ZSET with line as score)
        self.linesidx_pending: Dict[tuple, Set[float]] = {}
        
        # Books index per line: (event_id, market, player_id, line) -> set of books
        # Will be SADD'd to booksidx:* keys on flush
        self.booksidx_pending: Dict[tuple, Set[str]] = {}
        
        # Dirty index keys that need flushing
        # Set of (type, key_tuple) where type is "oddsidx", "bestodds", "primaryline", "linesidx", or "booksidx"
        self.dirty_indexes: Set[tuple] = set()
        
        # Stats for indexes
        self.indexes_written = 0
        
        # Lock for thread safety
        self.lock = threading.Lock()
        
        # Stats
        self.total_flushes = 0
        self.total_commands = 0
        self.total_keys = 0
        self.hitrate_keys_written = 0
    
    def update_selection(
        self,
        event_id: str,
        market: str,
        book: str,
        selection_key: str,
        selection_data: dict,
        event_meta: dict
    ) -> bool:
        """
        Update a single selection within an event/market/book key.
        Also updates hitrate data for the hit rate calculator.
        Returns True if the key was marked dirty.
        """
        redis_key = make_redis_key(event_id, market, book)
        
        with self.lock:
            # Initialize key if needed
            if redis_key not in self.keys:
                self.keys[redis_key] = {}
            
            # Update selection
            self.keys[redis_key][selection_key] = selection_data
            
            # Store/update event metadata
            existing_event = self.events.get(event_id, {})
            if existing_event != event_meta:
                self.events[event_id] = event_meta
                self.dirty_events.add(event_id)
            
            # Mark as dirty
            self.dirty_keys.add(redis_key)
            
            return True
    
    def register_odd_id(
        self,
        odd_id: str,
        event_id: str,
        market: str,
        book: str,
        selection_key: str,
        player_name: str
    ):
        """
        Register an odd ID for reverse lookup.
        Called when storing a selection so we can find it later via locked=true.
        """
        if not odd_id:
            return
        
        redis_key = make_redis_key(event_id, market, book)
        with self.lock:
            self.odd_id_lookup[odd_id] = (redis_key, selection_key, player_name, market, event_id, book)
    
    def remove_by_odd_id(self, odd_id: str) -> bool:
        """
        Remove a selection by its odd ID (used when locked=true arrives with minimal data).
        Returns True if something was removed.
        """
        if not odd_id:
            return False
        
        with self.lock:
            if odd_id not in self.odd_id_lookup:
                logger.debug(f"Locked odd ID not found in lookup: {odd_id[:50]}...")
                return False
            
            redis_key, selection_key, player_name, market, event_id, book = self.odd_id_lookup[odd_id]
            
            # Remove from odds key
            removed = False
            if redis_key in self.keys and selection_key in self.keys[redis_key]:
                del self.keys[redis_key][selection_key]
                self.dirty_keys.add(redis_key)
                removed = True
                logger.debug(f"Removed locked selection: {selection_key} from {redis_key}")
            
            # Also clean up hitrate data
            if player_name:
                parts = selection_key.split("|")
                if len(parts) >= 3:
                    try:
                        line_key = float(parts[2])
                        for hr_key in list(self.hitrate_data.keys()):
                            hr_eid, hr_ent, hr_mkt = hr_key
                            if hr_eid == event_id and hr_mkt == market:
                                hr_ent_normalized = hr_ent.lower().replace(" ", "_").replace(".", "").replace("'", "")
                                player_normalized = player_name.lower().replace(" ", "_").replace(".", "").replace("'", "")
                                if hr_ent_normalized == player_normalized:
                                    lines_data = self.hitrate_data[hr_key].get("lines", {})
                                    if line_key in lines_data and book in lines_data[line_key]:
                                        del lines_data[line_key][book]
                                        self.dirty_hitrate.add(hr_key)
                                        if not lines_data[line_key]:
                                            del lines_data[line_key]
                    except (ValueError, IndexError):
                        pass
            
            # Remove from lookup
            del self.odd_id_lookup[odd_id]
            
            return removed
    
    def update_hitrate_data(
        self,
        event_id: str,
        market: str,
        book: str,
        selection_data: dict,
        event_meta: dict
    ) -> bool:
        """
        Update hitrate data for a player prop selection.
        Called after update_selection to track consolidated hitrate data.
        """
        with self.lock:
            # ===== Update hitrate data for player props =====
            # Only track player props (exclude game lines like spread, moneyline, total)
            player_name = selection_data.get("player", "")
            side = selection_data.get("side", "")
            line = selection_data.get("line")
            price = selection_data.get("price", "")
            
            # Skip game-level markets
            if not player_name or player_name in ("game_total", market) or side in ("spread", "ml"):
                return True
            
            # Skip if missing essential data
            if line is None or not price or side not in ("over", "under"):
                return True
            
            # Create hitrate key tuple: (event_id, entity, market)
            hr_key = (event_id, player_name, market)
            
            # Initialize hitrate entry if needed
            if hr_key not in self.hitrate_data:
                self.hitrate_data[hr_key] = {
                    "player": player_name,
                    "player_id": selection_data.get("player_id", ""),
                    "team": selection_data.get("team", ""),
                    "position": selection_data.get("position", ""),
                    "event_meta": event_meta,
                    "lines": {}  # line -> {book -> {side: price}}
                }
            
            # Update line data
            lines_data = self.hitrate_data[hr_key]["lines"]
            line_key = float(line)
            
            if line_key not in lines_data:
                lines_data[line_key] = {}
            
            if book not in lines_data[line_key]:
                lines_data[line_key][book] = {}
            
            # Store side data as object with price and links
            # Structure: { "over": { "price": "-110", "u": "...", "m": "...", "sgp": "..." }, "under": {...} }
            side_data = {"price": price}
            
            # Add links per-side (each bet has its own deeplink)
            if selection_data.get("link"):
                side_data["u"] = selection_data["link"]
            if selection_data.get("mobile_link"):
                side_data["m"] = selection_data["mobile_link"]
            if selection_data.get("sgp"):
                side_data["sgp"] = selection_data["sgp"]
            
            lines_data[line_key][book][side] = side_data
            
            # Track if this line is marked as main by this book
            # Set to True if ANY side is main for this line/book combination
            is_main = selection_data.get("main", False)
            if is_main and "main" not in lines_data[line_key][book]:
                lines_data[line_key][book]["main"] = True
            elif "main" not in lines_data[line_key][book]:
                lines_data[line_key][book]["main"] = False
            
            # Update player info if we have more data
            if selection_data.get("player_id"):
                self.hitrate_data[hr_key]["player_id"] = selection_data["player_id"]
            if selection_data.get("team"):
                self.hitrate_data[hr_key]["team"] = selection_data["team"]
            if selection_data.get("position"):
                self.hitrate_data[hr_key]["position"] = selection_data["position"]
            
            # Mark as dirty
            self.dirty_hitrate.add(hr_key)
            
            return True
    
    def update_indexes(
        self,
        event_id: str,
        market: str,
        book: str,
        selection_data: dict,
        event_meta: dict
    ) -> None:
        """
        Update Props Discovery index keys for this selection.
        
        Called after update_selection to maintain:
        - oddsidx: SET of books offering this selection
        - bestodds: Best price snapshot for instant rendering
        - primaryline: Canonical line per player based on book priority
        
        Only processes player props with over/under sides.
        """
        # Extract required data
        player_id = selection_data.get("player_id", "")
        player_name = selection_data.get("player", "")
        side = selection_data.get("side", "")
        line = selection_data.get("line")
        price_str = selection_data.get("price", "")
        
        # Extract deep links for one-click sportsbook access
        desktop_link = selection_data.get("link", "")  # Desktop deep link
        mobile_link = selection_data.get("mobile_link", "")  # Mobile deep link
        sgp_id = selection_data.get("sgp", "")  # SGP selection ID
        
        # Skip if missing essential data for indexing
        if not player_id or side not in ("over", "under") or line is None:
            return
        
        # Skip game-level markets (game_total, spread, etc.)
        if not player_name or player_name in ("game_total", market) or side in ("spread", "ml"):
            return
        
        # Parse price to numeric for comparison
        try:
            price = int(str(price_str).replace("+", ""))
        except (ValueError, TypeError):
            return
        
        # Create stable selection key
        sel_key = make_sel_key(player_id, side, float(line))
        
        with self.lock:
            # 1. Track this book in oddsidx (will SADD on flush)
            # Only mark dirty if this is a NEW book for this selection
            idx_key = (event_id, market, sel_key)
            if idx_key not in self.oddsidx_pending:
                self.oddsidx_pending[idx_key] = set()
            if book not in self.oddsidx_pending[idx_key]:
                self.oddsidx_pending[idx_key].add(book)
                self.dirty_indexes.add(("oddsidx", idx_key))
            
            # 2. Update bestodds if this price is better (higher American odds = better for bettor)
            # IMPORTANT: Exclude prediction markets (Polymarket, etc.) and extreme odds from "best" calculation
            bestodds_key = (event_id, market, sel_key)
            current_best = self.bestodds_cache.get(bestodds_key)
            
            # Only consider this book for "best odds" if it passes edge filters
            is_valid_for_best = is_valid_odds_for_edge(price, book)
            
            if is_valid_for_best:
                # Higher American odds is better (e.g., -105 > -110, +120 > +110)
                is_better = (
                    current_best is None or 
                    price > current_best.get("best_price", float('-inf'))
                )
                
                if is_better:
                    bestodds_data = {
                        "best_book": book,
                        "best_price": price,
                        "line": float(line),
                        "side": side,
                        "player_id": player_id,
                        "player_name": player_name,
                        "book_count": len(self.oddsidx_pending.get(idx_key, set())),
                        "updated_at": int(time.time() * 1000)
                    }
                    # Add deep links for one-click sportsbook access (only if present)
                    if desktop_link:
                        bestodds_data["u"] = desktop_link  # Desktop URL
                    if mobile_link:
                        bestodds_data["m"] = mobile_link  # Mobile URL
                    if sgp_id:
                        bestodds_data["sgp"] = sgp_id  # SGP selection ID
                    
                    self.bestodds_cache[bestodds_key] = bestodds_data
                    self.dirty_indexes.add(("bestodds", bestodds_key))
                else:
                    # Only update book_count if it actually changed (avoid redundant writes)
                    if current_best:
                        new_count = len(self.oddsidx_pending.get(idx_key, set()))
                        if current_best.get("book_count") != new_count:
                            current_best["book_count"] = new_count
                            self.dirty_indexes.add(("bestodds", bestodds_key))
            
            # 3. Update primaryline if book is in priority chain
            if book in BOOK_PRIORITY:
                pl_key = (event_id, market, player_id)
                current_pl = self.primaryline_cache.get(pl_key)
                book_rank = BOOK_PRIORITY.index(book)
                
                # Determine if we should update the primary line
                # Update if: no current primary, or this book has higher priority
                should_update = False
                if current_pl is None:
                    should_update = True
                else:
                    current_book = current_pl.get("source_book", "")
                    if current_book in BOOK_PRIORITY:
                        current_rank = BOOK_PRIORITY.index(current_book)
                        should_update = book_rank < current_rank
                    else:
                        # Current book not in priority list, this one is better
                        should_update = True
                
                if should_update:
                    self.primaryline_cache[pl_key] = {
                        "sel_key": sel_key,
                        "line": float(line),
                        "side": side,
                        "source_book": book,
                        "player_id": player_id,
                        "player_name": player_name,
                        "updated_at": int(time.time() * 1000)
                    }
                    self.dirty_indexes.add(("primaryline", pl_key))
            
            # 4. Track line in linesidx (ZSET of available lines per player/market)
            # Only mark dirty if this is a NEW line for this player/market
            linesidx_key = (event_id, market, player_id)
            if linesidx_key not in self.linesidx_pending:
                self.linesidx_pending[linesidx_key] = set()
            line_float = float(line)
            if line_float not in self.linesidx_pending[linesidx_key]:
                self.linesidx_pending[linesidx_key].add(line_float)
                self.dirty_indexes.add(("linesidx", linesidx_key))
            
            # 5. Track book in booksidx (SET of books per player/market/line)
            # Only mark dirty if this is a NEW book for this line
            booksidx_key = (event_id, market, player_id, line_float)
            if booksidx_key not in self.booksidx_pending:
                self.booksidx_pending[booksidx_key] = set()
            if book not in self.booksidx_pending[booksidx_key]:
                self.booksidx_pending[booksidx_key].add(book)
                self.dirty_indexes.add(("booksidx", booksidx_key))
    
    def remove_selection(
        self,
        event_id: str,
        market: str,
        book: str,
        selection_key: str,
        player_name: str = ""
    ) -> bool:
        """
        Remove a selection from the key (called when locked=true).
        Also updates hitrate data to remove this book's prices.
        Returns True if something was removed.
        """
        redis_key = make_redis_key(event_id, market, book)
        removed = False
        
        with self.lock:
            # Remove from odds key
            if redis_key in self.keys and selection_key in self.keys[redis_key]:
                del self.keys[redis_key][selection_key]
                self.dirty_keys.add(redis_key)
                removed = True
                
                # If the key is now empty, we'll let it expire naturally
                # (or it will be written as empty JSON which is fine)
            
            # Also clean up hitrate data for this book
            # We need to find and remove this book's prices from hitrate
            if player_name:
                # Parse selection_key to get line: "player|side|line"
                parts = selection_key.split("|")
                if len(parts) >= 3:
                    try:
                        line_key = float(parts[2])
                        
                        # Find matching hitrate entries for this player/event/market
                        for hr_key in list(self.hitrate_data.keys()):
                            hr_eid, hr_ent, hr_mkt = hr_key
                            if hr_eid == event_id and hr_mkt == market:
                                # Check if entity matches (normalize for comparison)
                                hr_ent_normalized = hr_ent.lower().replace(" ", "_").replace(".", "").replace("'", "")
                                player_normalized = player_name.lower().replace(" ", "_").replace(".", "").replace("'", "")
                                
                                if hr_ent_normalized == player_normalized:
                                    lines_data = self.hitrate_data[hr_key].get("lines", {})
                                    if line_key in lines_data and book in lines_data[line_key]:
                                        del lines_data[line_key][book]
                                        self.dirty_hitrate.add(hr_key)
                                        
                                        # If no books left for this line, remove the line
                                        if not lines_data[line_key]:
                                            del lines_data[line_key]
                                        
                                        # If no lines left, we could remove the hitrate entry
                                        # but let's keep it for now - it will get cleaned up naturally
                    except (ValueError, IndexError):
                        pass
        
        return removed
    
    def clear_all_book_keys(self, book: str) -> int:
        """
        Clear ALL keys for a specific sportsbook across ALL events.
        Called when receiving a league-wide "locked" event from the vendor.
        
        This handles the case where a sportsbook goes offline or all their
        odds need to be cleared at once.
        
        Returns number of keys cleared.
        """
        cleared = 0
        suffix = f":{book}"
        
        with self.lock:
            # Find all keys ending with this book
            keys_to_clear = [k for k in self.keys.keys() if k.endswith(suffix)]
            
            for redis_key in keys_to_clear:
                if self.keys[redis_key]:  # Only if there's data to clear
                    # Also remove any odd_id lookups for this key
                    for odd_id in list(self.odd_id_lookup.keys()):
                        lookup_data = self.odd_id_lookup.get(odd_id)
                        if lookup_data and lookup_data[0] == redis_key:
                            del self.odd_id_lookup[odd_id]
                    
                    self.keys[redis_key] = {}  # Clear all selections
                    self.dirty_keys.add(redis_key)
                    cleared += 1
            
            # Also clear hitrate data for this book
            for hr_key in list(self.hitrate_data.keys()):
                lines_data = self.hitrate_data[hr_key].get("lines", {})
                book_removed = False
                for line_key in list(lines_data.keys()):
                    if book in lines_data[line_key]:
                        del lines_data[line_key][book]
                        book_removed = True
                        if not lines_data[line_key]:
                            del lines_data[line_key]
                if book_removed:
                    self.dirty_hitrate.add(hr_key)
        
        return cleared
    
    def clear_book_event_markets(self, event_id: str, book: str) -> int:
        """
        Clear ALL selections for a specific book/event combination.
        Called before processing a snapshot event to ensure stale lines are removed.
        
        This handles the case where a line MOVES (e.g., 8.5 → 10.5) but the vendor
        doesn't send locked=true for the old line.
        
        Returns number of keys cleared.
        """
        cleared = 0
        prefix = f"odds:{SPORT}:{event_id}:"
        suffix = f":{book}"
        
        with self.lock:
            # Find all keys matching this event/book pattern
            keys_to_clear = [
                k for k in self.keys.keys()
                if k.startswith(prefix) and k.endswith(suffix)
            ]
            
            for redis_key in keys_to_clear:
                if self.keys[redis_key]:  # Only if there's data to clear
                    self.keys[redis_key] = {}  # Clear all selections
                    self.dirty_keys.add(redis_key)  # Mark for flush (will write empty)
                    cleared += 1
                    
                    # Also clear corresponding hitrate data for this book
                    # Extract market from key: odds:nba:EVENT:MARKET:BOOK
                    parts = redis_key.split(":")
                    if len(parts) >= 5:
                        market = parts[3]
                        # Find and clear hitrate entries for this event/market/book
                        for hr_key in list(self.hitrate_data.keys()):
                            hr_eid, hr_ent, hr_mkt = hr_key
                            if hr_eid == event_id and hr_mkt == market:
                                lines_data = self.hitrate_data[hr_key].get("lines", {})
                                # Remove this book from all lines
                                for line_key in list(lines_data.keys()):
                                    if book in lines_data[line_key]:
                                        del lines_data[line_key][book]
                                        if not lines_data[line_key]:
                                            del lines_data[line_key]
                                self.dirty_hitrate.add(hr_key)
        
        return cleared
    
    def clear_stale_player_lines(
        self,
        event_id: str,
        market: str,
        book: str,
        player_name: str,
        side: str,
        new_line: float
    ) -> int:
        """
        Clear the OLD main line when a NEW main line arrives.
        
        When a player's main line moves (e.g., 4.5 → 5.5), the vendor doesn't
        send locked=true for the old line. Instead, they just send the new line.
        
        This method ONLY removes other lines that are ALSO marked as main=true,
        NOT alternate lines. Alternate lines should be preserved.
        
        Returns number of selections removed.
        """
        redis_key = make_redis_key(event_id, market, book)
        removed = 0
        
        # Normalize player name for comparison
        player_lower = player_name.lower().replace(" ", "_").replace(".", "").replace("'", "")
        side_lower = side.lower()
        
        with self.lock:
            if redis_key not in self.keys:
                return 0
            
            # Find selection keys to remove - ONLY if they are ALSO marked as main=true
            # This preserves alternate lines while removing the old main line
            keys_to_remove = []
            for sel_key in list(self.keys[redis_key].keys()):
                parts = sel_key.split("|")
                if len(parts) >= 3:
                    sel_player = parts[0]
                    sel_side = parts[1]
                    try:
                        sel_line = float(parts[2])
                    except ValueError:
                        continue
                    
                    # Check if this is same player/side but DIFFERENT line
                    if (sel_player == player_lower and 
                        sel_side == side_lower and 
                        sel_line != new_line):
                        # IMPORTANT: Only remove if this selection is ALSO marked as main=true
                        # This preserves alternate lines (main=false)
                        selection_data = self.keys[redis_key].get(sel_key, {})
                        if selection_data.get("main", False):
                            keys_to_remove.append((sel_key, sel_line))
            
            # Remove the stale MAIN lines only
            for sel_key, sel_line in keys_to_remove:
                del self.keys[redis_key][sel_key]
                removed += 1
                logger.debug(f"Removed old main line: {player_name} {side} {sel_line} → new main is {new_line}")
            
            if removed > 0:
                self.dirty_keys.add(redis_key)
                
                # Also clean up hitrate data
                for hr_key in list(self.hitrate_data.keys()):
                    hr_eid, hr_ent, hr_mkt = hr_key
                    if hr_eid == event_id and hr_mkt == market:
                        # Normalize for comparison
                        hr_ent_normalized = hr_ent.lower().replace(" ", "_").replace(".", "").replace("'", "")
                        if hr_ent_normalized == player_lower:
                            lines_data = self.hitrate_data[hr_key].get("lines", {})
                            # Remove stale lines from hitrate
                            for _, stale_line in keys_to_remove:
                                if stale_line in lines_data and book in lines_data[stale_line]:
                                    del lines_data[stale_line][book]
                                    if not lines_data[stale_line]:
                                        del lines_data[stale_line]
                            self.dirty_hitrate.add(hr_key)
        
        return removed
    
    def flush_to_redis(self, redis_client: redis.Redis, dry_run: bool = False) -> int:
        """
        Flush all dirty keys, events, and hitrate data to Redis.
        Only writes keys that have actually changed (checksum comparison).
        Returns number of commands executed.
        """
        with self.lock:
            # Check if there's anything to flush (including new indexes)
            has_work = (
                self.dirty_keys or 
                self.dirty_events or 
                self.dirty_hitrate or 
                self.dirty_indexes
            )
            if not has_work:
                return 0
            
            keys_to_flush = list(self.dirty_keys)
            events_to_flush = list(self.dirty_events)
            hitrate_to_flush = list(self.dirty_hitrate)
            self.dirty_keys.clear()
            self.dirty_events.clear()
            self.dirty_hitrate.clear()
        
        if dry_run:
            logger.info(f"[DRY-RUN] Would flush {len(keys_to_flush)} keys, {len(events_to_flush)} events, {len(hitrate_to_flush)} hitrate")
            return 0
        
        try:
            pipe = redis_client.pipeline(transaction=False)
            commands = 0
            keys_written = 0
            events_written = 0
            hitrate_written = 0
            updated_keys = []
            
            # ===== Flush odds keys =====
            for redis_key in keys_to_flush:
                key_data = self.keys.get(redis_key, {})
                if not key_data:
                    continue
                
                # Compute checksum
                new_checksum = compute_checksum(key_data)
                
                # Skip if unchanged
                if self.checksums.get(redis_key) == new_checksum:
                    continue
                
                # Determine TTL based on event status
                event_id = redis_key.split(":")[2]  # odds:nba:EVENT_ID:market:book
                event_meta = self.events.get(event_id, {})
                ttl = KEY_TTL_LIVE if event_meta.get("is_live") else KEY_TTL_PREGAME
                
                # Write entire hash as JSON (more efficient than HSET per field)
                pipe.setex(redis_key, ttl, json.dumps(key_data))
                commands += 1
                keys_written += 1
                
                # Update checksum
                self.checksums[redis_key] = new_checksum
                updated_keys.append(redis_key)
            
            # ===== Flush event metadata =====
            for event_id in events_to_flush:
                event_meta = self.events.get(event_id, {})
                if not event_meta:
                    continue
                
                # Compute checksum
                new_checksum = compute_checksum(event_meta)
                
                # Skip if unchanged
                if self.event_checksums.get(event_id) == new_checksum:
                    continue
                
                # Create event key: events:nba:{event_id}
                event_key = f"{EVENTS_KEY_PREFIX}:{event_id}"
                ttl = KEY_TTL_LIVE if event_meta.get("is_live") else KEY_TTL_PREGAME
                
                # Write event metadata
                pipe.setex(event_key, ttl, json.dumps(event_meta))
                commands += 1
                events_written += 1
                
                # Add to active events index
                pipe.sadd(ACTIVE_EVENTS_KEY, event_id)
                commands += 1
                
                # Update checksum
                self.event_checksums[event_id] = new_checksum
            
            # Set TTL on active events key (reset on each flush)
            if events_written > 0:
                pipe.expire(ACTIVE_EVENTS_KEY, KEY_TTL_PREGAME)
                commands += 1
            
            # ===== Flush hitrate data (DEPRECATED - will be removed) =====
            # Skip hitrate writes if disabled (use Props Discovery indexes instead)
            if not DISABLE_HITRATE_V2_WRITES:
                now_ms = int(time.time() * 1000)
                for hr_key in hitrate_to_flush:
                    event_id, entity, market = hr_key
                    hr_data = self.hitrate_data.get(hr_key)
                    if not hr_data:
                        continue
                    
                    # Build consolidated hitrate record
                    hitrate_record = self._build_hitrate_record(event_id, entity, market, hr_data, now_ms)
                    
                    # Compute checksum
                    stable_key = build_stable_key(event_id, entity, market)
                    new_checksum = compute_checksum(hitrate_record)
                    
                    # Skip if unchanged
                    if self.hitrate_checksums.get(stable_key) == new_checksum:
                        continue
                    
                    # Write to hitrate hash
                    pipe.hset(HITRATE_KEY, stable_key, json.dumps(hitrate_record, separators=(",", ":")))
                    commands += 1
                    hitrate_written += 1
                    
                    # Update checksum
                    self.hitrate_checksums[stable_key] = new_checksum
                
                # Set TTL on hitrate key (extend on each write)
                if hitrate_written > 0:
                    pipe.expire(HITRATE_KEY, KEY_TTL_PREGAME)
                    commands += 1
            
            # ===== Flush Props Discovery index keys =====
            indexes_written = 0
            
            # Get dirty indexes to flush (only write what changed)
            # Note: We DON'T clear the caches - they represent current state
            # We only clear dirty_indexes which tracks what needs writing
            with self.lock:
                indexes_to_flush = list(self.dirty_indexes)
                self.dirty_indexes.clear()
            
            # Flush oddsidx (SADD books to sets) - only for dirty keys
            oddsidx_keys_flushed = set()
            for index_type, key_tuple in indexes_to_flush:
                if index_type == "oddsidx" and key_tuple not in oddsidx_keys_flushed:
                    books = self.oddsidx_pending.get(key_tuple)
                    if books:
                        event_id, market, sel_key = key_tuple
                        idx_redis_key = make_oddsidx_key(event_id, market, sel_key)
                        pipe.sadd(idx_redis_key, *books)
                        pipe.expire(idx_redis_key, KEY_TTL_PREGAME)
                        commands += 2
                        indexes_written += 1
                        oddsidx_keys_flushed.add(key_tuple)
            
            # Flush bestodds
            bestodds_keys_flushed = set()
            for index_type, key_tuple in indexes_to_flush:
                if index_type == "bestodds" and key_tuple not in bestodds_keys_flushed:
                    data = self.bestodds_cache.get(key_tuple)
                    if data:
                        event_id, market, sel_key = key_tuple
                        redis_key = make_bestodds_key(event_id, market, sel_key)
                        pipe.setex(redis_key, KEY_TTL_PREGAME, json.dumps(data, separators=(",", ":")))
                        commands += 1
                        indexes_written += 1
                        bestodds_keys_flushed.add(key_tuple)
            
            # Flush primaryline
            primaryline_keys_flushed = set()
            for index_type, key_tuple in indexes_to_flush:
                if index_type == "primaryline" and key_tuple not in primaryline_keys_flushed:
                    data = self.primaryline_cache.get(key_tuple)
                    if data:
                        event_id, market, player_id = key_tuple
                        redis_key = make_primaryline_key(event_id, market, player_id)
                        pipe.setex(redis_key, KEY_TTL_PREGAME, json.dumps(data, separators=(",", ":")))
                        commands += 1
                        indexes_written += 1
                        primaryline_keys_flushed.add(key_tuple)
            
            # Flush linesidx (ZADD lines to sorted sets) - only for dirty keys
            linesidx_keys_flushed = set()
            for index_type, key_tuple in indexes_to_flush:
                if index_type == "linesidx" and key_tuple not in linesidx_keys_flushed:
                    lines = self.linesidx_pending.get(key_tuple)
                    if lines:
                        event_id, market, player_id = key_tuple
                        redis_key = make_linesidx_key(event_id, market, player_id)
                        # ZADD with score = line value, member = line string
                        zadd_mapping = {str(line): line for line in lines}
                        pipe.zadd(redis_key, zadd_mapping)
                        pipe.expire(redis_key, KEY_TTL_PREGAME)
                        commands += 2
                        indexes_written += 1
                        linesidx_keys_flushed.add(key_tuple)
            
            # Flush booksidx (SADD books to sets per line) - only for dirty keys
            booksidx_keys_flushed = set()
            for index_type, key_tuple in indexes_to_flush:
                if index_type == "booksidx" and key_tuple not in booksidx_keys_flushed:
                    books = self.booksidx_pending.get(key_tuple)
                    if books:
                        event_id, market, player_id, line = key_tuple
                        redis_key = make_booksidx_key(event_id, market, player_id, line)
                        pipe.sadd(redis_key, *books)
                        pipe.expire(redis_key, KEY_TTL_PREGAME)
                        commands += 2
                        indexes_written += 1
                        booksidx_keys_flushed.add(key_tuple)
            
            # Update stats
            self.indexes_written += indexes_written
            
            # Publish update notification
            if updated_keys:
                update_msg = json.dumps({
                    "type": "update",
                    "keys": updated_keys[:50],  # Limit message size
                    "count": len(updated_keys),
                    "events_updated": events_written,
                    "hitrate_updated": hitrate_written,
                    "indexes_updated": indexes_written,
                    "timestamp": datetime.now(timezone.utc).isoformat()
                })
                pipe.publish(UPDATE_CHANNEL, update_msg)
                commands += 1
            
            # Execute pipeline
            pipe.execute()
            
            self.total_flushes += 1
            self.total_commands += commands
            self.total_keys = len(self.keys)
            self.hitrate_keys_written += hitrate_written
            
            if events_written > 0:
                logger.debug(f"📅 Wrote {events_written} event metadata records")
            if hitrate_written > 0:
                logger.debug(f"📊 Wrote {hitrate_written} hitrate records")
            if indexes_written > 0:
                logger.debug(f"🔍 Wrote {indexes_written} index keys (oddsidx/bestodds/primaryline)")
            
            return commands
            
        except Exception as e:
            logger.error(f"Redis flush error: {e}")
            # Re-add to dirty set for next attempt
            with self.lock:
                self.dirty_keys.update(keys_to_flush)
                self.dirty_events.update(events_to_flush)
                self.dirty_hitrate.update(hitrate_to_flush)
            return 0
    
    def _build_hitrate_record(
        self,
        event_id: str,
        entity: str,
        market: str,
        hr_data: dict,
        ts: int
    ) -> dict:
        """
        Build a consolidated hitrate record matching the polling ingestor format.
        
        Output format:
        {
            "eid": event_id,
            "ent": entity (player name),
            "mkt": market,
            "primary_ln": best line for hitrate,
            "player": player name,
            "team": team abbr,
            "position": position,
            "live": is_live,
            "best": { "o": {bk, price}, "u": {bk, price} },
            "lines": [ {ln, books, best, avg} ],
            "ts": timestamp_ms
        }
        """
        event_meta = hr_data.get("event_meta", {})
        lines_data = hr_data.get("lines", {})
        
        # Build lines array with best prices
        lines_out = []
        best_primary_line = None
        best_balance_score = float('inf')
        
        for line_val, books_data in sorted(lines_data.items()):
            line_entry = {
                "ln": line_val,
                "books": {},
                "best": {"over": None, "under": None},
            }
            
            best_over_price = None
            best_under_price = None
            best_over_book = None
            best_under_book = None
            
            for book, sides in books_data.items():
                line_entry["books"][book] = sides
                
                # Track best over price (highest is best for bettor)
                # sides["over"] is now an object: {"price": "-110", "u": "...", "m": "...", "sgp": "..."}
                if "over" in sides:
                    over_data = sides["over"]
                    over_price_str = over_data.get("price") if isinstance(over_data, dict) else over_data
                    over_price = parse_american_odds(over_price_str)
                    if over_price is not None:
                        if best_over_price is None or over_price > best_over_price:
                            best_over_price = over_price
                            best_over_book = book
                
                # Track best under price (highest is best for bettor)
                if "under" in sides:
                    under_data = sides["under"]
                    under_price_str = under_data.get("price") if isinstance(under_data, dict) else under_data
                    under_price = parse_american_odds(under_price_str)
                    if under_price is not None:
                        if best_under_price is None or under_price > best_under_price:
                            best_under_price = under_price
                            best_under_book = book
            
            # Set best prices
            if best_over_book:
                line_entry["best"]["over"] = {"bk": best_over_book, "price": best_over_price}
            if best_under_book:
                line_entry["best"]["under"] = {"bk": best_under_book, "price": best_under_price}
            
            lines_out.append(line_entry)
            
            # Find best line for hitrate (closest to -110 on both sides)
            # This is the most reliable way to find the "true" main line
            if best_over_price is not None and best_under_price is not None:
                # Calculate balance score (lower is better)
                # Perfect balance = -110/-110 = score of 0
                balance = abs(best_over_price + 110) + abs(best_under_price + 110)
                if balance < best_balance_score:
                    best_balance_score = balance
                    best_primary_line = line_val
        
        # Use balanced line (closest to -110), fallback to first available
        if best_primary_line is not None:
            selection_method = "balanced"
        elif lines_out:
            best_primary_line = lines_out[0]["ln"]
            selection_method = "first_available"
        else:
            selection_method = "none"
        
        # Get best prices for primary line
        primary_best_over = None
        primary_best_under = None
        for line_entry in lines_out:
            if line_entry["ln"] == best_primary_line:
                primary_best_over = line_entry["best"]["over"]
                primary_best_under = line_entry["best"]["under"]
                break
        
        return {
            "eid": event_id,
            "ent": entity,
            "mkt": market,
            "primary_ln": best_primary_line,
            "player": hr_data.get("player", entity),
            "player_id": hr_data.get("player_id", ""),
            "team": hr_data.get("team", ""),
            "position": hr_data.get("position", ""),
            "live": event_meta.get("is_live", False),
            "best": {
                "o": {"bk": primary_best_over.get("bk"), "price": primary_best_over.get("price")} if primary_best_over else None,
                "u": {"bk": primary_best_under.get("bk"), "price": primary_best_under.get("price")} if primary_best_under else None,
            },
            "lines": lines_out,
            "ts": ts,
        }
    
    def cleanup_stale_live_selections(self, max_age_seconds: int = 180) -> int:
        """
        Remove stale selections from LIVE games only.
        
        This handles markets that become irrelevant during a game (like 1st half
        props when the 2nd half has started) but the vendor doesn't send lock messages.
        
        ONLY affects live games - pregame odds are NOT touched since they may not
        update for hours.
        
        Args:
            max_age_seconds: Remove selections not updated in this many seconds (default 3 min)
        
        Returns:
            Number of selections removed
        """
        now = datetime.now(timezone.utc)
        removed = 0
        
        with self.lock:
            for redis_key, selections in list(self.keys.items()):
                # Extract event_id from key: odds:nba:EVENT_ID:market:book
                parts = redis_key.split(":")
                if len(parts) < 3:
                    continue
                event_id = parts[2]
                
                # Only clean up LIVE events - skip pregame entirely
                event_meta = self.events.get(event_id, {})
                if not event_meta.get("is_live"):
                    continue
                
                # Check each selection's updated timestamp
                stale_keys = []
                for sel_key, sel_data in list(selections.items()):
                    updated_str = sel_data.get("updated", "")
                    if not updated_str:
                        continue
                    
                    try:
                        # Parse ISO timestamp
                        updated_time = datetime.fromisoformat(updated_str.replace("Z", "+00:00"))
                        age_seconds = (now - updated_time).total_seconds()
                        
                        if age_seconds > max_age_seconds:
                            stale_keys.append(sel_key)
                    except (ValueError, TypeError):
                        continue
                
                # Remove stale selections
                for sel_key in stale_keys:
                    del self.keys[redis_key][sel_key]
                    removed += 1
                    
                    # Also remove from odd_id_lookup if present
                    for odd_id in list(self.odd_id_lookup.keys()):
                        lookup_data = self.odd_id_lookup.get(odd_id)
                        if lookup_data and lookup_data[0] == redis_key and lookup_data[1] == sel_key:
                            del self.odd_id_lookup[odd_id]
                            break
                
                if stale_keys:
                    self.dirty_keys.add(redis_key)
        
        if removed > 0:
            logger.info(f"🧹 Cleaned up {removed} stale selections from live games")
        
        return removed
    
    def get_stats(self) -> dict:
        """Get current state statistics."""
        with self.lock:
            return {
                "total_keys": len(self.keys),
                "pending_keys": len(self.dirty_keys),
                "total_events": len(self.events),
                "total_hitrate": len(self.hitrate_data),
                "pending_hitrate": len(self.dirty_hitrate),
                "hitrate_written": self.hitrate_keys_written,
                "total_flushes": self.total_flushes,
                "total_commands": self.total_commands,
                # Props Discovery indexes
                "pending_oddsidx": len(self.oddsidx_pending),
                "total_bestodds": len(self.bestodds_cache),
                "total_primaryline": len(self.primaryline_cache),
                "pending_indexes": len(self.dirty_indexes),
                "indexes_written": self.indexes_written,
                # Line ladder indexes
                "total_linesidx": len(self.linesidx_pending),
                "total_booksidx": len(self.booksidx_pending),
            }


# =============================================================================
# SSE Consumer
# =============================================================================

class NBASSEConsumer:
    def __init__(
        self,
        state: GranularStateManager,
        dry_run: bool = False,
        line_movement_writer: Optional[LineMovementWriter] = None,
    ):
        self.state = state
        self.dry_run = dry_run
        self.line_movement_writer = line_movement_writer
        self.stats = {
            "snapshots": 0,
            "odds_updates": 0,
            "locks": 0,
            "pings": 0,
            "errors": 0,
            "selections_processed": 0,
            "selections_stored": 0,
            "selections_skipped": 0,
            "selections_removed": 0,  # Locked selections removed
        }
        self.last_ping = None
        
    def handle_connected(self, data: str):
        """Handle connection confirmation."""
        logger.info(f"✅ Connected to SSE stream: {data}")
        
    def handle_ping(self, data: str):
        """Handle keep-alive ping."""
        self.last_ping = data
        self.stats["pings"] += 1
    
    def handle_snapshot(self, data: dict):
        """
        Handle initial snapshot from a sportsbook.
        
        IMPORTANT: For each event in the snapshot, we CLEAR all existing data
        for this book first, then add the new data. This handles the case where
        lines move (e.g., 8.5 → 10.5) but the vendor doesn't send locked=true
        for the old line.
        """
        self.stats["snapshots"] += 1
        
        book = normalize_book(data.get("sportsbook", {}).get("id", ""))
        
        # Skip excluded regional book variants
        if book in EXCLUDED_BOOKS:
            return
        
        league = data.get("league", {}).get("id", "")
        events = data.get("events", [])
        
        logger.info(f"📸 Snapshot: {book}/{league} - {len(events)} events")
        
        stored = 0
        cleared = 0
        for event in events:
            event_id = event.get("id", "")
            if event_id:
                # Clear existing data for this book/event BEFORE adding new data
                # This ensures stale lines (moved/removed) are cleaned up
                cleared += self.state.clear_book_event_markets(event_id, book)
            stored += self._process_event(event, book)
        
        if cleared > 0:
            logger.debug(f"   → Cleared {cleared} stale market keys before repopulating")
        logger.debug(f"   → {stored} selections stored")
        
    def handle_odds(self, data: dict):
        """Handle odds delta update."""
        self.stats["odds_updates"] += 1
        
        book = normalize_book(data.get("sportsbook", {}).get("id", ""))
        
        # Skip excluded regional book variants
        if book in EXCLUDED_BOOKS:
            return
        
        events = data.get("events", [])
        
        for event in events:
            self._process_event(event, book)
    
    def handle_locked(self, data: dict):
        """
        Handle league-wide lock event.
        
        When this event is received, ALL odds for this sportsbook need to be cleared.
        The vendor sends this when a sportsbook goes offline or has a system-wide issue.
        
        Message format:
        {
            "league": {"id": "nba", "name": "NBA", "sport": "Basketball"},
            "sportsbook": {"id": "draftkings", "name": "DraftKings"}
        }
        """
        self.stats["locks"] += 1
        book = normalize_book(data.get("sportsbook", {}).get("id", ""))
        league = data.get("league", {}).get("id", "")
        
        if not book:
            logger.warning(f"🔒 LEAGUE LOCK received but no sportsbook specified: {data}")
            return
        
        # Clear ALL keys for this sportsbook
        cleared = self.state.clear_all_book_keys(book)
        logger.warning(f"🔒 LEAGUE LOCK: {book} - Cleared {cleared} keys for {league}")
    
    def _process_event(self, event: dict, book: str) -> int:
        """Process all odds for a single event from one book."""
        event_id = event.get("id", "")
        teams = event.get("teams", {})
        game_date = event.get("date", "")
        is_live = event.get("live", False)
        odds_list = event.get("odds", [])
        
        home_team = teams.get("home", {})
        away_team = teams.get("away", {})
        
        # Event metadata - comprehensive for frontend use
        event_meta = {
            "event_id": event_id,
            "is_live": is_live,
            "commence_time": game_date,  # ISO 8601 format
            "home_team_id": home_team.get("id", ""),
            "home_team": home_team.get("abbreviation", ""),
            "home_team_name": home_team.get("name", ""),
            "away_team_id": away_team.get("id", ""),
            "away_team": away_team.get("abbreviation", ""),
            "away_team_name": away_team.get("name", ""),
            "updated": datetime.now(timezone.utc).isoformat(),
        }
        
        stored = 0
        
        for odd in odds_list:
            try:
                if self._process_odd(odd, event_id, book, event_meta):
                    stored += 1
                    self.stats["selections_stored"] += 1
                else:
                    self.stats["selections_skipped"] += 1
                self.stats["selections_processed"] += 1
            except Exception as e:
                self.stats["errors"] += 1
                logger.error(f"Error processing odd: {e}")
        
        return stored
    
    def _process_odd(
        self,
        odd: dict,
        event_id: str,
        book: str,
        event_meta: dict
    ) -> bool:
        """
        Process a single odd/selection.
        Returns True if stored/removed, False if skipped.
        
        When locked=true, the selection is REMOVED (vendor confirms this means odds are gone).
        """
        odd_id = odd.get("id", "")
        
        # Handle locked=true FIRST - before trying to parse selection data
        # When locked=true, the message is minimal (just id + locked), so we use
        # our reverse lookup to find and remove the selection
        if odd.get("locked"):
            if odd_id:
                removed = self.state.remove_by_odd_id(odd_id)
                if removed:
                    self.stats["selections_removed"] += 1
                    return True
            # If no odd_id or not found in lookup, continue to try parsing
            # (fall through to normal processing which handles locks too)
        
        # Get market - now accepts ALL markets
        raw_market = odd.get("market", "")
        if not raw_market:
            # If locked but no market, we already tried to remove by odd_id above
            return False
        
        market = normalize_market(raw_market)
        
        # Get selection details
        selection = odd.get("selection", {})
        player_info = odd.get("player", {})
        
        # For player props
        player_name = selection.get("name") or player_info.get("name", "")
        side = selection.get("side", "").lower() if selection.get("side") else ""
        line = selection.get("line")
        price = odd.get("price", "")
        
        # Handle different market types:
        
        # 0. GAME-LEVEL YES/NO PROPS (e.g., "Both Teams To Score")
        #    If player_name is "Yes"/"No" and there's no actual player info, use market name
        is_game_level_yesno = (
            player_name.lower() in ("yes", "no") and 
            not player_info.get("id") and 
            not player_info.get("name")
        )
        
        if is_game_level_yesno:
            # Use the market name as the identifier
            side = player_name.lower()  # "yes" or "no"
            player_name = market  # Use normalized market name
            if line is None:
                line = 0.5
        
        # 1. POINT SPREAD: Has team name, no side
        #    Example: {"name": "Golden State Warriors", "line": -6}
        #    Use team name as identifier, line sign indicates favorite/underdog
        if not side and player_name and line is not None:
            # For spreads, we create a pseudo-side based on line sign
            # Negative line = favorite, Positive line = underdog
            # Use team name as the key differentiator
            side = "spread"  # Generic side for spreads
        
        # 2. TOTAL POINTS: Has side (Over/Under), no name
        #    Example: {"side": "Under", "line": 238}
        if side and not player_name:
            # For game totals, use "game_total" as the name
            player_name = "game_total"
        
        # 3. MONEYLINE: Has team name, no line, no side
        #    Example: {"name": "Phoenix Suns"}
        if not side and player_name and line is None:
            side = "ml"  # Moneyline
            line = 0  # Use 0 as placeholder for moneyline
        
        # 4. YES/NO markets (double-doubles, first basket, etc.)
        if line is None and side in ("yes", "no"):
            line = 0.5  # Treat yes/no as over/under 0.5
        
        # Final validation
        if not player_name or line is None or not side:
            return False
        
        # Build selection key: player|side|line
        selection_key = make_selection_key(player_name, side, line)
        
        # Handle locked selections - REMOVE them from the key
        # Vendor confirms: locked=true means odds are no longer available
        if odd.get("locked"):
            removed = self.state.remove_selection(
                event_id=event_id,
                market=market,
                book=book,
                selection_key=selection_key,
                player_name=player_name
            )
            if removed:
                self.stats["selections_removed"] += 1
            return removed
        
        # Build selection data (only for non-locked odds)
        is_main = odd.get("main", False)
        
        selection_data = {
            "odd_id": odd_id,  # Unique ID from vendor - useful for historical odds/CLV
            "player": player_name,
            "player_id": player_info.get("id", ""),
            "position": player_info.get("position", ""),
            "jersey_number": player_info.get("number", ""),  # Added jersey number
            "team": player_info.get("team", {}).get("abbreviation", ""),
            "team_name": player_info.get("team", {}).get("name", ""),
            "side": side,
            "line": line,
            "price": price,
            "price_decimal": american_to_decimal(price),
            "main": is_main,
            "locked": False,  # Only storing non-locked odds now
            "link": odd.get("links", {}).get("desktop", ""),
            "mobile_link": odd.get("links", {}).get("mobile"),
            "sgp": odd.get("sgp"),
            "limits": odd.get("limits"),
            "raw_market": raw_market,  # Keep original market name for display
            "updated": datetime.now(timezone.utc).isoformat()
        }
        
        # Store in state
        self.state.update_selection(
            event_id=event_id,
            market=market,
            book=book,
            selection_key=selection_key,
            selection_data=selection_data,
            event_meta=event_meta
        )
        
        # Register odd ID for reverse lookup (enables removal when locked=true arrives)
        if odd_id:
            self.state.register_odd_id(
                odd_id=odd_id,
                event_id=event_id,
                market=market,
                book=book,
                selection_key=selection_key,
                player_name=player_name
            )
        
        # Update hitrate data for player props (DEPRECATED - will be removed)
        if not DISABLE_HITRATE_V2_WRITES:
            self.state.update_hitrate_data(
                event_id=event_id,
                market=market,
                book=book,
                selection_data=selection_data,
                event_meta=event_meta
            )
        
        # Update Props Discovery indexes (oddsidx, bestodds, primaryline)
        self.state.update_indexes(
            event_id=event_id,
            market=market,
            book=book,
            selection_data=selection_data,
            event_meta=event_meta
        )

        # Append line movement point for Supabase history/summary tables
        # (best-effort, buffered writes in flush timer)
        if self.line_movement_writer:
            price_int = parse_american_odds(str(price))
            if price_int is not None:
                recorded_at = _extract_recorded_at(odd, selection_data["updated"])
                try:
                    selection_line = None if side == "ml" else float(line)
                except (TypeError, ValueError):
                    selection_line = None

                market_id = odd_id or f"{book}#{event_id}#{raw_market}#{player_name}|{side}|{line}"
                self.line_movement_writer.record_price_change({
                    "market_id": market_id,
                    "sportsbook": book,
                    "event_id": event_id,
                    "market_type": raw_market,
                    "selection_name": player_name,
                    "selection_line": selection_line,
                    "price": price_int,
                    "recorded_at": recorded_at,
                })
        
        return True
    
    def print_stats(self):
        """Print current statistics."""
        state_stats = self.state.get_stats()
        logger.info("=" * 60)
        logger.info("📊 SSE Consumer Statistics")
        logger.info(f"   Snapshots: {self.stats['snapshots']}")
        logger.info(f"   Odds updates: {self.stats['odds_updates']}")
        logger.info(f"   Pings: {self.stats['pings']}")
        logger.info(f"   Selections processed: {self.stats['selections_processed']}")
        logger.info(f"   Selections stored: {self.stats['selections_stored']}")
        logger.info(f"   Selections removed: {self.stats['selections_removed']}")
        logger.info(f"   Selections skipped: {self.stats['selections_skipped']}")
        logger.info(f"   Errors: {self.stats['errors']}")
        logger.info(f"   ---")
        logger.info(f"   Redis keys: {state_stats['total_keys']}")
        logger.info(f"   Events tracked: {state_stats['total_events']}")
        logger.info(f"   Pending keys: {state_stats['pending_keys']}")
        logger.info(f"   ---")
        logger.info(f"   Hitrate entries: {state_stats['total_hitrate']}")
        logger.info(f"   Hitrate written: {state_stats['hitrate_written']}")
        logger.info(f"   Pending hitrate: {state_stats['pending_hitrate']}")
        logger.info(f"   ---")
        logger.info(f"   Props Discovery Indexes:")
        logger.info(f"   Bestodds cached: {state_stats['total_bestodds']}")
        logger.info(f"   Primaryline cached: {state_stats['total_primaryline']}")
        logger.info(f"   Pending indexes: {state_stats['pending_indexes']}")
        logger.info(f"   Indexes written: {state_stats['indexes_written']}")
        logger.info(f"   ---")
        logger.info(f"   Total flushes: {state_stats['total_flushes']}")
        logger.info(f"   Total Redis commands: {state_stats['total_commands']}")
        if self.line_movement_writer:
            lm_stats = self.line_movement_writer.get_stats()
            logger.info(f"   ---")
            logger.info(f"   Line Movement (Supabase):")
            logger.info(f"   Enabled: {lm_stats['enabled']}")
            logger.info(f"   Pending history: {lm_stats['pending_history']}")
            logger.info(f"   Pending summary: {lm_stats['pending_summary']}")
            logger.info(f"   History written: {lm_stats['history_written']}")
            logger.info(f"   Summary upserts: {lm_stats['summary_upserts']}")
            logger.info(f"   Write errors: {lm_stats['errors']}")
        logger.info("=" * 60)


# =============================================================================
# Flush Timer Thread
# =============================================================================

class FlushTimer:
    """Background thread that flushes state to Redis at intervals."""
    
    CLEANUP_INTERVAL = 60  # Run stale cleanup every 60 seconds
    STALE_AGE_SECONDS = 180  # Remove live selections older than 3 minutes
    
    def __init__(
        self,
        state: GranularStateManager,
        redis_client: redis.Redis,
        interval: int,
        dry_run: bool = False,
        line_movement_writer: Optional[LineMovementWriter] = None,
    ):
        self.state = state
        self.redis_client = redis_client
        self.interval = interval
        self.dry_run = dry_run
        self.line_movement_writer = line_movement_writer
        self.running = False
        self.thread = None
        self.time_since_cleanup = 0
    
    def start(self):
        self.running = True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        logger.info(f"⏱️  Flush timer started (every {self.interval}s)")
    
    def stop(self):
        self.running = False
        if self.thread:
            self.thread.join(timeout=2)
    
    def _run(self):
        while self.running:
            time.sleep(self.interval)
            if self.running:
                # Run stale cleanup periodically (only for live games)
                self.time_since_cleanup += self.interval
                if self.time_since_cleanup >= self.CLEANUP_INTERVAL:
                    self.state.cleanup_stale_live_selections(self.STALE_AGE_SECONDS)
                    self.time_since_cleanup = 0
                
                # Flush to Redis
                commands = self.state.flush_to_redis(self.redis_client, self.dry_run)
                if commands > 0:
                    stats = self.state.get_stats()
                    logger.info(f"💾 Flushed: {commands} commands, {stats['total_keys']} keys")

                # Flush line movement writes to Supabase
                if self.line_movement_writer:
                    self.line_movement_writer.flush()


# =============================================================================
# Main SSE Connection Loop
# =============================================================================

def run_sse_consumer(dry_run: bool = False, flush_interval: int = DEFAULT_FLUSH_INTERVAL):
    """Main SSE consumer loop."""
    
    stream_url = f"{STREAM_BASE_URL}?key={ODDSBLAZE_STREAM_KEY}&league={LEAGUE}"
    
    logger.info("=" * 60)
    logger.info(f"🏀 NBA SSE Consumer (Granular Keys + Hitrate v2)")
    logger.info(f"   Odds key: odds:{SPORT}:{{event_id}}:{{market}}:{{book}}")
    logger.info(f"   Hitrate key: {HITRATE_KEY}")
    logger.info(f"   Stream: {STREAM_BASE_URL}?key=***&league={LEAGUE}")
    logger.info(f"   Flush interval: {flush_interval}s")
    logger.info(f"   Dry run: {dry_run}")
    logger.info(f"   Line movement writes: {ENABLE_LINE_MOVEMENT_WRITES}")
    logger.info(f"   Supabase URL present: {bool(SUPABASE_URL)}")
    logger.info(f"   Supabase key present: {bool(SUPABASE_KEY)}")
    logger.info("=" * 60)
    
    # Initialize state manager
    state = GranularStateManager()
    line_movement_writer = LineMovementWriter(dry_run=dry_run)
    
    # Initialize Redis client
    redis_client = None
    if not dry_run:
        try:
            redis_client = redis.Redis(
                host=REDIS_HOST,
                port=REDIS_PORT,
                password=REDIS_PASSWORD,
                ssl=True,
                decode_responses=True
            )
            redis_client.ping()
            logger.info("✅ Redis connection successful")
        except Exception as e:
            logger.error(f"❌ Failed to connect to Redis: {e}")
            sys.exit(1)
    
    # Start flush timer
    flush_timer = None
    if not dry_run and redis_client:
        flush_timer = FlushTimer(
            state,
            redis_client,
            flush_interval,
            dry_run,
            line_movement_writer=line_movement_writer,
        )
        flush_timer.start()
    
    # Initialize consumer
    consumer = NBASSEConsumer(
        state,
        dry_run=dry_run,
        line_movement_writer=line_movement_writer,
    )
    
    retry_delay = INITIAL_RETRY_DELAY
    
    try:
        while True:
            try:
                logger.info(f"🔌 Connecting to SSE stream...")
                
                response = requests.get(
                    stream_url,
                    stream=True,
                    headers={
                        "Accept": "text/event-stream",
                        "Cache-Control": "no-cache",
                    },
                    timeout=(10, None)
                )
                response.raise_for_status()
                
                client = sseclient.SSEClient(response)
                retry_delay = INITIAL_RETRY_DELAY
                
                for event in client.events():
                    try:
                        event_type = event.event
                        event_data = event.data
                        
                        if event_type == "connected":
                            consumer.handle_connected(event_data)
                        elif event_type == "ping":
                            consumer.handle_ping(event_data)
                        elif event_type == "snapshot":
                            data = json.loads(event_data)
                            consumer.handle_snapshot(data)
                        elif event_type == "odds":
                            data = json.loads(event_data)
                            consumer.handle_odds(data)
                        elif event_type == "locked":
                            data = json.loads(event_data)
                            consumer.handle_locked(data)
                            
                    except json.JSONDecodeError as e:
                        logger.error(f"JSON decode error: {e}")
                        consumer.stats["errors"] += 1
                    except Exception as e:
                        logger.error(f"Error processing event: {e}")
                        consumer.stats["errors"] += 1
                        
            except requests.exceptions.RequestException as e:
                logger.error(f"❌ Connection error: {e}")
                
            except Exception as e:
                logger.error(f"❌ Unexpected error: {e}")
            
            logger.info(f"⏳ Reconnecting in {retry_delay}s...")
            time.sleep(retry_delay)
            retry_delay = min(retry_delay * RETRY_MULTIPLIER, MAX_RETRY_DELAY)
            
    except KeyboardInterrupt:
        logger.info("\n⏹️  Shutting down...")
        
        if flush_timer:
            flush_timer.stop()
            commands = state.flush_to_redis(redis_client, dry_run)
            logger.info(f"💾 Final flush: {commands} commands")
            if line_movement_writer:
                line_movement_writer.flush()
        
        consumer.print_stats()


# =============================================================================
# Entry Point
# =============================================================================

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="NBA SSE Consumer (Granular Keys)")
    parser.add_argument("--dry-run", action="store_true", help="No Redis writes")
    parser.add_argument("--debug", action="store_true", help="Debug logging")
    parser.add_argument("--flush-interval", type=int, default=DEFAULT_FLUSH_INTERVAL,
                        help=f"Seconds between flushes (default: {DEFAULT_FLUSH_INTERVAL})")
    
    args = parser.parse_args()
    
    if args.debug:
        logging.getLogger().setLevel(logging.DEBUG)
    
    run_sse_consumer(dry_run=args.dry_run, flush_interval=args.flush_interval)
