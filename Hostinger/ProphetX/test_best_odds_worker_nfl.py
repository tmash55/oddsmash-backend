#!/usr/bin/env python3
"""
NFL Best Odds Worker — Consumes props:nfl:alt:x stream (alternate lines), finds best available
odds for each side at each line value across all sportsbooks.

Unlike the EV worker, this does NOT require both sides - it simply finds the best price
available for each side independently. Perfect for line shopping!

Usage:
    python3 best_odds_worker_nfl.py
"""

import os
import sys
import json
import time
import hashlib
from datetime import datetime, timezone
from typing import Dict, List, Set, Tuple, Optional, Any
from dataclasses import dataclass, asdict

import redis
from loguru import logger
from dotenv import load_dotenv

# ============================================================================
# Configuration
# ============================================================================

# Load environment
load_dotenv("/opt/oddsmash/.env", override=False)

# Redis config (Upstash - same as ingestor)
UPSTASH_URL = os.environ.get("UPSTASH_REDIS_REST_URL", "")
UPSTASH_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")

WORKER_ID = os.getenv("WORKER_ID", f"best_odds_worker_nfl_{os.getpid()}")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

def get_redis_client():
    """Get Redis client configured for Upstash (same as ingestor)."""
    return redis.Redis(
        host=UPSTASH_URL.replace("https://", "").split(":")[0] if UPSTASH_URL else "",
        port=6379,
        password=UPSTASH_TOKEN,
        ssl=True,
        decode_responses=True,
    )

# Redis keys
SPORT = "nfl"
PROPS_ALT_STREAM = f"props:{SPORT}:alt:x"  # Stream to consume
PROPS_ROWS_ALT_PREFIX = f"props:{SPORT}:rows:alt:"  # Alternate lines by SID
KEY_PREFIX = os.getenv("BEST_ODDS_KEY_PREFIX", "")

# Best Odds keys (sport-specific)
BEST_ODDS_ROWS = f"{KEY_PREFIX}props:{SPORT}:best_odds:rows"  # HASH: {key} -> best odds data
BEST_ODDS_CS = f"{KEY_PREFIX}props:{SPORT}:best_odds:cs"      # HASH: {key} -> checksum
BEST_ODDS_VERSION = f"{KEY_PREFIX}props:{SPORT}:best_odds:v"  # Counter
BEST_ODDS_PUB = f"{KEY_PREFIX}pub:props:{SPORT}:best_odds"    # Pub/sub channel
BEST_ODDS_BY_EVENT = f"{KEY_PREFIX}props:{SPORT}:best_odds:by_event:"  # Sets by event
BEST_ODDS_BY_MARKET = f"{KEY_PREFIX}props:{SPORT}:best_odds:by_market:"  # Sets by market
BEST_ODDS_SEEN = f"{KEY_PREFIX}props:{SPORT}:best_odds:seen"  # SET: all active keys
BEST_ODDS_SID_INDEX_PREFIX = f"{KEY_PREFIX}best_odds:sid_index:"

# Best Odds sort keys (sport-specific)
BEST_ODDS_SORT_IMPROVEMENT = f"{KEY_PREFIX}props:{SPORT}:best_odds:sort:improvement"  # Top deals by %
BEST_ODDS_SORT_ODDS = f"{KEY_PREFIX}props:{SPORT}:best_odds:sort:odds"                # Top deals by raw odds
BEST_ODDS_SORT_PREGAME = f"{KEY_PREFIX}props:{SPORT}:best_odds:sort:pregame"          # Pregame deals
BEST_ODDS_SORT_LIVE = f"{KEY_PREFIX}props:{SPORT}:best_odds:sort:live"                # Live deals

# Global "all sports" keys (unified across NFL, NBA, NHL)
BEST_ODDS_ALL_SORT_IMPROVEMENT = f"{KEY_PREFIX}best_odds:all:sort:improvement"  # Top deals by % (all sports)
BEST_ODDS_ALL_SORT_ODDS = f"{KEY_PREFIX}best_odds:all:sort:odds"                # Top deals by odds (all sports)
BEST_ODDS_ALL_SORT_PREGAME = f"{KEY_PREFIX}best_odds:all:sort:pregame"          # Pregame deals (all sports)
BEST_ODDS_ALL_SORT_LIVE = f"{KEY_PREFIX}best_odds:all:sort:live"                # Live deals (all sports)
BEST_ODDS_ALL_VERSION = f"{KEY_PREFIX}best_odds:all:v"                          # Global version counter
BEST_ODDS_ALL_PUB = f"{KEY_PREFIX}pub:best_odds:all"                            # Global pub/sub channel

