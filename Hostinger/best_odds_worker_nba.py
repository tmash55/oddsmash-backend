#!/usr/bin/env python3
"""
NBA Best Odds Worker — Consumes props:nba:alt:x stream (alternate lines), finds best available
odds for each side at each line value across all sportsbooks.

Unlike the EV worker, this does NOT require both sides - it simply finds the best price
available for each side independently. Perfect for line shopping!

Usage:
    python3 best_odds_worker_nba.py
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

WORKER_ID = os.getenv("WORKER_ID", f"best_odds_worker_nba_{os.getpid()}")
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
SPORT = "nba"
PROPS_ALT_STREAM = f"props:{SPORT}:alt:x"  # Stream to consume
PROPS_ROWS_ALT_PREFIX = f"props:{SPORT}:rows:alt:"  # Alternate lines by SID
PROPS_SEEN = f"props:{SPORT}:seen"  # SET: all active SIDs (maintained by ingestor)

# Best Odds keys (sport-specific)
BEST_ODDS_ROWS = f"props:{SPORT}:best_odds:rows"  # HASH: {key} -> best odds data
BEST_ODDS_CS = f"props:{SPORT}:best_odds:cs"      # HASH: {key} -> checksum
BEST_ODDS_VERSION = f"props:{SPORT}:best_odds:v"  # Counter
BEST_ODDS_PUB = f"pub:props:{SPORT}:best_odds"    # Pub/sub channel
BEST_ODDS_BY_EVENT = f"props:{SPORT}:best_odds:by_event:"  # Sets by event
BEST_ODDS_BY_MARKET = f"props:{SPORT}:best_odds:by_market:"  # Sets by market
BEST_ODDS_SEEN = f"props:{SPORT}:best_odds:seen"  # SET: all active keys

# Best Odds sort keys (sport-specific)
BEST_ODDS_SORT_IMPROVEMENT = f"props:{SPORT}:best_odds:sort:improvement"  # Top deals by %
BEST_ODDS_SORT_ODDS = f"props:{SPORT}:best_odds:sort:odds"                # Top deals by raw odds
BEST_ODDS_SORT_PREGAME = f"props:{SPORT}:best_odds:sort:pregame"          # Pregame deals
BEST_ODDS_SORT_LIVE = f"props:{SPORT}:best_odds:sort:live"                # Live deals

# Global "all sports" keys (unified across NFL, NBA, NHL)
BEST_ODDS_ALL_SORT_IMPROVEMENT = "best_odds:all:sort:improvement"  # Top deals by % (all sports)
BEST_ODDS_ALL_SORT_ODDS = "best_odds:all:sort:odds"                # Top deals by odds (all sports)
BEST_ODDS_ALL_SORT_PREGAME = "best_odds:all:sort:pregame"          # Pregame deals (all sports)
BEST_ODDS_ALL_SORT_LIVE = "best_odds:all:sort:live"                # Live deals (all sports)
BEST_ODDS_ALL_VERSION = "best_odds:all:v"                          # Global version counter
BEST_ODDS_ALL_PUB = "pub:best_odds:all"                            # Global pub/sub channel

CONSUMER_GROUP = f"bestodds-{SPORT}-workers"

# Processing config
STREAM_READ_COUNT = 256
STREAM_BLOCK_MS = 200
MIN_BOOKS_TO_COMPARE = 2  # Need at least 2 books to show "best"
TOP_K_LIMIT = int(os.getenv("BEST_ODDS_TOP_K_LIMIT", "2000"))  # Max entries in sort ZSETs
BOOTSTRAP_CHUNK_SIZE = 500  # Process SIDs in chunks during bootstrap

# Logging
logger.add("/opt/oddsmash/logs/best_odds_worker_nba.log", rotation="10 MB", retention="14 days")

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
    sid: Optional[str] = None            # Source SID (for deletion tracking)
    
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
        # Include best values plus a stable signature of book composition and link
        # to update when books rotate/links change even if best/avg stay the same.
        try:
            books_sig_items = [f"{b.get('book','')}:{int(b.get('price',0))}" for b in self.all_books or []]
        except Exception:
            books_sig_items = []
        books_sig_items_sorted = sorted(books_sig_items)
        books_sig = "|".join(books_sig_items_sorted)
        link_hash = hashlib.sha1((self.best_link or "").encode()).hexdigest()
        data = f"{self.best_book}:{self.best_price}:{self.num_books}:{self.avg_price}:{link_hash}:{books_sig}"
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

def extract_best_odds_from_family(family: Dict[str, Any], sid: Optional[str] = None) -> List[BestOddsEntry]:
    """
    Extract best odds for each side at each line from alternate lines family.
    
    Unlike EV calculation, this:
    - Does NOT require both sides to be present
    - Simply finds the max odds for each side independently
    - Needs at least 2 books for meaningful comparison
    
    Args:
        family: Alternate lines structure from props:nba:rows:alt:{sid}
        sid: Source SID (for deletion tracking)
        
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
    
    # Process each line value separately
    for line_entry in lines:
        ln = line_entry.get("ln")
        if ln is None:
            continue
        
        books_at_line = line_entry.get("books", {})
        
        if len(books_at_line) < MIN_BOOKS_TO_COMPARE:
            continue
        
        # Separate books by side (over/under)
        over_books = []
        under_books = []
        
        for book, sides in books_at_line.items():
            if not isinstance(sides, dict):
                continue
            
            # Collect over side
            over_data = sides.get("over")
            if over_data:
                over_price = over_data.get("price")
                if over_price is not None:
                    try:
                        price_int = int(over_price)
                        over_books.append({
                            "book": book,
                            "price": price_int,
                            "link": over_data.get("u", "")
                        })
                    except (ValueError, TypeError):
                        pass
            
            # Collect under side
            under_data = sides.get("under")
            if under_data:
                under_price = under_data.get("price")
                if under_price is not None:
                    try:
                        price_int = int(under_price)
                        under_books.append({
                            "book": book,
                            "price": price_int,
                            "link": under_data.get("u", "")
                        })
                    except (ValueError, TypeError):
                        pass
        
        # Process over side if we have enough books
        if len(over_books) >= MIN_BOOKS_TO_COMPARE:
            # Find best (highest odds = best for bettor)
            best_over = max(over_books, key=lambda b: b["price"])
            
            # Calculate average (must convert to decimal first!)
            avg_decimal = sum(american_to_decimal(b["price"]) for b in over_books) / len(over_books)
            avg_over_price = decimal_to_american(avg_decimal)
            
            # Calculate improvement
            improvement = calculate_price_improvement(best_over["price"], avg_over_price)
            
            entries.append(BestOddsEntry(
                eid=eid,
                ent=ent,
                mkt=mkt,
                ln=ln,
                side="o",
                best_book=best_over["book"],
                best_price=best_over["price"],
                best_link=best_over["link"],
                num_books=len(over_books),
                avg_price=avg_over_price,
                price_improvement=improvement,
                all_books=over_books,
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
        
        # Process under side if we have enough books
        if len(under_books) >= MIN_BOOKS_TO_COMPARE:
            # Find best (highest odds = best for bettor)
            best_under = max(under_books, key=lambda b: b["price"])
            
            # Calculate average (must convert to decimal first!)
            avg_decimal = sum(american_to_decimal(b["price"]) for b in under_books) / len(under_books)
            avg_under_price = decimal_to_american(avg_decimal)
            
            # Calculate improvement
            improvement = calculate_price_improvement(best_under["price"], avg_under_price)
            
            entries.append(BestOddsEntry(
                eid=eid,
                ent=ent,
                mkt=mkt,
                ln=ln,
                side="u",
                best_book=best_under["book"],
                best_price=best_under["price"],
                best_link=best_under["link"],
                num_books=len(under_books),
                avg_price=avg_under_price,
                price_improvement=improvement,
                all_books=under_books,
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

def delete_best_odds_keys_for_sid(redis_client: redis.Redis, sid: str, keys_to_delete: List[str]) -> int:
    """Delete a subset of best-odds keys for a specific SID and update indexes."""
    if not keys_to_delete:
        return 0
    pipe = redis_client.pipeline(transaction=False)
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
            # Remove from global ZSETs
            global_key = f"{SPORT}:{key}"
            pipe.zrem(BEST_ODDS_ALL_SORT_IMPROVEMENT, global_key)
            pipe.zrem(BEST_ODDS_ALL_SORT_ODDS, global_key)
            pipe.zrem(BEST_ODDS_ALL_SORT_PREGAME, global_key)
            pipe.zrem(BEST_ODDS_ALL_SORT_LIVE, global_key)
            # Seen set
            pipe.srem(BEST_ODDS_SEEN, key)
            # Remove from SID index set
            pipe.srem(f"best_odds:sid_index:{sid}", key)
    try:
        pipe.execute()
        return len(keys_to_delete)
    except Exception as e:
        logger.error(f"Failed to delete subset of best odds keys: {e}")
        return 0

def delete_best_odds_for_sids(redis_client: redis.Redis, deleted_sids: List[str]) -> Set[str]:
    """
    Delete all best odds keys associated with the given SIDs using the SID index.
    Returns the set of deleted best-odds keys.
    """
    if not deleted_sids:
        return set()
    
    # Use SID index for direct lookup (much faster and more reliable)
    keys_to_delete: List[str] = []
    for sid in deleted_sids:
        if isinstance(sid, bytes):
            sid = sid.decode()
        
        # Get all best odds keys that were created from this SID
        try:
            sid_keys = redis_client.smembers(f"best_odds:sid_index:{sid}")
            if sid_keys:
                # Decode bytes if necessary
                sid_keys = [k.decode() if isinstance(k, bytes) else k for k in sid_keys]
                keys_to_delete.extend(sid_keys)
        except Exception as e:
            logger.warning(f"Failed to fetch SID index for {sid}: {e}")
    
    if not keys_to_delete:
        logger.info("No best odds keys to delete")
        return set()
    
    logger.info(f"Deleting {len(keys_to_delete)} best odds keys")
    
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
        pipe.delete(f"best_odds:sid_index:{sid}")
    
    try:
        pipe.execute()
        logger.info(f"Successfully deleted {len(keys_to_delete)} best odds keys")
        return set(keys_to_delete)
    except Exception as e:
        logger.error(f"Failed to delete best odds keys: {e}")
        return set()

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
                deleted_keys = delete_best_odds_for_sids(redis_client, deleted_sids)
                # Publish deletions immediately so subscribers update in real-time
                if deleted_keys:
                    publish_deltas(redis_client, set(), set(), deleted_keys)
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

    # Diff-based deletion: remove keys that existed for this SID but are no longer produced
    try:
        existing_keys = set(redis_client.smembers(f"best_odds:sid_index:{sid}") or [])
        existing_keys = {k.decode() if isinstance(k, bytes) else k for k in existing_keys}
    except Exception:
        existing_keys = set()
    new_keys = {e.to_key() for e in entries}
    to_delete = list(existing_keys - new_keys)
    if to_delete:
        deleted_count = delete_best_odds_keys_for_sid(redis_client, sid, to_delete)
        if deleted_count:
            publish_deltas(redis_client, set(), set(), set(to_delete))
    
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
    CLEANUP_INTERVAL = 300  # 5 minutes
    
    while True:
        try:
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
            
            # Periodic cleanup of stale keys
            if time.time() - last_cleanup > CLEANUP_INTERVAL:
                try:
                    current_keys = set(redis_client.hkeys(BEST_ODDS_ROWS) or [])
                    del_keys = cleanup_stale_keys(redis_client, current_keys)
                    if del_keys:
                        total_deleted += len(del_keys)
                        publish_deltas(redis_client, set(), set(), del_keys)
                    last_cleanup = time.time()
                except Exception as e:
                    logger.error(f"Cleanup error: {e}")
            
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
# Bootstrap Function
# ============================================================================

def process_sid_for_bootstrap(redis_client: redis.Redis, sid: str) -> Tuple[Set[str], Set[str]]:
    """Process a single SID during bootstrap. Returns (add_keys, upd_keys)."""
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
    
    # Write to Redis (no diff-based deletion during bootstrap - just add/update)
    add_keys, upd_keys = write_best_odds(redis_client, entries)
    
    return add_keys, upd_keys

def bootstrap_existing_props(redis_client: redis.Redis):
    """
    Bootstrap best odds computation from ALL existing alternate lines.
    
    This reads from props:nba:seen (maintained by the ingestor) to get all
    active SIDs and processes each one to generate best odds.
    
    Use this after cleanup or when best odds data needs full regeneration.
    """
    logger.info(f"Starting bootstrap from {PROPS_SEEN}...")
    
    try:
        seen_sids = list(redis_client.smembers(PROPS_SEEN) or [])
    except Exception as e:
        logger.error(f"Failed to read {PROPS_SEEN}: {e}")
        return
    
    # Already decoded strings with decode_responses=True
    seen_sids = [str(s) for s in seen_sids]
    total = len(seen_sids)
    logger.info(f"Found {total} existing props SIDs to process")
    
    if total == 0:
        logger.warning("No SIDs found in PROPS_SEEN - is the ingestor running?")
        return
    
    total_added = 0
    total_updated = 0
    start_time = time.time()
    
    # Process in chunks
    for i in range(0, total, BOOTSTRAP_CHUNK_SIZE):
        chunk = seen_sids[i:i + BOOTSTRAP_CHUNK_SIZE]
        chunk_add = set()
        chunk_upd = set()
        
        for sid in chunk:
            try:
                add_keys, upd_keys = process_sid_for_bootstrap(redis_client, sid)
                chunk_add.update(add_keys)
                chunk_upd.update(upd_keys)
            except Exception as e:
                logger.error(f"Failed to process SID {sid}: {e}")
        
        total_added += len(chunk_add)
        total_updated += len(chunk_upd)
        
        # Publish deltas for this chunk
        if chunk_add or chunk_upd:
            publish_deltas(redis_client, chunk_add, chunk_upd, set())
        
        logger.info(f"Bootstrap progress: {min(i + BOOTSTRAP_CHUNK_SIZE, total)}/{total} SIDs processed")
        
        # Small delay to avoid overwhelming Redis
        time.sleep(0.1)
    
    elapsed = time.time() - start_time
    logger.info(f"Bootstrap complete: processed {total} SIDs in {elapsed:.1f}s (added {total_added}, updated {total_updated})")
    
    # Update the SEEN set with all current keys
    try:
        current_keys = set(redis_client.hkeys(BEST_ODDS_ROWS) or [])
        if current_keys:
            pipe = redis_client.pipeline(transaction=False)
            pipe.delete(BEST_ODDS_SEEN)
            pipe.sadd(BEST_ODDS_SEEN, *list(current_keys))
            pipe.execute()
            logger.info(f"Updated BEST_ODDS_SEEN with {len(current_keys)} keys")
    except Exception as e:
        logger.error(f"Failed to update SEEN set: {e}")

# ============================================================================
# Main Entry Point
# ============================================================================

def main():
    """Entry point."""
    import argparse
    
    parser = argparse.ArgumentParser(description="NBA Best Odds Worker")
    parser.add_argument(
        "--bootstrap",
        action="store_true",
        help="Bootstrap best odds from all existing alternate lines, then start consumer"
    )
    parser.add_argument(
        "--bootstrap-only",
        action="store_true", 
        help="Only run bootstrap (don't start stream consumer)"
    )
    args = parser.parse_args()
    
    try:
        redis_client = get_redis_client()
        
        # Test connection
        redis_client.ping()
        logger.info("Connected to Redis")
        
        # Run bootstrap if requested
        if args.bootstrap or args.bootstrap_only:
            logger.info("Running bootstrap...")
            bootstrap_existing_props(redis_client)
            
            if args.bootstrap_only:
                logger.info("Bootstrap complete. Exiting (--bootstrap-only mode).")
                sys.exit(0)
        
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