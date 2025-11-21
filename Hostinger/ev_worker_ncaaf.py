#!/usr/bin/env python3
"""
NCAAF EV Worker — Consumes props:ncaaf:alt:x stream (alternate lines), computes Positive-EV using
Additive/Multiplicative/Power devigging, persists to ev:ncaaf:*, publishes to pub:ev:ncaaf.

Usage:
    python3 ev_worker_ncaaf.py
"""

import os
import sys
import json
import time
import logging
import hashlib
from datetime import datetime, timezone
from typing import Dict, List, Set, Tuple, Optional, Any
from dataclasses import dataclass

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

WORKER_ID = os.getenv("WORKER_ID", f"ev_worker_ncaaf_{os.getpid()}")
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
SPORT = "ncaaf"
PROPS_STREAM = f"props:{SPORT}:x"
PROPS_ALT_STREAM = f"props:{SPORT}:alt:x"  # New: alternate lines stream
PROPS_SEEN = f"props:{SPORT}:seen"
PROPS_ROWS_PRIM = f"props:{SPORT}:rows:prim"
PROPS_ROWS_ALT_PREFIX = f"props:{SPORT}:rows:alt:"  # Alternate lines by SID

EV_VERSION_KEY = f"ev:{SPORT}:v"
EV_PUB_CHANNEL = f"pub:ev:{SPORT}"
EV_ROWS = f"ev:{SPORT}:rows"
EV_CS = f"ev:{SPORT}:cs"
EV_SORT_PRE_FMT = f"ev:{SPORT}:sort:pregame:{{mkt}}:best"
EV_SORT_LIVE_FMT = f"ev:{SPORT}:sort:live:{{mkt}}:best"
EV_BY_EVENT_FMT = f"ev:{SPORT}:by_event:{{eid}}"
EV_LISTED = f"ev:{SPORT}:listed"  # HASH: {seid: '1'} for hysteresis tracking

# Global mirror keys (unified across all sports)
EV_ALL_VERSION_KEY = "ev:all:v"
EV_ALL_PUB_CHANNEL = "pub:ev:all"
EV_ALL_SORT_PRE = "ev:all:sort:pregame:best"
EV_ALL_SORT_LIVE = "ev:all:sort:live:best"

CONSUMER_GROUP = f"evcg:{SPORT}"
ALT_CONSUMER_GROUP = f"evcg_alt:{SPORT}"  # Consumer group for alternate stream

# Processing config
BOOTSTRAP_CHUNK_SIZE = 2000
STREAM_READ_COUNT = 256
STREAM_BLOCK_MS = 200
MIN_EV_PCT = 0.0  # Store all EV (can filter on read)
EPSILON = 1e-9

# Hysteresis thresholds (Phase 1)
EV_ENTER_THRESHOLD = float(os.getenv("EV_ENTER_THRESHOLD", "0.003"))  # 0.3% - enter listing
EV_EXIT_THRESHOLD = float(os.getenv("EV_EXIT_THRESHOLD", "-0.001"))   # -0.1% - exit listing
EV_ZSET_TOPK = int(os.getenv("EV_ZSET_TOPK", "200"))  # Keep top 200 per ZSET

# Logging (loguru - same as ingestor)
logger.add("/opt/oddsmash/logs/ev_worker_ncaaf.log", rotation="10 MB", retention="14 days")

# ============================================================================
# Devig & EV Math
# ============================================================================

def american_to_decimal(odds: int) -> float:
    """Convert American odds to decimal."""
    if odds > 0:
        return 1.0 + odds / 100.0
    else:
        return 1.0 + 100.0 / abs(odds)

def implied_prob(odds: int) -> float:
    """Raw implied probability from American odds."""
    dec = american_to_decimal(odds)
    return 1.0 / dec if dec > 0 else 0.0

def devig_multiplicative(q_over: float, q_under: float) -> Tuple[float, float]:
    """Multiplicative devig: p = q / (q_over + q_under)."""
    s = q_over + q_under
    if s < EPSILON:
        return 0.5, 0.5
    return q_over / s, q_under / s

def devig_additive(q_over: float, q_under: float) -> Tuple[float, float]:
    """Additive devig: subtract half the vig from each side, renormalize."""
    s = q_over + q_under
    alpha = max((s - 1.0) / 2.0, 0.0)
    p_over = max(q_over - alpha, EPSILON)
    p_under = max(q_under - alpha, EPSILON)
    total = p_over + p_under
    if total < EPSILON:
        return 0.5, 0.5
    return p_over / total, p_under / total