CONSUMER_GROUP = os.getenv("BEST_ODDS_CONSUMER_GROUP", f"bestodds-{SPORT}-workers")

# Processing config
STREAM_READ_COUNT = 256
STREAM_BLOCK_MS = 200
MIN_BOOKS_TO_COMPARE = 2  # Need at least 2 books to show "best"
TOP_K_LIMIT = int(os.getenv("BEST_ODDS_TOP_K_LIMIT", "2000"))  # Max entries in sort ZSETs
PROPHETX_NEGATIVE_CUTOFF = int(os.getenv("BEST_ODDS_PROPHETX_NEGATIVE_CUTOFF", "-300"))
BOOK_EQUIVALENCE_GROUPS = {
    "ballybet": "rushstreet",
    "betrivers": "rushstreet",
    "betparx": "rushstreet",
    "espn": "thescore",
    "thescore": "thescore",
    "bodog": "bodog",
    "bovada": "bodog",
    "bwin": "betmgm",
    "betmgm": "betmgm",
    "sportsinteraction": "betmgm",
}

# Logging
logger.add("/opt/oddsmash/logs/best_odds_worker_nfl.log", rotation="10 MB", retention="14 days")

# ============================================================================
# Data Structures
# ============================================================================

@dataclass
class BestOddsEntry:
    """Best odds for a specific side at a specific line."""
    eid: str              # Event ID
    ent: str              # Entity (pid:xxx or game)
    mkt: str              # Market code
    ln: float             # Line value
    side: str             # "o" or "u"
    
    # Best book info
    best_book: str        # Book with best odds
    best_price: int       # Best American odds
    best_link: str        # Desktop link
    
    # Context
    num_books: int        # How many books offer this
    avg_price: int        # Average price across all books
    price_improvement: float  # % better than average
    
    # All books offering this side at this line
    all_books: List[Dict[str, Any]]  # [{"book": "dk", "price": -110, "link": "..."}, ...]
    
    # Enrichment data (embedded for fast frontend loading)
    player_name: Optional[str] = None    # Player name (for player props)
    team: Optional[str] = None           # Team abbreviation
    position: Optional[str] = None       # Position (QB, RB, etc)
    home_team: Optional[str] = None      # Home team abbreviation
    away_team: Optional[str] = None      # Away team abbreviation
    game_start: Optional[str] = None     # Game start time (ISO)
    sid: Optional[str] = None            # SID for drilldown to props:{sport}:rows:alt:{sid}
    best_limit_max: Optional[float] = None  # Max stake limit at best book (if provided)
    best_mobile_link: Optional[str] = None  # Mobile link for best book
    
    # Metadata
    scope: str = "pregame"       # "pregame" or "live"
    last_updated: int = 0        # Timestamp (ms)
    
    def to_key(self) -> str:
        """Generate Redis key for this entry."""
        return f"{self.eid}:{self.ent}:{self.mkt}:{self.ln}:{self.side}"
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return asdict(self)
    
    def to_json(self) -> str:
        """Convert to JSON string."""
        return json.dumps(self.to_dict(), separators=(",", ":"))
    
    def checksum(self) -> str:
        """Generate checksum for change detection."""
        # Only checksum the important bits that affect display
        data = f"{self.best_book}:{self.best_price}:{self.num_books}:{self.avg_price}:{self.best_limit_max}:{self.best_mobile_link}"
        return hashlib.sha1(data.encode()).hexdigest()

# ============================================================================
# Best Odds Calculation
# ============================================================================

def american_to_decimal(odds: int) -> float:
    """Convert American odds to decimal."""
    if odds > 0:
        return 1.0 + odds / 100.0
    else:
        return 1.0 + 100.0 / abs(odds)

def decimal_to_american(decimal: float) -> int:
    """Convert decimal odds to American odds."""
    if decimal >= 2.0:
        return int(round((decimal - 1.0) * 100))
    else:
        return int(round(-100 / (decimal - 1.0)))

def calculate_price_improvement(best_price: int, avg_price: int) -> float:
    """Calculate percentage improvement of best price vs average."""
    best_dec = american_to_decimal(best_price)
    avg_dec = american_to_decimal(avg_price)
    
    if avg_dec <= 1.0:
        return 0.0
    
    improvement = ((best_dec - avg_dec) / avg_dec) * 100.0
    return round(improvement, 2)