def devig_power(q_over: float, q_under: float, max_iter: int = 24, return_beta: bool = False) -> Tuple[float, ...]:
    """Power devig: find β s.t. q_over^β + q_under^β = 1, then p = q^β."""
    if q_over < EPSILON or q_under < EPSILON:
        p_over, p_under = devig_multiplicative(q_over, q_under)
        return (p_over, p_under, None) if return_beta else (p_over, p_under)
    
    # Bisection search for beta
    lo, hi = 0.2, 5.0
    for _ in range(max_iter):
        beta = (lo + hi) / 2.0
        s = pow(q_over, beta) + pow(q_under, beta)
        if abs(s - 1.0) < 1e-9:
            break
        if s > 1.0:
            lo = beta
        else:
            hi = beta
    
    beta = (lo + hi) / 2.0
    p_over_raw = pow(q_over, beta)
    p_under_raw = pow(q_under, beta)
    total = p_over_raw + p_under_raw
    if total < EPSILON:
        return (0.5, 0.5, beta) if return_beta else (0.5, 0.5)
    
    p_over = p_over_raw / total
    p_under = p_under_raw / total
    return (p_over, p_under, beta) if return_beta else (p_over, p_under)

def compute_ev_pct(p_fair: float, decimal_odds: float) -> float:
    """EV% = p_fair * decimal_odds - 1."""
    return p_fair * decimal_odds - 1.0

def round_float(val: float, decimals: int = 6) -> float:
    """Round float for stable checksumming."""
    return round(val, decimals)

# ============================================================================
# Data Structures
# ============================================================================

@dataclass
class EVRow:
    """Single EV row for a book/side combination."""
    seid: str
    sport: str
    eid: str
    ent: str
    mkt: str
    line: float
    side: str
    book: str
    odds: Dict[str, Any]  # {"am": -110, "dec": 1.909, "ts": ...}
    links: Dict[str, Any]  # {"desktop": "https://...", "mobile": "https://..." or null}
    devig: Dict[str, Dict[str, float]]  # {"p_fair": {"add": 0.48, "mult": 0.47, "pow": 0.48}}
    ev: Dict[str, float]  # {"add": -0.072, "mult": -0.098, "pow": -0.083}
    rollup: Dict[str, Any]  # {"best_case": -0.072, "worst_case": -0.098, "best_method": "add"}
    meta: Dict[str, Any]  # {"scope": "pregame", "last_computed": ...}

    def to_json(self) -> str:
        """Serialize to JSON string."""
        return json.dumps({
            "seid": self.seid,
            "sport": self.sport,
            "eid": self.eid,
            "ent": self.ent,
            "mkt": self.mkt,
            "line": self.line,
            "side": self.side,
            "book": self.book,
            "odds": self.odds,
            "links": self.links,
            "devig": self.devig,
            "ev": self.ev,
            "rollup": self.rollup,
            "meta": self.meta,
        }, separators=(",", ":"))

    def checksum(self) -> str:
        """Compute stable checksum for change detection."""
        return hashlib.sha1(self.to_json().encode()).hexdigest()[:16]

# ============================================================================
# EV Computation
# ============================================================================

def make_seid(sport: str, eid: str, ent: str, mkt: str, line: float, side: str, book: str) -> str:
    """Build stable SEID: ncaaf:{eid}:{ent}:{mkt}:{line}:{side}:{book}."""
    line_str = f"{line:.1f}" if line != 0 else "NA"
    return f"{sport}:{eid}:{ent}:{mkt}:{line_str}:{side}:{book}"

def compute_ev_for_props_row(row: Dict[str, Any]) -> List[EVRow]:
    """
    Given a props row, compute EV rows for all books that have both over and under.
    Returns a list of EVRow objects (one per book/side).
    """
    ev_rows = []
    
    sid = row.get("sid", "")
    eid = row.get("eid", "")
    ent = row.get("ent", "")
    mkt = row.get("mkt", "")
    ln = row.get("ln", 0.0)
    books = row.get("books", {})
    ev_meta = row.get("ev", {})
    is_live = ev_meta.get("live", False)
    scope = "live" if is_live else "pregame"
    ts = row.get("ts", int(time.time() * 1000))
    
    if not (eid and ent and mkt):
        return []
    
    # Process each book
    for book, sides in books.items():
        if not isinstance(sides, dict):
            continue
        
        over_data = sides.get("over")
        under_data = sides.get("under")
        
        # Must have both sides for 2-way EV
        if not (over_data and under_data):
            continue
        
        over_price = over_data.get("price")
        under_price = under_data.get("price")
        
        if over_price is None or under_price is None:
            continue
        
        # Extract links (desktop and mobile)
        over_desktop = over_data.get("u") or over_data.get("desktop") or ""
        over_mobile = over_data.get("m") or over_data.get("mobile") or None
        under_desktop = under_data.get("u") or under_data.get("desktop") or ""
        under_mobile = under_data.get("m") or under_data.get("mobile") or None
        
        # Convert to int if needed
        try:
            over_am = int(over_price)
            under_am = int(under_price)
        except (ValueError, TypeError):
            continue
        
        # Compute implied probs
        q_over = implied_prob(over_am)
        q_under = implied_prob(under_am)
        
        if q_over < EPSILON or q_under < EPSILON:
            continue
        
        # Compute sum for devig inputs
        S = q_over + q_under
        
        # Devig with all three methods
        p_add_over, p_add_under = devig_additive(q_over, q_under)
        p_mult_over, p_mult_under = devig_multiplicative(q_over, q_under)
        p_pow_over, p_pow_under, beta = devig_power(q_over, q_under, return_beta=True)
        
        # Decimal odds
        dec_over = american_to_decimal(over_am)
        dec_under = american_to_decimal(under_am)
        
        # Compute EV% for each method
        ev_add_over = compute_ev_pct(p_add_over, dec_over)
        ev_mult_over = compute_ev_pct(p_mult_over, dec_over)
        ev_pow_over = compute_ev_pct(p_pow_over, dec_over)
        
        ev_add_under = compute_ev_pct(p_add_under, dec_under)
        ev_mult_under = compute_ev_pct(p_mult_under, dec_under)
        ev_pow_under = compute_ev_pct(p_pow_under, dec_under)
        
        # Rollup: best_case = max EV, worst_case = min EV
        ev_methods_over = {"add": ev_add_over, "mult": ev_mult_over, "pow": ev_pow_over}
        ev_methods_under = {"add": ev_add_under, "mult": ev_mult_under, "pow": ev_pow_under}
        
        best_over = max(ev_methods_over.values())
        worst_over = min(ev_methods_over.values())
        best_method_over = max(ev_methods_over, key=ev_methods_over.get)
        
        best_under = max(ev_methods_under.values())
        worst_under = min(ev_methods_under.values())
        best_method_under = max(ev_methods_under, key=ev_methods_under.get)
        
        # Build devig inputs (for auditability)
        devig_inputs = {
            "over_am": over_am,
            "under_am": under_am,
            "q_over": round_float(q_over, 6),
            "q_under": round_float(q_under, 6),
            "S": round_float(S, 6),
            "n": 2
        }
        
        devig_params = {
            "beta": round_float(beta, 4) if beta is not None else None
        }
        
        # Build OVER row
        seid_over = make_seid(SPORT, eid, ent, mkt, ln, "over", book)
        ev_rows.append(EVRow(
            seid=seid_over,
            sport=SPORT,
            eid=eid,
            ent=ent,
            mkt=mkt,
            line=round_float(ln, 1),
            side="over",
            book=book,
            odds={
                "am": over_am,
                "dec": round_float(dec_over, 5),
                "ts": ts
            },
            links={
                "desktop": over_desktop,
                "mobile": over_mobile
            },
            devig={
                "inputs": devig_inputs,
                "params": devig_params,
                "p_fair": {
                    "add": round_float(p_add_over, 6),
                    "mult": round_float(p_mult_over, 6),
                    "pow": round_float(p_pow_over, 6)
                }
            },
            ev={
                "add": round_float(ev_add_over, 4),
                "mult": round_float(ev_mult_over, 4),
                "pow": round_float(ev_pow_over, 4)
            },
            rollup={
                "best_case": round_float(best_over, 4),
                "worst_case": round_float(worst_over, 4),
                "best_method": best_method_over
            },
            meta={
                "scope": scope,
                "last_computed": int(time.time() * 1000)
            }
        ))
        
        # Build UNDER row
        seid_under = make_seid(SPORT, eid, ent, mkt, ln, "under", book)
        ev_rows.append(EVRow(
            seid=seid_under,
            sport=SPORT,
            eid=eid,
            ent=ent,
            mkt=mkt,
            line=round_float(ln, 1),
            side="under",
            book=book,
            odds={
                "am": under_am,
                "dec": round_float(dec_under, 5),
                "ts": ts
            },
            links={
                "desktop": under_desktop,
                "mobile": under_mobile
            },
            devig={
                "inputs": devig_inputs,
                "params": devig_params,
                "p_fair": {
                    "add": round_float(p_add_under, 6),
                    "mult": round_float(p_mult_under, 6),
                    "pow": round_float(p_pow_under, 6)
                }
            },
            ev={
                "add": round_float(ev_add_under, 4),
                "mult": round_float(ev_mult_under, 4),
                "pow": round_float(ev_pow_under, 4)
            },
            rollup={
                "best_case": round_float(best_under, 4),
                "worst_case": round_float(worst_under, 4),
                "best_method": best_method_under
            },
            meta={
                "scope": scope,
                "last_computed": int(time.time() * 1000)
            }
        ))
    
    return ev_rows

# ============================================================================
# Redis Write Operations
# ============================================================================

def should_list(was_listed: bool, best_case: float) -> bool:
    """
    Hysteresis logic: different thresholds for entering vs exiting the listing.
    - Enter when best_case >= +0.3% (prevents noise from marginal EV)
    - Exit when best_case <= -0.1% (prevents flapping near zero)
    """
    if was_listed:
        return best_case > EV_EXIT_THRESHOLD
    else:
        return best_case >= EV_ENTER_THRESHOLD