def get_book_group(book: str) -> str:
    """Map sportsbook to its equivalence group."""
    if not book:
        return book
    return BOOK_EQUIVALENCE_GROUPS.get(book, book)

def dedupe_equivalent_books(books: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Remove duplicate odds coming from white-label partners that share identical pricing.
    We keep the first entry we encounter for each (group, price) pair.
    """
    grouped = {}
    for entry in books:
        group_key = get_book_group(entry.get("book"))
        price = entry.get("price")
        if price is None:
            continue
        dedupe_key = (group_key, price)
        if dedupe_key not in grouped:
            grouped[dedupe_key] = entry
    return list(grouped.values())

def extract_best_odds_from_family(family: Dict[str, Any], sid: Optional[str] = None) -> List[BestOddsEntry]:
    """
    Extract best odds for each side at each line from alternate lines family.
    
    Unlike EV calculation, this:
    - Does NOT require both sides to be present
    - Simply finds the max odds for each side independently
    - Needs at least 2 books for meaningful comparison
    
    Args:
        family: Alternate lines structure from props:nfl:rows:alt:{sid}
        
    Returns:
        List of BestOddsEntry objects
    """
    entries = []
    
    # Extract metadata
    eid = family.get("eid", "")
    ent = family.get("ent", "")
    mkt = family.get("mkt", "")
    ev_meta = family.get("ev", {})
    is_live = ev_meta.get("live", False)
    scope = "live" if is_live else "pregame"
    ts = int(time.time() * 1000)
    
    # Extract enrichment data (embedded for fast frontend loading)
    player_name = family.get("player")
    team = family.get("team")
    position = family.get("position")
    home_team = (ev_meta.get("home") or {}).get("abbr") if isinstance(ev_meta.get("home"), dict) else None
    away_team = (ev_meta.get("away") or {}).get("abbr") if isinstance(ev_meta.get("away"), dict) else None
    game_start = ev_meta.get("dt")
    
    if not (eid and ent and mkt):
        return []
    
    lines = family.get("lines", [])
    
    # Determine if this is a game-level market (moneyline/spread)
    # For these markets, we label sides as "h"/"a" instead of "o"/"u"
    # BUT we still fetch data using "over"/"under" keys (that's how ingestor stores it)
    game_markets = ["moneyline", "spread", "1h_moneyline", "1h_spread", "2h_moneyline", "2h_spread"]
    is_game_market = mkt in game_markets
    
    # Process each line value separately
    for line_entry in lines:
        ln = line_entry.get("ln")
        if ln is None:
            continue
        
        books_at_line = line_entry.get("books", {})
        
        if len(books_at_line) < MIN_BOOKS_TO_COMPARE:
            continue
        
        # Separate books by side
        # Data is ALWAYS stored as "over"/"under" in the ingestor
        # For game markets: "over" = home team, "under" = away team
        # For prop markets: "over" = over, "under" = under
        side_a_books = []  # "over" data (home team OR over)
        side_b_books = []  # "under" data (away team OR under)
        
        for book, sides in books_at_line.items():
            if not isinstance(sides, dict):
                continue
            
            # Collect "over" data (home team for game markets, over for props)
            over_data = sides.get("over")
            if over_data:
                price = over_data.get("price")
                if price is not None:
                    try:
                        price_int = int(price)
                        limit_val = over_data.get("limit_max")
                        try:
                            limit_float = float(limit_val) if isinstance(limit_val, (int, float)) else (float(limit_val) if isinstance(limit_val, str) and limit_val.strip() else None)
                        except Exception:
                            limit_float = None
                        is_excluded = (book == "prophetx" and price_int <= PROPHETX_NEGATIVE_CUTOFF)
                        side_a_books.append({
                            "book": book,
                            "price": price_int,
                            "link": over_data.get("u", ""),
                            "mobile_link": over_data.get("m") or "",
                            "limit_max": limit_float,
                            "excluded": is_excluded
                        })
                    except (ValueError, TypeError):
                        pass
            
            # Collect "under" data (away team for game markets, under for props)
            under_data = sides.get("under")
            if under_data:
                price = under_data.get("price")
                if price is not None:
                    try:
                        price_int = int(price)
                        limit_val = under_data.get("limit_max")
                        try:
                            limit_float = float(limit_val) if isinstance(limit_val, (int, float)) else (float(limit_val) if isinstance(limit_val, str) and limit_val.strip() else None)
                        except Exception:
                            limit_float = None
                        is_excluded = (book == "prophetx" and price_int <= PROPHETX_NEGATIVE_CUTOFF)
                        side_b_books.append({
                            "book": book,
                            "price": price_int,
                            "link": under_data.get("u", ""),
                            "mobile_link": under_data.get("m") or "",
                            "limit_max": limit_float,
                            "excluded": is_excluded
                        })
                    except (ValueError, TypeError):
                        pass
        
        # Determine side labels based on market type
        # For game markets: "over" = home ("h"), "under" = away ("a")
        # For prop markets: "over" = over ("o"), "under" = under ("u")
        side_a_label = "h" if is_game_market else "o"  # home or over
        side_b_label = "a" if is_game_market else "u"  # away or under
        
        # Filter out excluded ProphetX extremes for best/average decisions
        side_a_included = dedupe_equivalent_books([b for b in side_a_books if not b.get("excluded")])
        side_b_included = dedupe_equivalent_books([b for b in side_b_books if not b.get("excluded")])
        
        # Process side A (home/over) if we have enough included books
        if len(side_a_included) >= MIN_BOOKS_TO_COMPARE:
            # Find best (highest odds = best for bettor)
            best_a = max(side_a_included, key=lambda b: b["price"])
            
            # Calculate average (must convert to decimal first!)
            avg_decimal = sum(american_to_decimal(b["price"]) for b in side_a_included) / len(side_a_included)
            avg_a_price = decimal_to_american(avg_decimal)
            
            # Calculate improvement
            improvement = calculate_price_improvement(best_a["price"], avg_a_price)
            
            entries.append(BestOddsEntry(
                eid=eid,
                ent=ent,
                mkt=mkt,
                ln=ln,
                side=side_a_label,
                best_book=best_a["book"],
                best_price=best_a["price"],
                best_link=best_a["link"],
                best_limit_max=best_a.get("limit_max"),
                best_mobile_link=best_a.get("mobile_link"),
                num_books=len(side_a_included),
                avg_price=avg_a_price,
                price_improvement=improvement,
                all_books=side_a_books,
                player_name=player_name,
                team=team,
                position=position,
                home_team=home_team,
                away_team=away_team,
                game_start=game_start,
                sid=sid,
                scope=scope,
                last_updated=ts
            ))
        
        # Process side B (away/under) if we have enough included books
        if len(side_b_included) >= MIN_BOOKS_TO_COMPARE:
            # Find best (highest odds = best for bettor)
            best_b = max(side_b_included, key=lambda b: b["price"])
            
            # Calculate average (must convert to decimal first!)
            avg_decimal = sum(american_to_decimal(b["price"]) for b in side_b_included) / len(side_b_included)
            avg_b_price = decimal_to_american(avg_decimal)
            
            # Calculate improvement
            improvement = calculate_price_improvement(best_b["price"], avg_b_price)
            
            entries.append(BestOddsEntry(
                eid=eid,
                ent=ent,
                mkt=mkt,
                ln=ln,
                side=side_b_label,
                best_book=best_b["book"],
                best_price=best_b["price"],
                best_link=best_b["link"],
                best_limit_max=best_b.get("limit_max"),
                best_mobile_link=best_b.get("mobile_link"),
                num_books=len(side_b_included),
                avg_price=avg_b_price,
                price_improvement=improvement,
                all_books=side_b_books,
                player_name=player_name,
                team=team,
                position=position,
                home_team=home_team,
                away_team=away_team,
                game_start=game_start,
                sid=sid,
                scope=scope,
                last_updated=ts
            ))
    
    return entries

# ============================================================================
# Redis Operations
# ============================================================================

def write_best_odds(redis_client: redis.Redis, entries: List[BestOddsEntry]) -> Tuple[Set[str], Set[str]]:
    """
    Write best odds entries to Redis, tracking changes.
    Returns (add_keys, upd_keys).
    """
    if not entries:
        return set(), set()
    
    # Batch fetch existing checksums
    keys = [e.to_key() for e in entries]
    try:
        existing_cs = redis_client.hmget(BEST_ODDS_CS, keys)
    except Exception as e:
        logger.warning(f"Failed to fetch existing checksums: {e}")
        existing_cs = [None] * len(entries)
    
    pipe = redis_client.pipeline(transaction=False)
    add_keys = set()
    upd_keys = set()
    
    for i, entry in enumerate(entries):
        key = entry.to_key()
        new_cs = entry.checksum()
        old_cs = existing_cs[i]
        
        # Skip if unchanged
        if old_cs and str(old_cs) == new_cs:
            continue
        
        # Write row and checksum
        pipe.hset(BEST_ODDS_ROWS, key, entry.to_json())
        pipe.hset(BEST_ODDS_CS, key, new_cs)
        
        # Add to indexes
        pipe.sadd(f"{BEST_ODDS_BY_EVENT}{entry.eid}", key)
        pipe.sadd(f"{BEST_ODDS_BY_MARKET}{entry.mkt}", key)
        
        # Add to SID index (for efficient deletion when props SID is removed)
        if entry.sid:
            pipe.sadd(f"best_odds:sid_index:{entry.sid}", key)
        
        # Add to sort keys (sport-specific)
        improvement_score = entry.price_improvement
        odds_score = entry.best_price  # Higher odds = better for bettor
        scope = entry.scope
        
        # Sport-specific improvement leaderboard
        pipe.zadd(BEST_ODDS_SORT_IMPROVEMENT, {key: improvement_score})
        pipe.zremrangebyrank(BEST_ODDS_SORT_IMPROVEMENT, 0, -(TOP_K_LIMIT + 1))
        
        # Sport-specific odds leaderboard (for short odds filtering)
        pipe.zadd(BEST_ODDS_SORT_ODDS, {key: odds_score})
        pipe.zremrangebyrank(BEST_ODDS_SORT_ODDS, 0, -(TOP_K_LIMIT + 1))
        
        # Sport-specific scope leaderboards
        if scope == "live":
            pipe.zadd(BEST_ODDS_SORT_LIVE, {key: improvement_score})
            pipe.zremrangebyrank(BEST_ODDS_SORT_LIVE, 0, -(TOP_K_LIMIT + 1))
        else:
            pipe.zadd(BEST_ODDS_SORT_PREGAME, {key: improvement_score})
            pipe.zremrangebyrank(BEST_ODDS_SORT_PREGAME, 0, -(TOP_K_LIMIT + 1))
        
        # Global "all sports" sort keys
        # Key format includes sport prefix for global context
        global_key = f"{SPORT}:{key}"
        
        pipe.zadd(BEST_ODDS_ALL_SORT_IMPROVEMENT, {global_key: improvement_score})
        pipe.zremrangebyrank(BEST_ODDS_ALL_SORT_IMPROVEMENT, 0, -(TOP_K_LIMIT + 1))
        
        # Global odds leaderboard (for short odds filtering across all sports)
        pipe.zadd(BEST_ODDS_ALL_SORT_ODDS, {global_key: odds_score})
        pipe.zremrangebyrank(BEST_ODDS_ALL_SORT_ODDS, 0, -(TOP_K_LIMIT + 1))
        
        if scope == "live":
            pipe.zadd(BEST_ODDS_ALL_SORT_LIVE, {global_key: improvement_score})
            pipe.zremrangebyrank(BEST_ODDS_ALL_SORT_LIVE, 0, -(TOP_K_LIMIT + 1))
        else:
            pipe.zadd(BEST_ODDS_ALL_SORT_PREGAME, {global_key: improvement_score})
            pipe.zremrangebyrank(BEST_ODDS_ALL_SORT_PREGAME, 0, -(TOP_K_LIMIT + 1))
        
        # Track state change
        if old_cs is None:
            add_keys.add(key)
        else:
            upd_keys.add(key)
    
    try:
        pipe.execute()
    except Exception as e:
        logger.error(f"Failed to write best odds: {e}")
        return set(), set()
    
    return add_keys, upd_keys

def cleanup_stale_keys(redis_client: redis.Redis, current_seen: Set[str]) -> Set[str]:
    """
    Compare current active keys with previous seen set and delete stale entries.
    Returns set of deleted keys.
    """
    try:
        old_seen = set(redis_client.smembers(BEST_ODDS_SEEN) or [])
    except Exception:
        old_seen = set()
    
    # Find keys that no longer exist
    del_keys = old_seen - current_seen
    
    if del_keys:
        logger.info(f"Cleaning up {len(del_keys)} stale best odds keys")
        pipe = redis_client.pipeline(transaction=False)
        
        for key in del_keys:
            # Delete from HASHes
            pipe.hdel(BEST_ODDS_ROWS, key)
            pipe.hdel(BEST_ODDS_CS, key)
            
            # Parse key to extract metadata for cleanup
            # Key format: "eid:ent:mkt:ln:side"
            parts = key.split(':')
            if len(parts) >= 5:
                eid, ent, mkt = parts[0], parts[1], parts[2]
                
                # Remove from indexes
                pipe.srem(f"{BEST_ODDS_BY_EVENT}{eid}", key)
                pipe.srem(f"{BEST_ODDS_BY_MARKET}{mkt}", key)
                
                # Remove from all sport-specific ZSETs
                pipe.zrem(BEST_ODDS_SORT_IMPROVEMENT, key)
                pipe.zrem(BEST_ODDS_SORT_ODDS, key)
                pipe.zrem(BEST_ODDS_SORT_PREGAME, key)
                pipe.zrem(BEST_ODDS_SORT_LIVE, key)
                
                # Remove from global ZSETs (includes sport prefix)
                global_key = f"{SPORT}:{key}"
                pipe.zrem(BEST_ODDS_ALL_SORT_IMPROVEMENT, global_key)
                pipe.zrem(BEST_ODDS_ALL_SORT_ODDS, global_key)
                pipe.zrem(BEST_ODDS_ALL_SORT_PREGAME, global_key)
                pipe.zrem(BEST_ODDS_ALL_SORT_LIVE, global_key)
        
        try:
            pipe.execute()
            logger.info(f"Cleaned up {len(del_keys)} stale keys")
        except Exception as e:
            logger.error(f"Failed to clean up stale keys: {e}")
    
    # Update seen set
    try:
        pipe = redis_client.pipeline(transaction=False)
        if old_seen:
            pipe.delete(BEST_ODDS_SEEN)
        if current_seen:
            pipe.sadd(BEST_ODDS_SEEN, *list(current_seen))
        pipe.execute()
    except Exception as e:
        logger.error(f"Failed to update seen set: {e}")
    
    return del_keys

def publish_deltas(redis_client: redis.Redis, add_keys: Set[str], upd_keys: Set[str], del_keys: Set[str]):
    """Publish best odds deltas to both sport-specific and global pub/sub channels."""
    if not (add_keys or upd_keys or del_keys):
        return
    
    try:
        # Increment both sport-specific and global versions
        pipe = redis_client.pipeline(transaction=False)
        pipe.incr(BEST_ODDS_VERSION)
        pipe.incr(BEST_ODDS_ALL_VERSION)
        results = pipe.execute()
        
        v_sport = int(results[0]) if results else 0
        v_all = int(results[1]) if len(results) > 1 else 0
        
        # Build sport-specific message
        msg_sport = json.dumps({
            "v": v_sport,
            "sport": SPORT,
            "add": list(add_keys)[:500],
            "upd": list(upd_keys)[:500],
            "del": list(del_keys)[:500],
            "ts": int(time.time() * 1000)
        }, separators=(",", ":"))
        
        # Build global message (includes sport tag)
        msg_all = json.dumps({
            "v": v_all,
            "sport": SPORT,
            "add": list(add_keys)[:500],
            "upd": list(upd_keys)[:500],
            "del": list(del_keys)[:500],
            "ts": int(time.time() * 1000)
        }, separators=(",", ":"))
        
        # Publish to both channels
        redis_client.publish(BEST_ODDS_PUB, msg_sport)
        redis_client.publish(BEST_ODDS_ALL_PUB, msg_all)
        
        logger.info(f"Published best odds deltas: v_sport={v_sport} v_all={v_all} add={len(add_keys)} upd={len(upd_keys)} del={len(del_keys)}")
    except Exception as e:
        logger.error(f"Failed to publish deltas: {e}")

# ============================================================================
# Stream Processing
# ============================================================================

def delete_best_odds_for_sids(redis_client: redis.Redis, deleted_sids: List[str]) -> int:
    """
    Delete all best odds keys associated with the given SIDs.
    Uses the SID index for efficient O(1) lookup instead of scanning all keys.
    Returns count of deleted keys.
    """
    if not deleted_sids:
        return 0
    
    # Use SID index to find all keys created from these SIDs
    # This is O(1) per SID instead of O(n) scanning
    keys_to_delete = []
    
    for sid in deleted_sids:
        if isinstance(sid, bytes):
            sid = sid.decode()
        
        # Get all best odds keys that were created from this SID
        try:
            sid_keys = redis_client.smembers(f"{BEST_ODDS_SID_INDEX_PREFIX}{sid}")
            if sid_keys:
                # Decode bytes if needed
                sid_keys = [k.decode() if isinstance(k, bytes) else k for k in sid_keys]
                keys_to_delete.extend(sid_keys)
        except Exception as e:
            logger.warning(f"Failed to fetch keys for SID {sid}: {e}")
            continue
    
    if not keys_to_delete:
        logger.info("No best odds keys to delete")
        return 0
    
    logger.info(f"Deleting {len(keys_to_delete)} best odds keys from {len(deleted_sids)} SIDs")
    
    pipe = redis_client.pipeline(transaction=False)
    
    # Delete keys from all structures
    for key in keys_to_delete:
        parts = key.split(':')
        if len(parts) >= 5:
            eid, ent, mkt = parts[0], parts[1], parts[2]
            
            # Delete from HASHes
            pipe.hdel(BEST_ODDS_ROWS, key)
            pipe.hdel(BEST_ODDS_CS, key)
            
            # Remove from indexes
            pipe.srem(f"{BEST_ODDS_BY_EVENT}{eid}", key)
            pipe.srem(f"{BEST_ODDS_BY_MARKET}{mkt}", key)
            
            # Remove from sport-specific ZSETs
            pipe.zrem(BEST_ODDS_SORT_IMPROVEMENT, key)
            pipe.zrem(BEST_ODDS_SORT_ODDS, key)
            pipe.zrem(BEST_ODDS_SORT_PREGAME, key)
            pipe.zrem(BEST_ODDS_SORT_LIVE, key)
            
            # Remove from global ZSETs (includes sport prefix)
            global_key = f"{SPORT}:{key}"
            pipe.zrem(BEST_ODDS_ALL_SORT_IMPROVEMENT, global_key)
            pipe.zrem(BEST_ODDS_ALL_SORT_ODDS, global_key)
            pipe.zrem(BEST_ODDS_ALL_SORT_PREGAME, global_key)
            pipe.zrem(BEST_ODDS_ALL_SORT_LIVE, global_key)
            
            # Remove from SEEN set
            pipe.srem(BEST_ODDS_SEEN, key)
    
    # Delete the SID indexes themselves
    for sid in deleted_sids:
        if isinstance(sid, bytes):
            sid = sid.decode()
        pipe.delete(f"{BEST_ODDS_SID_INDEX_PREFIX}{sid}")
    
    try:
        pipe.execute()
        logger.info(f"Successfully deleted {len(keys_to_delete)} best odds keys")
        return len(keys_to_delete)
    except Exception as e:
        logger.error(f"Failed to delete best odds keys: {e}")
        return 0

def process_stream_message(redis_client: redis.Redis, message: Dict[str, Any]) -> Tuple[Set[str], Set[str]]:
    """
    Process a single stream message.
    Returns (add_keys, upd_keys).
    """
    # Check for deletion action
    action = message.get("action", "").decode() if isinstance(message.get("action"), bytes) else message.get("action", "")
    
    if action == "delete":
        # Handle deletion message from ingestor
        sids_json = message.get("sids", "").decode() if isinstance(message.get("sids"), bytes) else message.get("sids", "")
        if sids_json:
            try:
                deleted_sids = json.loads(sids_json)
                logger.info(f"Processing deletion message for {len(deleted_sids)} SIDs")
                delete_best_odds_for_sids(redis_client, deleted_sids)
            except json.JSONDecodeError as e:
                logger.error(f"Failed to parse deletion SIDs: {e}")
        return set(), set()
    
    # Normal upsert action
    sid = message.get("sid")
    if not sid:
        return set(), set()
    
    # Decode bytes if necessary
    if isinstance(sid, bytes):
        sid = sid.decode()
    
    # Fetch alternate lines family
    alt_key = f"{PROPS_ROWS_ALT_PREFIX}{sid}"
    try:
        family_json = redis_client.get(alt_key)
    except Exception as e:
        logger.warning(f"Failed to fetch {alt_key}: {e}")
        return set(), set()
    
    if not family_json:
        # SID was deleted or expired
        return set(), set()
    
    try:
        family = json.loads(family_json)
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JSON for {alt_key}: {e}")
        return set(), set()
    
    # Extract best odds (pass SID for tracking)
    entries = extract_best_odds_from_family(family, sid)
    
    if not entries:
        return set(), set()
    
    # Write to Redis
    add_keys, upd_keys = write_best_odds(redis_client, entries)
    
    return add_keys, upd_keys

def ensure_consumer_group(redis_client: redis.Redis):
    """Create consumer group if it doesn't exist."""
    try:
        redis_client.xgroup_create(
            PROPS_ALT_STREAM,
            CONSUMER_GROUP,
            id='$',  # Start from now
            mkstream=True
        )
        logger.info(f"Created consumer group {CONSUMER_GROUP} on {PROPS_ALT_STREAM}")
    except redis.exceptions.ResponseError as e:
        if "BUSYGROUP" in str(e):
            logger.info(f"Consumer group {CONSUMER_GROUP} already exists")
        else:
            raise

def run_stream_consumer(redis_client: redis.Redis):
    """Main stream consumer loop."""
    logger.info(f"Starting best odds worker for {SPORT}")
    logger.info(f"Worker ID: {WORKER_ID}")
    logger.info(f"Stream: {PROPS_ALT_STREAM}")
    logger.info(f"Consumer Group: {CONSUMER_GROUP}")
    
    # Ensure consumer group exists
    ensure_consumer_group(redis_client)
    
    last_log = time.time()
    last_cleanup = time.time()
    total_processed = 0
    total_added = 0
    total_updated = 0
    total_deleted = 0
    
    # Cleanup interval (5 minutes)
    CLEANUP_INTERVAL = 300
    
    while True:
        try:
            # Periodic cleanup of stale keys (every 5 minutes)
            if time.time() - last_cleanup > CLEANUP_INTERVAL:
                try:
                    # Get all currently active keys from HASH
                    current_keys = set(redis_client.hkeys(BEST_ODDS_ROWS) or [])
                    logger.info(f"Running cleanup check... {len(current_keys)} active keys")
                    
                    # Cleanup stale keys
                    del_keys = cleanup_stale_keys(redis_client, current_keys)
                    
                    if del_keys:
                        total_deleted += len(del_keys)
                        publish_deltas(redis_client, set(), set(), del_keys)
                        logger.info(f"Cleaned up {len(del_keys)} stale keys (total deleted: {total_deleted})")
                    
                    last_cleanup = time.time()
                except Exception as e:
                    logger.error(f"Cleanup error: {e}")
            
            # Read from stream
            messages = redis_client.xreadgroup(
                CONSUMER_GROUP,
                WORKER_ID,
                {PROPS_ALT_STREAM: '>'},
                count=STREAM_READ_COUNT,
                block=STREAM_BLOCK_MS
            )
            
            if not messages:
                # Log heartbeat every 60 seconds
                if time.time() - last_log > 60:
                    logger.info(f"Waiting for messages... (processed {total_processed} total)")
                    last_log = time.time()
                continue
            
            # Process messages
            batch_add = set()
            batch_upd = set()
            
            for stream_name, stream_messages in messages:
                for msg_id, msg_data in stream_messages:
                    total_processed += 1
                    
                    # Process message (with error handling to ensure ACK happens)
                    try:
                        add_keys, upd_keys = process_stream_message(redis_client, msg_data)
                        batch_add.update(add_keys)
                        batch_upd.update(upd_keys)
                    except Exception as e:
                        logger.error(f"Failed to process message {msg_id}: {e}")
                        # Continue to ACK even if processing failed
                    
                    # Acknowledge message (ALWAYS, even if processing failed)
                    try:
                        redis_client.xack(PROPS_ALT_STREAM, CONSUMER_GROUP, msg_id)
                    except Exception as e:
                        logger.warning(f"Failed to ACK message {msg_id}: {e}")
            
            # Publish batch deltas
            if batch_add or batch_upd:
                total_added += len(batch_add)
                total_updated += len(batch_upd)
                publish_deltas(redis_client, batch_add, batch_upd, set())
            
            # Log progress
            if time.time() - last_log > 30:
                logger.info(f"Processed {total_processed} messages (added {total_added}, updated {total_updated}, deleted {total_deleted})")
                last_log = time.time()
        
        except KeyboardInterrupt:
            logger.info("Shutting down gracefully...")
            break
        except Exception as e:
            logger.error(f"Stream read error: {e}")
            time.sleep(5)  # Back off on error

# ============================================================================
# Main Entry Point
# ============================================================================

def main():
    """Entry point."""
    try:
        redis_client = get_redis_client()
        
        # Test connection
        redis_client.ping()
        logger.info("Connected to Redis")
        
        # Run consumer
        run_stream_consumer(redis_client)
        
    except KeyboardInterrupt:
        logger.info("Shutdown requested")
        sys.exit(0)
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()