def write_ev_rows(redis_client: redis.Redis, ev_rows: List[EVRow]) -> Tuple[Set[str], Set[str], Set[str]]:
    """
    Write EV rows to Redis with:
    - Checksum-based change detection
    - Hysteresis thresholds for listing
    - Global mirrors (ev:all:*) for unified frontend access
    - Top-K bounding to keep ZSETs small
    
    Returns (add_seids, upd_seids, del_seids).
    """
    if not ev_rows:
        return set(), set(), set()
    
    add_seids = set()
    upd_seids = set()
    del_seids = set()
    
    # Batch read existing state
    seids = [row.seid for row in ev_rows]
    try:
        existing_cs = redis_client.hmget(EV_CS, seids)
        listing_states = redis_client.hmget(EV_LISTED, seids)
    except Exception as e:
        logger.warning(f"Failed to read existing state: {e}")
        existing_cs = [None] * len(seids)
        listing_states = [None] * len(seids)
    
    # Build write pipeline
    pipe = redis_client.pipeline(transaction=False)
    
    for i, ev_row in enumerate(ev_rows):
        seid = ev_row.seid
        new_cs = ev_row.checksum()
        old_cs = existing_cs[i]
        
        # Skip if unchanged
        if old_cs and str(old_cs) == new_cs:
            continue
        
        # Hysteresis logic
        score = ev_row.rollup.get("best_case", 0.0)
        was_listed = listing_states[i] == '1'
        now_listed = should_list(was_listed, score)
        
        scope = ev_row.meta.get("scope", "pregame")
        mkt = ev_row.mkt
        
        # Always persist full row (for auditing, analytics)
        pipe.hset(EV_ROWS, seid, ev_row.to_json())
        pipe.hset(EV_CS, seid, new_cs)
        
        if now_listed:
            # Add to sport-specific ZSETs
            pipe.zadd(EV_SORT_PRE_FMT.format(mkt=mkt) if scope == "pregame" else EV_SORT_LIVE_FMT.format(mkt=mkt), {seid: score})
            pipe.zremrangebyrank(EV_SORT_PRE_FMT.format(mkt=mkt) if scope == "pregame" else EV_SORT_LIVE_FMT.format(mkt=mkt), 0, -(EV_ZSET_TOPK + 1))
            
            # Add to global mirrors (unified across all sports)
            pipe.zadd(EV_ALL_SORT_PRE if scope == "pregame" else EV_ALL_SORT_LIVE, {seid: score})
            pipe.zremrangebyrank(EV_ALL_SORT_PRE if scope == "pregame" else EV_ALL_SORT_LIVE, 0, -(EV_ZSET_TOPK + 1))
            
            # Add to event index
            pipe.sadd(EV_BY_EVENT_FMT.format(eid=ev_row.eid), seid)
            
            # Mark as listed
            pipe.hset(EV_LISTED, seid, '1')
            
            # Track state change for publishing
            if not was_listed:
                add_seids.add(seid)
            elif old_cs is not None:
                upd_seids.add(seid)
        else:
            # Remove from ZSETs (both sport and global)
            pipe.zrem(EV_SORT_PRE_FMT.format(mkt=mkt), seid)
            pipe.zrem(EV_SORT_LIVE_FMT.format(mkt=mkt), seid)
            pipe.zrem(EV_ALL_SORT_PRE, seid)
            pipe.zrem(EV_ALL_SORT_LIVE, seid)
            
            # Remove from event index
            pipe.srem(EV_BY_EVENT_FMT.format(eid=ev_row.eid), seid)
            
            # Remove listing flag
            pipe.hdel(EV_LISTED, seid)
            
            # Track state change for publishing
            if was_listed:
                del_seids.add(seid)
    
    try:
        pipe.execute()
    except Exception as e:
        logger.error(f"Failed to write EV rows: {e}")
        return set(), set(), set()
    
    return add_seids, upd_seids, del_seids

def delete_ev_rows(redis_client: redis.Redis, seids: List[str]) -> Set[str]:
    """
    Delete EV rows from Redis.
    Returns set of deleted SEIDs.
    """
    if not seids:
        return set()
    
    # Batch read rows to get metadata for cleanup
    try:
        rows_json = redis_client.hmget(EV_ROWS, seids)
    except Exception as e:
        logger.warning(f"Failed to read rows for deletion: {e}")
        rows_json = [None] * len(seids)
    
    pipe = redis_client.pipeline(transaction=False)
    del_seids = set()
    
    for i, seid in enumerate(seids):
        row_json = rows_json[i]
        if not row_json:
            continue
        
        try:
            row = json.loads(row_json)
        except Exception:
            continue
        
        mkt = row.get("mkt", "")
        eid = row.get("eid", "")
        scope = row.get("meta", {}).get("scope", "pregame")
        
        # Remove from all indexes
        pipe.hdel(EV_ROWS, seid)
        pipe.hdel(EV_CS, seid)
        
        if mkt:
            if scope == "live":
                pipe.zrem(EV_SORT_LIVE_FMT.format(mkt=mkt), seid)
            else:
                pipe.zrem(EV_SORT_PRE_FMT.format(mkt=mkt), seid)
        
        if eid:
            pipe.srem(EV_BY_EVENT_FMT.format(eid=eid), seid)
        
        del_seids.add(seid)
    
    try:
        pipe.execute()
    except Exception as e:
        logger.error(f"Failed to delete EV rows: {e}")
        return set()
    
    return del_seids

def publish_ev_deltas(redis_client: redis.Redis, add_seids: Set[str], upd_seids: Set[str], del_seids: Set[str]):
    """
    Publish EV deltas to both sport-specific and global channels.
    Increments both ev:{sport}:v and ev:all:v for version tracking.
    """
    if not (add_seids or upd_seids or del_seids):
        return
    
    try:
        # Increment both sport and global versions
        pipe = redis_client.pipeline(transaction=False)
        pipe.incr(EV_VERSION_KEY)
        pipe.incr(EV_ALL_VERSION_KEY)
        results = pipe.execute()
        
        v_sport = int(results[0]) if results else 0
        v_all = int(results[1]) if len(results) > 1 else 0
        
        # Build messages
        msg_sport = json.dumps({
            "v": v_sport,
            "add": list(add_seids)[:500],
            "upd": list(upd_seids)[:500],
            "del": list(del_seids)[:500],
        }, separators=(",", ":"))
        
        msg_all = json.dumps({
            "v": v_all,
            "sport": SPORT,  # Include sport tag for global channel
            "add": list(add_seids)[:500],
            "upd": list(upd_seids)[:500],
            "del": list(del_seids)[:500],
        }, separators=(",", ":"))
        
        # Publish to both channels
        redis_client.publish(EV_PUB_CHANNEL, msg_sport)
        redis_client.publish(EV_ALL_PUB_CHANNEL, msg_all)
        
        logger.info(f"Published EV deltas: v_sport={v_sport} v_all={v_all} add={len(add_seids)} upd={len(upd_seids)} del={len(del_seids)}")
    except Exception as e:
        logger.error(f"Failed to publish EV deltas: {e}")

    # Durable streams for replay (best-effort; do not fail the call)
    try:
        redis_client.xadd(
            f"ev:{SPORT}:x",
            {
                "v": str(v_sport),
                "sport": SPORT,
                "add": json.dumps(list(add_seids)[:500]),
                "upd": json.dumps(list(upd_seids)[:500]),
                "del": json.dumps(list(del_seids)[:500]),
                "ts": str(int(time.time() * 1000)),
            },
            maxlen=20000,
            approximate=True,
        )
        redis_client.xadd(
            "ev:all:x",
            {
                "v": str(v_all),
                "sport": SPORT,
                "add": json.dumps(list(add_seids)[:500]),
                "upd": json.dumps(list(upd_seids)[:500]),
                "del": json.dumps(list(del_seids)[:500]),
                "ts": str(int(time.time() * 1000)),
            },
            maxlen=50000,
            approximate=True,
        )
    except Exception as e:
        logger.warning(f"Failed to xadd EV streams: {e}")

def compute_ev_from_alternate_lines(family: Dict[str, Any]) -> List[EVRow]:
    """
    Compute EV from alternate lines family structure.
    Groups books by line value and computes EV for each specific line.
    This ensures apples-to-apples comparison (same line across different books).
    
    Args:
        family: Alternate lines structure from props:ncaaf:rows:alt:{sid}
        
    Returns:
        List of EVRow objects (one per book/side/line)
    """
    ev_rows = []
    
    # Extract metadata
    eid = family.get("eid", "")
    ent = family.get("ent", "")
    mkt = family.get("mkt", "")
    ev_meta = family.get("ev", {})
    is_live = ev_meta.get("live", False)
    scope = "live" if is_live else "pregame"
    ts = family.get("ts", int(time.time() * 1000))
    
    if not (eid and ent and mkt):
        return []
    
    lines = family.get("lines", [])
    
    # Process each line value separately
    for line_entry in lines:
        ln = line_entry.get("ln")
        if ln is None:
            continue
        
        books_at_line = line_entry.get("books", {})
        
        # Need at least 2 books offering this specific line for EV calculation
        if len(books_at_line) < 2:
            continue
        
        # Collect all books that have both over and under at this line
        valid_books = []
        for book, sides in books_at_line.items():
            if not isinstance(sides, dict):
                continue
            
            over_data = sides.get("over")
            under_data = sides.get("under")
            
            # Must have both sides
            if not (over_data and under_data):
                continue
            
            over_price = over_data.get("price")
            under_price = under_data.get("price")
            
            if over_price is None or under_price is None:
                continue
            
            try:
                over_am = int(over_price)
                under_am = int(under_price)
            except (ValueError, TypeError):
                continue
            
            # Extract links
            over_desktop = over_data.get("u", "")
            over_mobile = over_data.get("m") or None
            under_desktop = under_data.get("u", "")
            under_mobile = under_data.get("m") or None
            
            valid_books.append({
                "book": book,
                "over_am": over_am,
                "under_am": under_am,
                "over_desktop": over_desktop,
                "over_mobile": over_mobile,
                "under_desktop": under_desktop,
                "under_mobile": under_mobile
            })
        
        # Need at least 2 books for meaningful EV
        if len(valid_books) < 2:
            continue
        
        # Compute EV for each book at this specific line
        for book_data in valid_books:
            book = book_data["book"]
            over_am = book_data["over_am"]
            under_am = book_data["under_am"]
            
            # Compute implied probs
            q_over = implied_prob(over_am)
            q_under = implied_prob(under_am)
            
            if q_over < EPSILON or q_under < EPSILON:
                continue
            
            # Compute sum for devig inputs
            S = q_over + q_under
            
            # Devig with all three methods
            p_add_over, p_add_under = devig_additive(q_over, q_under)
            p_mult_over, p_mult_under = devig_multiplicative(q_over, q_under)
            p_pow_over, p_pow_under, beta = devig_power(q_over, q_under, return_beta=True)
            
            # Decimal odds
            dec_over = american_to_decimal(over_am)
            dec_under = american_to_decimal(under_am)
            
            # Compute EV% for each method
            ev_add_over = compute_ev_pct(p_add_over, dec_over)
            ev_mult_over = compute_ev_pct(p_mult_over, dec_over)
            ev_pow_over = compute_ev_pct(p_pow_over, dec_over)
            
            ev_add_under = compute_ev_pct(p_add_under, dec_under)
            ev_mult_under = compute_ev_pct(p_mult_under, dec_under)
            ev_pow_under = compute_ev_pct(p_pow_under, dec_under)
            
            # Rollup: best_case = max EV, worst_case = min EV
            ev_methods_over = {"add": ev_add_over, "mult": ev_mult_over, "pow": ev_pow_over}
            ev_methods_under = {"add": ev_add_under, "mult": ev_mult_under, "pow": ev_pow_under}
            
            best_over = max(ev_methods_over.values())
            worst_over = min(ev_methods_over.values())
            best_method_over = max(ev_methods_over, key=ev_methods_over.get)
            
            best_under = max(ev_methods_under.values())
            worst_under = min(ev_methods_under.values())
            best_method_under = max(ev_methods_under, key=ev_methods_under.get)
            
            # Build devig inputs (for auditability)
            devig_inputs = {
                "over_am": over_am,
                "under_am": under_am,
                "q_over": round_float(q_over, 6),
                "q_under": round_float(q_under, 6),
                "S": round_float(S, 6),
                "n": 2
            }
            
            devig_params = {
                "beta": round_float(beta, 4) if beta is not None else None
            }
            
            # Build OVER row
            seid_over = make_seid(SPORT, eid, ent, mkt, ln, "over", book)
            ev_rows.append(EVRow(
                seid=seid_over,
                sport=SPORT,
                eid=eid,
                ent=ent,
                mkt=mkt,
                line=round_float(ln, 1),
                side="over",
                book=book,
                odds={
                    "am": over_am,
                    "dec": round_float(dec_over, 5),
                    "ts": ts
                },
                links={
                    "desktop": book_data["over_desktop"],
                    "mobile": book_data["over_mobile"]
                },
                devig={
                    "inputs": devig_inputs,
                    "params": devig_params,
                    "p_fair": {
                        "add": round_float(p_add_over, 6),
                        "mult": round_float(p_mult_over, 6),
                        "pow": round_float(p_pow_over, 6)
                    }
                },
                ev={
                    "add": round_float(ev_add_over, 4),
                    "mult": round_float(ev_mult_over, 4),
                    "pow": round_float(ev_pow_over, 4)
                },
                rollup={
                    "best_case": round_float(best_over, 4),
                    "worst_case": round_float(worst_over, 4),
                    "best_method": best_method_over
                },
                meta={
                    "scope": scope,
                    "last_computed": int(time.time() * 1000)
                }
            ))
            
            # Build UNDER row
            seid_under = make_seid(SPORT, eid, ent, mkt, ln, "under", book)
            ev_rows.append(EVRow(
                seid=seid_under,
                sport=SPORT,
                eid=eid,
                ent=ent,
                mkt=mkt,
                line=round_float(ln, 1),
                side="under",
                book=book,
                odds={
                    "am": under_am,
                    "dec": round_float(dec_under, 5),
                    "ts": ts
                },
                links={
                    "desktop": book_data["under_desktop"],
                    "mobile": book_data["under_mobile"]
                },
                devig={
                    "inputs": devig_inputs,
                    "params": devig_params,
                    "p_fair": {
                        "add": round_float(p_add_under, 6),
                        "mult": round_float(p_mult_under, 6),
                        "pow": round_float(p_pow_under, 6)
                    }
                },
                ev={
                    "add": round_float(ev_add_under, 4),
                    "mult": round_float(ev_mult_under, 4),
                    "pow": round_float(ev_pow_under, 4)
                },
                rollup={
                    "best_case": round_float(best_under, 4),
                    "worst_case": round_float(worst_under, 4),
                    "best_method": best_method_under
                },
                meta={
                    "scope": scope,
                    "last_computed": int(time.time() * 1000)
                }
            ))
    
    return ev_rows

# ============================================================================
# Stream Processing
# ============================================================================

def process_props_sids(redis_client: redis.Redis, sids: List[str], is_delete: bool = False) -> Tuple[Set[str], Set[str], Set[str]]:
    """
    Process a batch of props SIDs (add/upd or del).
    Returns (add_seids, upd_seids, del_seids).
    """
    if is_delete:
        # For deletions, we need to map SID -> SEIDs
        # Simple approach: query all EV rows and filter by SID prefix
        # More efficient: maintain a reverse index (future optimization)
        # For now, we'll just delete based on SEID pattern matching
        # This is a simplification; in production you'd want a reverse index
        logger.info(f"Processing {len(sids)} deleted SIDs (SEID cleanup not fully implemented)")
        return set(), set(), set()
    
    # Fetch props rows
    try:
        rows_json = redis_client.hmget(PROPS_ROWS_PRIM, sids)
    except Exception as e:
        logger.error(f"Failed to fetch props rows: {e}")
        return set(), set(), set()
    
    all_ev_rows = []
    for i, row_json in enumerate(rows_json):
        if not row_json:
            continue
        
        try:
            row = json.loads(row_json)
        except Exception as e:
            logger.warning(f"Failed to parse props row {sids[i]}: {e}")
            continue
        
        ev_rows = compute_ev_for_props_row(row)
        all_ev_rows.extend(ev_rows)
    
    # Write EV rows
    return write_ev_rows(redis_client, all_ev_rows)

def process_alternate_sids(redis_client: redis.Redis, sids: List[str]) -> Tuple[Set[str], Set[str], Set[str]]:
    """
    Process a batch of SIDs from the alternate stream.
    Fetches alternate lines and computes EV per line value.
    Returns (add_seids, upd_seids, del_seids).
    """
    if not sids:
        return set(), set(), set()
    
    all_ev_rows: List[EVRow] = []
    processed_count = 0
    
    # Batch fetch alternate lines
    pipe = redis_client.pipeline(transaction=False)
    for sid in sids:
        pipe.get(f"{PROPS_ROWS_ALT_PREFIX}{sid}")
    
    try:
        alt_results = pipe.execute()
    except Exception as e:
        logger.error(f"Failed to batch fetch alternate lines: {e}")
        return set(), set(), set()
    
    # Process each alternate family
    for i, alt_json in enumerate(alt_results):
        if not alt_json:
            logger.debug(f"No alternate lines found for SID {sids[i]}")
            continue
        
        try:
            family = json.loads(alt_json)
        except Exception as e:
            logger.warning(f"Failed to parse alternate lines for SID {sids[i]}: {e}")
            continue
        
        try:
            ev_rows = compute_ev_from_alternate_lines(family)
            all_ev_rows.extend(ev_rows)
            processed_count += 1
        except Exception as e:
            logger.error(f"Failed to compute EV for SID {sids[i]}: {e}", exc_info=True)
            continue
    
    try:
        logger.info(f"Computed {len(all_ev_rows)} EV rows from {processed_count}/{len(sids)} alternate SIDs")
    except Exception:
        # ultra-safe: never let logging kill the worker
        pass
    
    # Write EV rows
    try:
        return write_ev_rows(redis_client, all_ev_rows)
    except Exception as e:
        logger.error(f"Failed in write_ev_rows: {e}", exc_info=True)
        return set(), set(), set()

def bootstrap_existing_props(redis_client: redis.Redis):
    """Bootstrap EV computation from existing alternate lines."""
    logger.info(f"Starting bootstrap from {PROPS_SEEN}...")
    
    try:
        seen_sids = list(redis_client.smembers(PROPS_SEEN) or [])
    except Exception as e:
        logger.error(f"Failed to read props:seen: {e}")
        return
    
    # Already decoded strings with decode_responses=True
    seen_sids = [str(s) for s in seen_sids]
    total = len(seen_sids)
    logger.info(f"Found {total} existing props SIDs to process")
    
    # Process in chunks
    for i in range(0, total, BOOTSTRAP_CHUNK_SIZE):
        chunk = seen_sids[i:i + BOOTSTRAP_CHUNK_SIZE]
        logger.info(f"Bootstrap progress: {i}/{total}")
        
        add_seids, upd_seids, del_seids = process_alternate_sids(redis_client, chunk)
        
        # Publish after each chunk (optional, can batch)
        if add_seids or upd_seids:
            publish_ev_deltas(redis_client, add_seids, upd_seids, del_seids)
        
        time.sleep(0.1)  # Small delay to avoid overwhelming Redis
    
    logger.info(f"Bootstrap complete: processed {total} SIDs")

def process_stream_entry(redis_client: redis.Redis, entry: Tuple[str, Dict]):
    """Process a single stream entry from props:ncaaf:x (legacy)."""
    entry_id, fields = entry
    
    # Fields are already decoded strings (decode_responses=True)
    fields_decoded = fields if isinstance(fields, dict) else {}
    
    sport = fields_decoded.get("sport")
    ts = fields_decoded.get("ts")
    v = fields_decoded.get("v")
    payload_str = fields_decoded.get("payload")
    
    if not payload_str:
        logger.warning(f"Entry {entry_id} missing payload")
        return
    
    try:
        payload = json.loads(payload_str)
    except Exception as e:
        logger.error(f"Failed to parse payload for entry {entry_id}: {e}")
        return
    
    add_sids = payload.get("add", [])
    upd_sids = payload.get("upd", [])
    del_sids = payload.get("del", [])
    
    # Process adds/updates
    if add_sids or upd_sids:
        all_sids = add_sids + upd_sids
        add_seids, upd_seids, _ = process_props_sids(redis_client, all_sids, is_delete=False)
        publish_ev_deltas(redis_client, add_seids, upd_seids, set())
    
    # Process deletes (simplified for now)
    if del_sids:
        # TODO: Implement proper SEID cleanup based on deleted SIDs
        logger.debug(f"Skipping delete cleanup for {len(del_sids)} SIDs")

def process_alt_stream_entry(redis_client: redis.Redis, entry: Tuple[str, Dict]):
    """Process a single entry from props:ncaaf:alt:x (alternate lines stream)."""
    entry_id, fields = entry
    
    # Fields are already decoded strings (decode_responses=True)
    fields_decoded = fields if isinstance(fields, dict) else {}
    
    sid = fields_decoded.get("sid")
    ts = fields_decoded.get("ts")
    scope = fields_decoded.get("scope", "pregame")
    
    if not sid:
        logger.warning(f"Entry {entry_id} missing SID")
        return
    
    # Process this single SID
    add_seids, upd_seids, _ = process_alternate_sids(redis_client, [sid])
    
    # Publish deltas
    if add_seids or upd_seids:
        publish_ev_deltas(redis_client, add_seids, upd_seids, set())

def run_stream_consumer(redis_client: redis.Redis):
    """Main stream consumer loop - consumes from alternate lines stream."""
    logger.info(f"Starting alternate stream consumer: group={ALT_CONSUMER_GROUP} worker={WORKER_ID}")
    
    # Create consumer group for alternate stream (idempotent)
    try:
        redis_client.xgroup_create(PROPS_ALT_STREAM, ALT_CONSUMER_GROUP, id="$", mkstream=True)
        logger.info(f"Created consumer group: {ALT_CONSUMER_GROUP}")
    except redis.exceptions.ResponseError as e:
        if "BUSYGROUP" in str(e):
            logger.info(f"Consumer group {CONSUMER_GROUP} already exists")
        else:
            logger.error(f"Failed to create consumer group: {e}")
            raise
    
    # Bootstrap existing data (process all existing alternate lines)
    bootstrap_existing_props(redis_client)
    
    # Main read loop
    logger.info("Entering main alternate stream read loop...")
    while True:
        try:
            # Read from alternate stream
            entries = redis_client.xreadgroup(
                groupname=ALT_CONSUMER_GROUP,
                consumername=WORKER_ID,
                streams={PROPS_ALT_STREAM: ">"},
                count=STREAM_READ_COUNT,
                block=STREAM_BLOCK_MS
            )
            
            if not entries:
                continue
            
            # Batch process entries
            batch_sids = []
            entry_ids = []
            
            for stream_name, stream_entries in entries:
                for entry in stream_entries:
                    entry_id = entry[0]
                    fields = entry[1] if len(entry) > 1 else {}
                    
                    sid = fields.get("sid")
                    if sid:
                        batch_sids.append(sid)
                        entry_ids.append(entry_id)
            
            # Process batch
            if batch_sids:
                try:
                    add_seids, upd_seids, _ = process_alternate_sids(redis_client, batch_sids)
                    
                    # Publish deltas
                    if add_seids or upd_seids:
                        publish_ev_deltas(redis_client, add_seids, upd_seids, set())
                    
                    # Ack all successfully processed entries
                    for entry_id in entry_ids:
                        redis_client.xack(PROPS_ALT_STREAM, ALT_CONSUMER_GROUP, entry_id)
                    
                except Exception as e:
                    logger.error(f"Failed to process batch of {len(batch_sids)} SIDs: {e}", exc_info=True)
                    # Don't ack; will be retried
        
        except KeyboardInterrupt:
            logger.info("Received interrupt, shutting down...")
            break
        except Exception as e:
            logger.error(f"Stream read error: {e}", exc_info=True)
            time.sleep(1)

# ============================================================================
# Main
# ============================================================================

def main():
    """Main entry point."""
    logger.info(f"NCAAF EV Worker starting (worker_id={WORKER_ID})")
    
    # Connect to Redis (Upstash)
    try:
        redis_client = get_redis_client()
        redis_client.ping()
        logger.info(f"Connected to Redis (Upstash)")
    except Exception as e:
        logger.error(f"Failed to connect to Redis: {e}")
        sys.exit(1)
    
    # Run consumer
    try:
        run_stream_consumer(redis_client)
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        sys.exit(1)
    finally:
        redis_client.close()
        logger.info("Worker stopped")

if __name__ == "__main__":
    main()

