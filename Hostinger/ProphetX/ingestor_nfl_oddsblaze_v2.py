from __future__ import annotations

import os
import time
import json
import argparse
import hashlib
import re
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Tuple, Optional, Set
from dataclasses import dataclass
from collections import defaultdict

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from loguru import logger
from dotenv import load_dotenv
import redis

from common.base_ingestor import BaseIngestor, now_iso
from ev_calculator import compute_ev_for_line

# --------------- Config ---------------
logger.add("/opt/oddsmash/logs/nfl_oddsblaze.log", rotation="10 MB", retention="14 days")
load_dotenv("/opt/oddsmash/.env", override=False)

SPORT_CODE = "nfl"
VENDOR_SPORT_KEY = "nfl"

# OddsBlaze API Configuration
ODDSBLAZE_API_BASE = os.getenv("ODDSBLAZE_API_BASE", "https://odds.oddsblaze.com")
ODDSBLAZE_API_KEY = os.environ["ODDSBLAZE_API_KEY"]
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "15"))

# Team abbreviation normalization (vendor quirks)
TEAM_ABBR_FIX = {
    "LA": "LAR",   # Los Angeles Rams (use football convention)
    "LAC": "LAC",  # ensure Chargers stay LAC if vendor ever uses LA
    "LAR": "LAR",
    "WAS": "WSH",  # Washington rebrand
    "WSH": "WSH",
}

TEAM_NAME_FIX = {
    "Los Angeles Rams": "LAR",
    "Los Angeles Chargers": "LAC",
    "Washington Commanders": "WSH",
}

def normalize_team_abbr(abbr: str, name: str | None = None) -> str:
    if not abbr:
        abbr = ""
    a = abbr.upper()
    if a in TEAM_ABBR_FIX:
        return TEAM_ABBR_FIX[a]
    if name:
        fixed = TEAM_NAME_FIX.get(name)
        if fixed:
            return fixed
    return a

# Sportsbooks to fetch (OddsBlaze format)
SPORTSBOOKS = [
    "draftkings", "fanduel", "betmgm", "caesars", "betrivers", "bally-bet", "espn", "hard-rock", "fanatics", "circa", "betparx", "bwin", "sports-interaction", "thescore", "fliff", "bodog", "bovada", "betonline", "pinnacle", "prophetx",
]

# Market classification and normalization
GAME_MARKETS = {
    "Moneyline", "Point Spread", "Total Points", "Total", "Team Total Points",
    "Home Team Total Points", "Away Team Total Points",
    "1st Half Moneyline", "1st Half Point Spread", "1st Half Total Points",
    "1st Quarter Total Points", "2nd Quarter Total Points", "2nd Half Total Points",
    "Total Touchdowns", "1st Half Total Touchdowns", "2nd Half Total Touchdowns", 
    "Total Field Goals Made", "1st Half Total Field Goals Made", "2nd Half Total Field Goals Made",
    "1st Quarter Total Field Goals Made", "Total Field Goal Yards", "Total Punts",
    "Largest Lead", "Overtime?", "Safety?", "Home Team Safety?", "Away Team Safety?",
    "2 Point Conversion Made?", "2 Point Conversion Attempt?", "Total Points Odd/Even"
}

PLAYER_MARKET_KEYWORDS = {
    "player", "passing", "rushing", "receiving", "receptions", 
    "yards", "touchdowns", "anytime", "first", "last", "sacks",
    "tackles", "interceptions", "field goals", "extra points"
}

# Market name normalization (OddsBlaze -> internal)
MARKET_NAME_MAP = {
    # Core passing markets
    "Player Passing Yards": "passing_yards",
    "1st Quarter Player Passing Yards": "1q_passing_yards",
    "1st Half Player Passing Yards": "1h_passing_yards", 
    "Player Passing Touchdowns": "passing_tds",
    "Player Pass Attempts": "pass_attempts",
    "Player Passing Attempts": "pass_attempts",
    "1st Quarter Player Passing Attempts": "1q_pass_attempts",
    "Player Pass Completions": "pass_completions",
    "Player Passing Completions": "pass_completions",
    "Player Pass Interceptions": "pass_interceptions",
    "Player Interceptions": "pass_interceptions",
    "Player Interceptions Thrown": "pass_interceptions",
    "1st Quarter Player Interceptions": "1q_pass_interceptions",
    "Player Longest Passing Completion": "longest_pass",
    "Player Passing + Rushing Yards": "pass_rush_yards",
    
    # Core rushing markets
    "Player Rushing Yards": "rushing_yards",
    "1st Quarter Player Rushing Yards": "1q_rushing_yards",
    "1st Half Player Rushing Yards": "1h_rushing_yards",
    "Player Rushing Touchdowns": "rushing_tds", 
    "Player Rush Attempts": "rush_attempts",
    "Player Rushing Attempts": "rush_attempts",
    "1st Quarter Player Rushing Attempts": "1q_rush_attempts",
    "Player Longest Rush": "longest_rush",
    "Player Rushing + Receiving Yards": "rush_rec_yards",
    
    # Core receiving markets  
    "Player Receiving Yards": "receiving_yards",
    "1st Quarter Player Receiving Yards": "1q_receiving_yards",
    "Player Receiving Touchdowns": "receiving_tds",
    "Player Receptions": "receptions", 
    "Player Longest Reception": "longest_reception",
    
    # Touchdown scorer markets
    "Player Anytime Touchdown Scorer": "anytime_td",
    "Player First Touchdown Scorer": "first_td", 
    "First Touchdown Scorer": "first_td",
    "Player Last Touchdown Scorer": "last_td",
    "Last Touchdown Scorer": "last_td",
    "Player Touchdowns": "player_touchdowns",
    "Total Touchdowns": "total_touchdowns",
    "1st Quarter Player Touchdowns": "1q_player_touchdowns",
    "1st Half Player Touchdowns": "1h_player_touchdowns",
    "2nd Half Player Touchdowns": "2h_player_touchdowns",
    "3rd Quarter Player Touchdowns": "3q_player_touchdowns",
    
    # Game totals and team props
    "Moneyline": "moneyline",
    "Point Spread": "spread", 
    "Total Points": "total",
    "Total": "total",
    "Home Team Total Points": "home_total",
    "Away Team Total Points": "away_total",
    "1st Half Total Points": "1h_total",
    "1st Quarter Total Points": "1q_total",
    "2nd Half Total Points": "2h_total",
    
    # Special/exotic markets (lower priority)
    "First Touchdown Yards": "first_td_yards",
    "First Score Yards": "first_score_yards", 
    "Longest Touchdown Yards": "longest_td_yards",
    "Shortest Touchdown Yards": "shortest_td_yards",
    "Total Touchdown Yards": "total_td_yards",
    "Total Field Goals Made": "total_fgs",
    "1st Half Total Field Goals Made": "1h_total_fgs",
    "2nd Half Total Field Goals Made": "2h_total_fgs",
    "1st Quarter Total Field Goals Made": "1q_total_fgs",
    "Total Field Goal Yards": "total_fg_yards",
    "Total Punts": "total_punts",
    "Largest Lead": "largest_lead",
    
    # Yes/No props
    "Overtime?": "overtime",
    "2 Point Conversion Made?": "2pt_conversion",
    "2 Point Conversion Attempt?": "2pt_attempt", 
    "Safety?": "safety",
    "Home Team Safety?": "home_safety",
    "Away Team Safety?": "away_safety",
    "Total Points Odd/Even": "total_odd_even"
}

# ---------------- Props storage (Redis) ----------------

# Redis config (Upstash)
UPSTASH_URL = os.environ.get("UPSTASH_REDIS_REST_URL", "")
UPSTASH_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")

def get_redis_client():
    return redis.Redis(
        host=UPSTASH_URL.replace("https://", "").split(":")[0] if UPSTASH_URL else "",
        port=6379,
        password=UPSTASH_TOKEN,
        ssl=True,
        decode_responses=True,
    )

# Key names (sport-scoped)
PFX = f"props:{SPORT_CODE}:"
PROPS_VERSION_KEY = f"{PFX}v"
PROPS_ROWS_PRIM = f"{PFX}rows:prim"                # H[sid] -> primary row json (hash)
PROPS_ROWS_ALT_PREFIX = f"{PFX}rows:alt:"          # String key per sid -> family (alts) json
PROPS_CS_PRIM = f"{PFX}cs:prim"                    # H[sid] -> checksum primary (hash)
PROPS_CS_ALT_PREFIX = f"{PFX}cs:alt:"              # String key per sid -> checksum family
PROPS_Q_PREFIX = f"{PFX}q:"                        # optional: H[book] -> "od|url|ts|p0|p1"
PROPS_BY_EVENT_PREFIX = f"{PFX}by_event:"
PROPS_BY_ENTITY_PREFIX = f"{PFX}by_entity:"
PROPS_BY_EVENT_MKT_PREFIX = f"{PFX}by_event_mkt:"
PROPS_ALT_IDX_PREFIX = f"{PFX}alt_idx:"
PROPS_IS_LIVE = f"{PFX}is_live"
PROPS_BY_EVENT_MKT_PREGAME_PREFIX = f"{PFX}by_event_mkt:pregame:"
PROPS_BY_EVENT_MKT_LIVE_PREFIX = f"{PFX}by_event_mkt:live:"
PROPS_PRIMARY_PREGAME_PREFIX = f"{PFX}primary_idx:pregame:"
PROPS_PRIMARY_LIVE_PREFIX = f"{PFX}primary_idx:live:"
PROPS_PUB = f"pub:props:{SPORT_CODE}"
PROPS_SORT_PRE_FMT = f"{PFX}sort:roi:pregame" + ":{mkt}"
PROPS_SORT_LIVE_FMT = f"{PFX}sort:roi:live" + ":{mkt}"

PROPS_IDX_EID = f"{PFX}idx:eid"                     # H[sid] -> eid
PROPS_IDX_ENT = f"{PFX}idx:ent"                     # H[sid] -> ent
PROPS_IDX_MKT = f"{PFX}idx:mkt"                     # H[sid] -> mkt
PROPS_SEEN = f"{PFX}seen"                           # SET of all current sids

# New keys for frontend ladders tool
PROPS_PLAYERS_MKT_FMT = f"{PFX}players:mkt" + ":{mkt}"  # SET of player entities per market
PROPS_SIDS_ENT_MKT_FMT = f"{PFX}sids:ent" + ":{ent}:mkt:{mkt}"  # SET of SIDs for each (entity, market) pair
PROPS_PLAYER_INFO_FMT = f"{PFX}player" + ":{ent}"  # HASH with player card info (name, team, position)
PROPS_PRIMARY_CURRENT = f"{PFX}primary_current"    # HASH mapping {eid}|{ent}|{mkt} to current primary SID
PROPS_SID2PRIMARY = f"{PFX}sid2primary"             # HASH mapping any SID to its primary SID
PROPS_MKTS = f"{PFX}mkts"                           # SET of all active markets

# EV storage (sport-scoped)
EV_PFX = f"ev:{SPORT_CODE}:"
EV_VERSION_KEY = f"{EV_PFX}v"
EV_ROWS = f"{EV_PFX}rows"                     # H[seid] -> EV row json
EV_CS = f"{EV_PFX}cs"                         # H[seid] -> checksum
EV_SORT_PRE_FMT = f"{EV_PFX}sort:pregame" + ":{mkt}"
EV_SORT_LIVE_FMT = f"{EV_PFX}sort:live" + ":{mkt}"
EV_SORT_PRE_METHOD_FMT = f"{EV_PFX}sort:pregame" + ":{mkt}:{method}"
EV_SORT_LIVE_METHOD_FMT = f"{EV_PFX}sort:live" + ":{mkt}:{method}"
EV_BY_EVENT_PREFIX = f"{EV_PFX}by_event:"
EV_BY_ENTITY_PREFIX = f"{EV_PFX}by_entity:"
EV_BY_EVENT_MKT_PREFIX = f"{EV_PFX}by_event_mkt:"
EV_IS_LIVE = f"{EV_PFX}is_live"
EV_SEEN = f"{EV_PFX}seen"
EV_IDX_EID = f"{EV_PFX}idx:eid"               # H[seid] -> eid
EV_IDX_ENT = f"{EV_PFX}idx:ent"               # H[seid] -> ent
EV_IDX_MKT = f"{EV_PFX}idx:mkt"               # H[seid] -> mkt
EV_PUB = f"pub:ev:{SPORT_CODE}"

# EV market indexes and counts (sport-scoped)
EV_MKT_IDX_ALL = f"{EV_PFX}idx:mkt:set"            # SET of markets (any scope)
EV_MKT_IDX_PRE = f"{EV_PFX}idx:mkt:pregame"        # SET of markets (pregame)
EV_MKT_IDX_LIVE = f"{EV_PFX}idx:mkt:live"          # SET of markets (live)
EV_MKT_COUNT_PRE = f"{EV_PFX}mkt_count:pregame"    # H[mkt] -> int
EV_MKT_COUNT_LIVE = f"{EV_PFX}mkt_count:live"      # H[mkt] -> int
EV_MKT_LABELS = f"{EV_PFX}mkt_labels"              # optional labels
EV_IDX_SCOPE = f"{EV_PFX}idx:scope"                # H[seid] -> "pregame"|"live"

def _norm_book_id(book: str) -> str:
    """Normalize book ID while preserving consistent display names."""
    raw = (book or "").strip().lower()
    
    # Direct aliases for known variants (check before stripping hyphens)
    aliases = {
        "williamhillus": "caesars",
        "william-hill": "caesars",
        "espnbet": "espn",
        "hardrockbet": "hardrock",
        "hard-rock": "hardrock",
        "bally-bet": "ballybet",
        "sports-interaction": "sportsinteraction",
    }
    
    if raw in aliases:
        return aliases[raw]
    
    # Remove spaces, hyphens, underscores for everything else
    return re.sub(r"[\s\-_]+", "", raw)

def _side_to_ou(side: str) -> Optional[str]:
    s = (side or "").lower()
    if s in ("over", "yes"):
        return "o"
    if s in ("under", "no"):
        return "u"
    # Map home/away for game markets to o/u to fit schema
    if s == "home":
        return "o"
    if s == "away":
        return "u"
    return None

def _parse_live_flag(ev: Dict[str, Any]) -> bool:
    raw = ev.get("live")
    if isinstance(raw, bool):
        return raw
    if raw is None:
        return False
    s = str(raw).strip().lower()
    if s in ("1", "true", "yes", "live", "inplay", "in-play"):
        return True
    if s in ("0", "false", "no", "pregame", "pre-game", "pre"):
        return False
    try:
        return bool(int(s))
    except Exception:
        return False

def _to_ms(ts_iso: str | None) -> int:
    try:
        if not ts_iso:
            return int(time.time() * 1000)
        return int(datetime.fromisoformat(ts_iso.replace('Z','+00:00')).timestamp() * 1000)
    except Exception:
        return int(time.time() * 1000)

def coerce_live(vendor_live: bool, start_iso: str) -> bool:
    """Trust vendor 'live' only within a sane window around start time."""
    try:
        dt = datetime.fromisoformat((start_iso or "").replace("Z", "+00:00")).astimezone(timezone.utc)
    except Exception:
        return False
    now = datetime.now(timezone.utc)
    if now < dt - timedelta(minutes=30):
        return False
    if now > dt + timedelta(hours=6):
        return False
    return bool(vendor_live)

def build_sid(eid: str, ent: str, mkt: str, ln_norm: float) -> str:
    raw = f"{eid}|{ent}|{mkt}|{ln_norm}"
    return hashlib.sha1(raw.encode()).hexdigest()

def _entity_for_odds(odds: 'NormalizedOdds', events_info: Dict[str, Dict]) -> str:
    if odds.player_id:
        return f"pid:{odds.player_id}"
    # Team totals map to team:home/away, others default to game entity
    if odds.market_code in ("home_total", "away_total"):
        return "team:home" if odds.market_code == "home_total" else "team:away"
    return "game"

def _ln_norm(line: Any) -> float:
    try:
        if line is None:
            return 0.0
        return float(line)
    except Exception:
        return 0.0

def sweep_live_set(r, max_age_hours: int = 6):
    """Remove SIDs from props:is_live if their row is missing or too old by ev.dt."""
    now = datetime.now(timezone.utc)
    try:
        sids = list(r.smembers(PROPS_IS_LIVE) or [])
    except Exception:
        return
    if not sids:
        return
    B = 500
    pipe = r.pipeline(transaction=False)
    to_remove = []
    for i in range(0, len(sids), B):
        chunk = sids[i:i+B]
        rows = r.hmget(PROPS_ROWS_PRIM, chunk)
        for sid, row in zip(chunk, rows):
            remove = False
            if not row:
                remove = True
            else:
                try:
                    ev = json.loads(row).get("ev") or {}
                    dt_iso = (ev.get("dt") or "").replace("Z", "+00:00")
                    dt = datetime.fromisoformat(dt_iso).astimezone(timezone.utc)
                    if now > dt + timedelta(hours=max_age_hours):
                        remove = True
                except Exception:
                    remove = True
            if remove:
                to_remove.append(sid)
    if to_remove:
        for sid in to_remove:
            pipe.srem(PROPS_IS_LIVE, sid)
            try:
                mkt = r.hget(PROPS_IDX_MKT, sid)
                if mkt:
                    pipe.zrem(PROPS_SORT_LIVE_FMT.format(mkt=mkt), sid)
            except Exception:
                pass
        pipe.execute()

def upsert_props(redis_client, normalized: List['NormalizedOdds'], events_info: Dict[str, Dict]) -> None:
    # Build per-entity groupings: (eid, ent, mkt) -> lines -> books
    start_time = time.time()
    now_ms = int(time.time() * 1000)
    entity_map: Dict[tuple, Dict[str, Any]] = {}
    # Track global seen for full diff cleanup (only primary SIDs)
    new_seen: set = set()
    # Track active markets in this run
    new_mkts: set = set()

    # Write event info to dedicated keys for efficient frontend enrichment
    if events_info:
        event_pipe = redis_client.pipeline(transaction=False)
        for eid, event_data in events_info.items():
            if not event_data:
                continue
            event_key = f"{PFX}events:{eid}"
            event_json = json.dumps({
                "eid": eid,
                "home": event_data.get("home", {}),
                "away": event_data.get("away", {}),
                "start": event_data.get("start"),
                "live": event_data.get("live", False),
                "sport": SPORT_CODE
            }, separators=(",", ":"))
            # Set with TTL (30 min for pregame, 90 sec for live)
            ttl = 90 if event_data.get("live") else 1800
            event_pipe.setex(event_key, ttl, event_json)
        try:
            event_pipe.execute()
        except Exception as e:
            logger.warning(f"Failed to write event keys: {e}")

    for o in normalized:
        side_ou = _side_to_ou(o.side)
        if side_ou is None:
            continue
        eid = o.event_id
        ent = _entity_for_odds(o, events_info)
        mkt = o.market_code
        ln = _ln_norm(o.line)
        if ln is None:
            continue
        key = (eid, ent, mkt)
        bucket = entity_map.setdefault(key, {
            "eid": eid,
            "ent": ent,
            "mkt": mkt,
            "ev": {
                "dt": (events_info.get(eid, {}) or {}).get("start"),
                "live": bool((events_info.get(eid, {}) or {}).get("live")),
                "home": (events_info.get(eid, {}) or {}).get("home"),
                "away": (events_info.get(eid, {}) or {}).get("away"),
            },
            "lines": {},  # ln -> { books: {bk: {over:{price,u}, under:{price,u}} } }
            "players": {},
        })
        # Capture player/team name for row convenience
        if o.player_name:
            bucket["players"]["name"] = o.player_name
        if o.team_abbr:
            bucket["players"]["team"] = o.team_abbr
        if o.position:
            bucket["players"]["position"] = o.position

        books_by_ln = bucket["lines"].setdefault(ln, {"books": {}})["books"]
        bk = _norm_book_id(o.book)
        book_entry = books_by_ln.setdefault(bk, {})
        # Only keep primary per book at this ln per side if vendor flags main; prefer main true
        side_key = "over" if side_ou == "o" else "under"
        incoming = {
            "price": int(o.price),
            "u": o.desktop_link or "",
            "m": o.mobile_link or "",
            "limit_max": o.limit_max,
            "sgp": o.sgp_id
        }
        if side_key not in book_entry:
            book_entry[side_key] = incoming
            book_entry[f"_{side_key}_is_main"] = bool(o.is_main)
        else:
            if bool(o.is_main) and not book_entry.get(f"_{side_key}_is_main"):
                book_entry[side_key] = incoming
                book_entry[f"_{side_key}_is_main"] = True
        # Note: new_sids tracking moved to after primary line determination

    # Helper: compute best/avg for a books dict at a ln
    def compute_best_avg(books: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        best: Dict[str, Any] = {}
        avg: Dict[str, int] = {}
        # over
        over_prices = [(bk, b["over"]["price"]) for bk, b in books.items() if "over" in b]
        under_prices = [(bk, b["under"]["price"]) for bk, b in books.items() if "under" in b]
        if over_prices:
            bk_best, price_best = max(over_prices, key=lambda t: t[1])
            best["over"] = {"bk": bk_best, "price": price_best}
            avg_dec = sum(am_to_dec(p) for _, p in over_prices) / len(over_prices)
            avg["over"] = int(dec_to_am(avg_dec))
        if under_prices:
            bk_best, price_best = max(under_prices, key=lambda t: t[1])
            best["under"] = {"bk": bk_best, "price": price_best}
            avg_dec = sum(am_to_dec(p) for _, p in under_prices) / len(under_prices)
            avg["under"] = int(dec_to_am(avg_dec))
        return {"best": best, "avg": avg}

    def display_score_from_best(best: Dict[str, Any]) -> float:
        over_d = am_to_dec(best.get("over", {}).get("price", -1000000)) if "over" in best else 0.0
        under_d = am_to_dec(best.get("under", {}).get("price", -1000000)) if "under" in best else 0.0
        return max(over_d, under_d)

    def checksum_primary(row: Dict[str, Any]) -> str:
        live_bit = 1 if ((row.get("ev") or {}).get("live")) else 0
        parts = []
        for bk in sorted((row.get("books") or {}).keys()):
            over_p = ((row["books"][bk].get("over") or {}).get("price")) if ("over" in row["books"][bk]) else None
            under_p = ((row["books"][bk].get("under") or {}).get("price")) if ("under" in row["books"][bk]) else None
            parts.append((bk, over_p, under_p))
        key = f"{row.get('ln')}|{live_bit}|{tuple(parts)}"
        return hashlib.sha1(key.encode()).hexdigest()

    def checksum_family(family: Dict[str, Any]) -> str:
        live_bit = 1 if ((family.get("ev") or {}).get("live")) else 0
        lns = []
        for entry in sorted(family.get("lines", []), key=lambda e: e.get("ln")):
            ln = entry.get("ln")
            b_over = ((entry.get("best", {}) or {}).get("over", {}) or {}).get("price")
            b_under = ((entry.get("best", {}) or {}).get("under", {}) or {}).get("price")
            lns.append((ln, b_over, b_under))
        key = f"{family.get('primary_ln')}|{live_bit}|{tuple(lns)}"
        return hashlib.sha1(key.encode()).hexdigest()

    # First pass: determine primary lines for each bucket to know which SIDs to fetch
    primary_sids_to_fetch: List[str] = []
    primary_lines_map: Dict[tuple, float] = {}  # (eid, ent, mkt) -> primary_ln
    
    # Books that don't mark main=true reliably
    NO_MAIN_BOOKS = {"betmgm", "espn", "caesars"}
    
    for (eid, ent, mkt), bucket in entity_map.items():
        # Special handling for spread markets: need to consider paired lines
        is_spread = (mkt == "spread")
        
        # Detect primary line using vendor main flags
        main_line_candidates: Set[float] = set()
        coverage_counts: List[tuple] = []
        # For books without main flags, track lines closest to -110 (even money)
        closest_to_even_by_line: Dict[float, float] = {}  # ln -> min distance to -110
        
        for ln, ln_data in bucket["lines"].items():
            books = ln_data.get("books", {})
            coverage_counts.append((ln, len(books)))
            min_dist = float('inf')
            
            # Track which lines have main=true from any book
            for bk, bk_data in books.items():
                if bk_data.get("_over_is_main") or bk_data.get("_under_is_main"):
                    main_line_candidates.add(ln)
                    # For spreads, also add the opposite-signed line as a candidate
                    if is_spread:
                        main_line_candidates.add(-ln)
                
                # For books without main flags, find line closest to -110
                if bk in NO_MAIN_BOOKS:
                    over_data = bk_data.get("over", {})
                    under_data = bk_data.get("under", {})
                    for side_data in [over_data, under_data]:
                        if side_data and "price" in side_data:
                            price = side_data["price"]
                            dist = abs(price - (-110))
                            min_dist = min(min_dist, dist)
            
            if min_dist != float('inf'):
                closest_to_even_by_line[ln] = min_dist
                # For spreads, also track the paired line
                if is_spread and -ln in bucket["lines"]:
                    closest_to_even_by_line[-ln] = min_dist
        
        # Choose primary line with priority:
        # 1) Lines with main=true from books that support it
        # 2) Lines closest to -110 from books that don't support main (betmgm, espn, caesars)
        # 3) Fallback to highest coverage
        if main_line_candidates:
            # Prefer vendor main, pick the one with most coverage
            main_with_cov = [(ln, c) for ln, c in coverage_counts if ln in main_line_candidates]
            primary_ln = max(main_with_cov, key=lambda t: t[1])[0] if main_with_cov else max(coverage_counts, key=lambda t: t[1])[0]
        elif closest_to_even_by_line:
            # Use line closest to -110 from no-main books
            primary_ln = min(closest_to_even_by_line.items(), key=lambda kv: kv[1])[0]
        else:
            # Fallback to coverage count
            primary_ln = max(coverage_counts, key=lambda t: t[1])[0] if coverage_counts else 0.0
        
        # For spreads, normalize to positive value to represent the spread magnitude
        # We'll handle both sides in the primary row construction
        if is_spread:
            primary_ln = abs(primary_ln)
        
        primary_lines_map[(eid, ent, mkt)] = primary_ln
        primary_sids_to_fetch.append(build_sid(eid, ent, mkt, primary_ln))

    # Batch checksum reads for only primary sids (both prim and alt)
    prev_cs_prim_map: Dict[str, Any] = {}
    prev_cs_alt_map: Dict[str, Any] = {}
    if primary_sids_to_fetch:
        try:
            # Batch fetch primary checksums from hash
            prim_vals = redis_client.hmget(PROPS_CS_PRIM, primary_sids_to_fetch)
            prev_cs_prim_map = {sid: val for sid, val in zip(primary_sids_to_fetch, prim_vals)}
            # Batch fetch alt checksums from individual string keys using pipeline
            alt_pipe = redis_client.pipeline(transaction=False)
            for sid in primary_sids_to_fetch:
                alt_pipe.get(f"{PROPS_CS_ALT_PREFIX}{sid}")
            alt_results = alt_pipe.execute()
            prev_cs_alt_map = {sid: val for sid, val in zip(primary_sids_to_fetch, alt_results)}
        except Exception:
            prev_cs_prim_map = {}
            prev_cs_alt_map = {}

    # Prepare pipeline and delta tracking
    pipe = redis_client.pipeline(transaction=False)
    add_sids: set = set()
    upd_sids: set = set()

    # Build rows and families
    # Collect EV candidates across all buckets for batched diff/writes
    ev_candidates: List[Dict[str, Any]] = []
    new_ev_seen: Set[str] = set()
    for (eid, ent, mkt), bucket in entity_map.items():
        ev_meta = bucket["ev"]
        is_live = bool(ev_meta.get("live"))
        # Fetch pre-computed primary line
        primary_ln = primary_lines_map.get((eid, ent, mkt), 0.0)
        
        # Build per-line enriched entries AND primary row data in one pass
        lines_out: List[Dict[str, Any]] = []
        primary_books = None
        primary_stats = None
        
        for ln, ln_data in bucket["lines"].items():
            books = {bk: {k: v for k, v in data.items() if k in ("over", "under")} for bk, data in ln_data["books"].items()}
            stats = compute_best_avg(books)
            entry = {"ln": ln, "books": books, "best": stats["best"], "avg": stats["avg"]}
            lines_out.append(entry)
            # Cache primary line data to avoid recomputation
            if ln == primary_ln:
                primary_books = books
                primary_stats = stats
        
        # Fallback if primary line wasn't found (shouldn't happen)
        if primary_books is None:
            primary_ln_data = bucket["lines"].get(primary_ln, {})
            primary_books = {bk: {k: v for k, v in data.items() if k in ("over", "under")} for bk, data in primary_ln_data.get("books", {}).items()}
            primary_stats = compute_best_avg(primary_books)

        family = {
            "eid": eid,
            "ent": ent,
            "mkt": mkt,
            "ev": ev_meta,
            # optional convenience fields for player props
            "player": bucket.get("players", {}).get("name"),
            "team": bucket.get("players", {}).get("team"),
            "position": bucket.get("players", {}).get("position"),
            "primary_ln": primary_ln,
            "lines": sorted(lines_out, key=lambda e: e["ln"]),
            "ts": now_ms,
        }
        fam_json = json.dumps(family, separators=(",", ":"))
        fam_cs = checksum_family(family)

        # Write primary row with ALL books at their primary lines
        # (not just books at the consensus primary line)
        primary_sid = build_sid(eid, ent, mkt, primary_ln)
        
        # Collect books at ALL their primary lines (if main=true anywhere)
        books_with_lines = {}
        is_spread = (mkt == "spread")
        
        for ln, ln_data in bucket["lines"].items():
            for bk, bk_data in ln_data.get("books", {}).items():
                # Include this book if it marks this line as main, OR if it's at the consensus primary
                is_main_here = bk_data.get("_over_is_main") or bk_data.get("_under_is_main")
                
                # For spreads, check if this line matches the primary_ln OR its opposite
                if is_spread:
                    is_consensus_primary = (abs(ln) == primary_ln)
                else:
                    is_consensus_primary = (ln == primary_ln)
                
                if is_main_here or is_consensus_primary:
                    if bk not in books_with_lines:
                        books_with_lines[bk] = {}
                    # Store both sides with the vendor-provided line (do not coerce sign)
                    for side_key in ["over", "under"]:
                        if side_key in bk_data:
                            # Always keep the selection's own line value as provided by the vendor
                            line_out = ln
                            existing = books_with_lines[bk].get(side_key)
                            incoming = {
                                "price": bk_data[side_key]["price"],
                                "u": bk_data[side_key].get("u", ""),
                                "m": bk_data[side_key].get("m", ""),
                                "limit_max": bk_data[side_key].get("limit_max"),
                                "sgp": bk_data[side_key].get("sgp"),
                                "line": line_out
                            }
                            # First-write wins; side entries are per (book, ln) iteration
                            if existing is None:
                                books_with_lines[bk][side_key] = incoming
        
        # Recompute stats with all books included
        primary_stats_multi = compute_best_avg(books_with_lines) if books_with_lines else primary_stats
        
        primary_row = {
            "eid": eid,
            "ent": ent,
            "player": bucket.get("players", {}).get("name"),
            "team": bucket.get("players", {}).get("team"),
            "position": bucket.get("players", {}).get("position"),
            "mkt": mkt,
            "ln": primary_ln,  # Consensus primary line for reference
            "ev": ev_meta,
            "books": books_with_lines,  # All books with their actual primary lines
            "best": primary_stats_multi["best"],
            "avg": primary_stats_multi["avg"],
            "ts": now_ms,
        }
        primary_row_json = json.dumps(primary_row, separators=(",", ":"))
        # Checksum primary row
        prev_cs_prim = prev_cs_prim_map.get(primary_sid)
        cs_prim = checksum_primary(primary_row)
        if prev_cs_prim != cs_prim:
            # Write primary row and cs
            pipe.hset(PROPS_ROWS_PRIM, primary_sid, primary_row_json)
            pipe.hset(PROPS_CS_PRIM, primary_sid, cs_prim)
            # Family row (all lines) under same sid
            # Use pre-fetched alt checksum
            prev_fam_cs = prev_cs_alt_map.get(primary_sid)
            if prev_fam_cs != fam_cs:
                alt_key = f"{PROPS_ROWS_ALT_PREFIX}{primary_sid}"
                cs_alt_key = f"{PROPS_CS_ALT_PREFIX}{primary_sid}"
                ttl_sec = 300 if is_live else 7200
                pipe.setex(alt_key, ttl_sec, fam_json)
                pipe.setex(cs_alt_key, ttl_sec, fam_cs)
                # Publish to alternate stream for EV worker (granular, per-SID)
                pipe.xadd(
                    f"{PFX}alt:x",
                    {
                        "sid": primary_sid,
                        "ts": str(now_ms),
                        "scope": "live" if is_live else "pregame"
                    },
                    maxlen=200000,
                    approximate=True
                )
            # Indexes for primary line (side-agnostic)
            pipe.sadd(f"{PROPS_BY_EVENT_PREFIX}{eid}", primary_sid)
            pipe.sadd(f"{PROPS_BY_ENTITY_PREFIX}{ent}", primary_sid)
            pipe.hset(PROPS_IDX_EID, primary_sid, eid)
            pipe.hset(PROPS_IDX_ENT, primary_sid, ent)
            pipe.hset(PROPS_IDX_MKT, primary_sid, mkt)
            pipe.sadd(f"{PROPS_BY_EVENT_MKT_PREFIX}{eid}|{mkt}", primary_sid)
            # New keys for frontend ladders tool
            # 1. Track primary SID for this (eid, ent, mkt) tuple
            primary_key = f"{eid}|{ent}|{mkt}"
            pipe.hset(PROPS_PRIMARY_CURRENT, primary_key, primary_sid)
            # Alternates index for ALL lines (including primary) + new key updates
            for ln in bucket["lines"].keys():
                sid_for_ln = build_sid(eid, ent, mkt, ln)
                ln_books = bucket["lines"][ln]["books"]
                if any("over" in {k: v for k, v in data.items() if k in ("over", "under")} for data in ln_books.values()):
                    pipe.zadd(f"{PROPS_ALT_IDX_PREFIX}{eid}|{ent}|{mkt}|o", {sid_for_ln: ln})
                if any("under" in {k: v for k, v in data.items() if k in ("over", "under")} for data in ln_books.values()):
                    pipe.zadd(f"{PROPS_ALT_IDX_PREFIX}{eid}|{ent}|{mkt}|u", {sid_for_ln: ln})
                # Map all SIDs (including alternates) to primary SID
                pipe.hset(PROPS_SID2PRIMARY, sid_for_ln, primary_sid)
                # Track all SIDs for this (ent, mkt) pair (including alternates)
                pipe.sadd(PROPS_SIDS_ENT_MKT_FMT.format(ent=ent, mkt=mkt), sid_for_ln)
            # Track delta type
            if prev_cs_prim is None:
                add_sids.add(primary_sid)
            else:
                upd_sids.add(primary_sid)
        
        # Always update player tracking (outside checksum block so it runs every time)
        if ent.startswith("pid:"):
            pipe.sadd(PROPS_PLAYERS_MKT_FMT.format(mkt=mkt), ent)
            # Store player card info
            player_info = {}
            if bucket.get("players", {}).get("name"):
                player_info["name"] = bucket["players"]["name"]
            if bucket.get("players", {}).get("team"):
                player_info["team"] = bucket["players"]["team"]
            if bucket.get("players", {}).get("position"):
                player_info["position"] = bucket["players"]["position"]
            if player_info:
                pipe.hset(PROPS_PLAYER_INFO_FMT.format(ent=ent), mapping=player_info)
        
        # Always assert mode-specific ROI and live membership for primary line
        primary_disp = display_score_from_best(primary_stats["best"]) or 0.0
        if is_live:
            pipe.zadd(PROPS_SORT_LIVE_FMT.format(mkt=mkt), {primary_sid: primary_disp})
            pipe.sadd(PROPS_IS_LIVE, primary_sid)
            pipe.sadd(f"{PROPS_BY_EVENT_MKT_LIVE_PREFIX}{eid}|{mkt}", primary_sid)
            pipe.srem(f"{PROPS_BY_EVENT_MKT_PREGAME_PREFIX}{eid}|{mkt}", primary_sid)
        else:
            pipe.zadd(PROPS_SORT_PRE_FMT.format(mkt=mkt), {primary_sid: primary_disp})
            pipe.srem(PROPS_IS_LIVE, primary_sid)
            pipe.sadd(f"{PROPS_BY_EVENT_MKT_PREGAME_PREFIX}{eid}|{mkt}", primary_sid)
            pipe.srem(f"{PROPS_BY_EVENT_MKT_LIVE_PREFIX}{eid}|{mkt}", primary_sid)
        # Track in new_seen (only primary line)
        new_seen.add(primary_sid)
        # Track active market
        new_mkts.add(mkt)

        # ------- EV candidates for this bucket (per line, per side) -------
        # For each line in this bucket, compute metrics and stage EV rows
        for ln_entry in lines_out:
            ln_val = ln_entry["ln"]
            EV_MIN_BOOKS_PER_SIDE = int(os.environ.get("EV_MIN_BOOKS_PER_SIDE", "2"))
            # Special pairing for spreads: pair by abs(line) across home/away
            if mkt == "spread":
                abs_ln = abs(ln_val)
                # Process each abs line once
                if ln_val < 0:
                    continue
                neg_bucket = bucket["lines"].get(-abs_ln, {}).get("books", {})
                pos_bucket = bucket["lines"].get(abs_ln, {}).get("books", {})
                if not neg_bucket or not pos_bucket:
                    continue
                # Combine into a books dict with over from negative (home) and under from positive (away)
                combined_books: Dict[str, Dict[str, Any]] = {}
                for bk, data in neg_bucket.items():
                    if "over" in data:
                        combined_books.setdefault(bk, {})["over"] = data["over"]
                for bk, data in pos_bucket.items():
                    if "under" in data:
                        combined_books.setdefault(bk, {})["under"] = data["under"]
                over_prices_line = [b.get("over", {}).get("price") for b in combined_books.values() if isinstance(b.get("over", {}).get("price"), int)]
                under_prices_line = [b.get("under", {}).get("price") for b in combined_books.values() if isinstance(b.get("under", {}).get("price"), int)]
                if len(over_prices_line) < EV_MIN_BOOKS_PER_SIDE or len(under_prices_line) < EV_MIN_BOOKS_PER_SIDE:
                    continue
                metrics = compute_side_metrics(combined_books, "over", "under")
                # Build EV rows for both sides at paired lines
                for side_key, out_ln in (("over", -abs_ln), ("under", abs_ln)):
                    side_metrics = metrics.get(side_key, {})
                    ev_pct = side_metrics.get("ev_pct")
                    best_book = side_metrics.get("best_book")
                    best_price = side_metrics.get("best_price")
                    best_u = None
                    if best_book and isinstance(combined_books.get(best_book), dict):
                        try:
                            best_u = ((combined_books[best_book].get(side_key) or {}).get("u"))
                        except Exception:
                            best_u = None
                    row_ev = {
                        "eid": eid,
                        "ent": ent,
                        "player": bucket.get("players", {}).get("name"),
                        "team": bucket.get("players", {}).get("team"),
                        "position": bucket.get("players", {}).get("position"),
                        "mkt": mkt,
                        "ln": out_ln,
                        "side": "o" if side_key == "over" else "u",
                        "live": is_live,
                        "best": {"bk": best_book, "price": best_price, "u": best_u, "line": out_ln},
                        "avg_price": side_metrics.get("avg_price"),
                        "fair_odds": side_metrics.get("fair_odds"),
                        "ev_pct": ev_pct,
                        "value_pct": side_metrics.get("value_pct"),
                        "ts": now_ms,
                        "sid": build_sid(eid, ent, mkt, out_ln),
                        "event": ev_meta,
                    }
                    seid = f"{row_ev['sid']}:{row_ev['side']}"
                    ev_candidates.append({
                        "seid": seid,
                        "row": row_ev,
                        "ev_pct": ev_pct,
                        "eid": eid,
                        "ent": ent,
                        "mkt": mkt,
                        "is_live": is_live,
                        "over_prices": over_prices_line,
                        "under_prices": under_prices_line,
                    })
                continue

            # Non-spread markets: original same-line logic
            books_for_ln = ln_entry["books"]
            has_over = any("over" in b for b in books_for_ln.values())
            has_under = any("under" in b for b in books_for_ln.values())
            if not (has_over and has_under):
                continue
            over_prices_line = [b.get("over", {}).get("price") for b in books_for_ln.values() if isinstance(b.get("over", {}).get("price"), int)]
            under_prices_line = [b.get("under", {}).get("price") for b in books_for_ln.values() if isinstance(b.get("under", {}).get("price"), int)]
            if len(over_prices_line) < EV_MIN_BOOKS_PER_SIDE or len(under_prices_line) < EV_MIN_BOOKS_PER_SIDE:
                continue
            metrics = compute_side_metrics(books_for_ln, "over", "under")
            sid_for_ln = build_sid(eid, ent, mkt, ln_val)
            for side_key in ("over", "under"):
                if not any(side_key in b for b in books_for_ln.values()):
                    continue
                side_metrics = metrics.get(side_key, {})
                ev_pct = side_metrics.get("ev_pct")
                best_book = side_metrics.get("best_book")
                best_price = side_metrics.get("best_price")
                best_u = None
                if best_book and isinstance(books_for_ln.get(best_book), dict):
                    try:
                        best_u = ((books_for_ln[best_book].get(side_key) or {}).get("u"))
                    except Exception:
                        best_u = None
                over_prices = over_prices_line
                under_prices = under_prices_line
                row_ev = {
                    "eid": eid,
                    "ent": ent,
                    "player": bucket.get("players", {}).get("name"),
                    "team": bucket.get("players", {}).get("team"),
                    "position": bucket.get("players", {}).get("position"),
                    "mkt": mkt,
                    "ln": ln_val,
                    "side": "o" if side_key == "over" else "u",
                    "live": is_live,
                    "best": {"bk": best_book, "price": best_price, "u": best_u, "line": ln_val},
                    "avg_price": side_metrics.get("avg_price"),
                    "fair_odds": side_metrics.get("fair_odds"),
                    "ev_pct": ev_pct,
                    "value_pct": side_metrics.get("value_pct"),
                    "ts": now_ms,
                    "sid": sid_for_ln,
                    "event": ev_meta,
                }
                seid = f"{sid_for_ln}:{row_ev['side']}"
                ev_candidates.append({
                    "seid": seid,
                    "row": row_ev,
                    "ev_pct": ev_pct,
                    "eid": eid,
                    "ent": ent,
                    "mkt": mkt,
                    "is_live": is_live,
                    "over_prices": over_prices,
                    "under_prices": under_prices,
                })

    # Apply writes
    pipe.execute()

    # ---------------- EV upsert (diff-based) ----------------
    # NOTE: Set EV_ENABLE=false to disable inline EV computation and use ev_worker_nfl.py instead
    EV_ENABLE = os.environ.get("EV_ENABLE", "false").lower() in ("1", "true", "yes")
    add_seids: Set[str] = set()
    upd_seids: Set[str] = set()
    if EV_ENABLE and ev_candidates:
        # Prefetch checksums for EV candidates
        seids = [c["seid"] for c in ev_candidates]
        prev_ev_cs_map: Dict[str, Any] = {}
        try:
            prev_vals = redis_client.hmget(EV_CS, seids)
            prev_ev_cs_map = {seid: val for seid, val in zip(seids, prev_vals)}
        except Exception:
            prev_ev_cs_map = {}

        # Prefetch prior scopes to detect flips (pregame <-> live)
        try:
            prev_scopes = redis_client.hmget(EV_IDX_SCOPE, seids)
            prev_scope_map = {seid: (sc.decode() if isinstance(sc, (bytes, bytearray)) else sc) for seid, sc in zip(seids, prev_scopes)}
        except Exception:
            prev_scope_map = {}
        touched_mkts_pre: Set[str] = set()
        touched_mkts_live: Set[str] = set()
        market_idx_changed = False

        def am_to_prob(o: int) -> Optional[float]:
            try:
                return (100.0/(o+100.0)) if o > 0 else (-o/(-o+100.0))
            except Exception:
                return None

        def devig_two(p_a: float, p_b: float) -> Tuple[float, float]:
            s = p_a + p_b
            if s <= 0:
                return 0.0, 0.0
            return p_a/s, p_b/s

        def power_mean(ps: List[float], k: float) -> float:
            if not ps:
                return 0.0
            try:
                return (sum(p**k for p in ps)/len(ps))**(1.0/k)
            except Exception:
                return 0.0

        def profit_from_odds(o: int) -> float:
            return (o/100.0) if o > 0 else (100.0/abs(o))

        def ev_from_fair(fair_p: Optional[float], odds: Optional[int]) -> Optional[float]:
            if fair_p is None or odds is None:
                return None
            prof = profit_from_odds(odds)
            return fair_p*prof - (1 - fair_p)

        def ev_checksum(row: Dict[str, Any]) -> str:
            live_bit = 1 if row.get("live") else 0
            worst = row.get("ev", {}).get("worst", {})
            power = row.get("ev", {}).get("power", {})
            core = f"{row.get('ln')}|{row.get('side')}|{live_bit}|{row.get('best',{}).get('bk')}|{row.get('best',{}).get('price')}|{worst.get('ev_pct')}|{worst.get('fair_odds')}|{power.get('ev_pct')}|{power.get('fair_odds')}"
            return hashlib.sha1(core.encode()).hexdigest()

        pipe_ev = redis_client.pipeline(transaction=False)
        EV_MIN_PCT = float(os.environ.get("EV_MIN_PCT", "0"))
        # Write or update EV rows
        for c in ev_candidates:
            seid = c["seid"]
            row = c["row"]
            # Compute worst/power using stored per-side prices
            over_prices = c.get("over_prices") or []
            under_prices = c.get("under_prices") or []
            over_probs = [am_to_prob(p) for p in over_prices if am_to_prob(p) is not None]
            under_probs = [am_to_prob(p) for p in under_prices if am_to_prob(p) is not None]
            p_over_worst = max(over_probs) if over_probs else None
            p_under_worst = max(under_probs) if under_probs else None
            fair_over_worst = fair_under_worst = None
            if p_over_worst is not None and p_under_worst is not None:
                fair_over_worst, fair_under_worst = devig_two(p_over_worst, p_under_worst)
            POWER_K = float(os.environ.get("EV_POWER_K", "2.0"))
            p_over_power = power_mean(over_probs, POWER_K) if over_probs else None
            p_under_power = power_mean(under_probs, POWER_K) if under_probs else None
            fair_over_power = fair_under_power = None
            if p_over_power is not None and p_under_power is not None:
                fair_over_power, fair_under_power = devig_two(p_over_power, p_under_power)
            # EV vs best price
            best_info = row.get("best", {})
            best_price = best_info.get("price") if isinstance(best_info.get("price"), int) else None
            side_is_over = (row.get("side") == "o")
            worst_fair_p = fair_over_worst if side_is_over else fair_under_worst
            power_fair_p = fair_over_power if side_is_over else fair_under_power
            worst_ev_val = ev_from_fair(worst_fair_p, best_price)
            power_ev_val = ev_from_fair(power_fair_p, best_price)
            def prob_to_american(p: Optional[float]) -> Optional[int]:
                if p is None or p <= 0 or p >= 1:
                    return None
                return int(round(-100 * (p/(1-p)))) if p > 0.5 else int(round(100 * ((1-p)/p)))
            worst_fair_odds = prob_to_american(worst_fair_p)
            power_fair_odds = prob_to_american(power_fair_p)
            row.setdefault("ev", {})
            row["ev"]["worst"] = {"ev_pct": (worst_ev_val*100.0) if worst_ev_val is not None else None, "fair_odds": worst_fair_odds}
            row["ev"]["power"] = {"ev_pct": (power_ev_val*100.0) if power_ev_val is not None else None, "fair_odds": power_fair_odds, "k": POWER_K}
            row["ev_pct"] = row["ev"]["worst"]["ev_pct"]
            ev_pct = row["ev_pct"]
            # EV threshold gating: only persist rows with EV > EV_MIN_PCT
            if ev_pct is None or float(ev_pct) <= EV_MIN_PCT:
                # Skip write; old rows will be removed by seen diff
                continue
            eid = c["eid"]; ent = c["ent"]; mkt = c["mkt"]; is_live = c["is_live"]
            cs = ev_checksum(row)
            prev_cs = prev_ev_cs_map.get(seid)
            if prev_cs != cs:
                pipe_ev.hset(EV_ROWS, seid, json.dumps(row, separators=(",", ":")))
                pipe_ev.hset(EV_CS, seid, cs)
                # indexes
                pipe_ev.sadd(f"{EV_BY_EVENT_PREFIX}{eid}", seid)
                pipe_ev.sadd(f"{EV_BY_ENTITY_PREFIX}{ent}", seid)
                pipe_ev.sadd(f"{EV_BY_EVENT_MKT_PREFIX}{eid}|{mkt}", seid)
                pipe_ev.hset(EV_IDX_EID, seid, eid)
                pipe_ev.hset(EV_IDX_ENT, seid, ent)
                pipe_ev.hset(EV_IDX_MKT, seid, mkt)
                # market index + counts
                scope_str = "live" if is_live else "pregame"
                # Ensure market shows up in global and scope sets
                pipe_ev.sadd(EV_MKT_IDX_ALL, mkt)
                if is_live:
                    pipe_ev.sadd(EV_MKT_IDX_LIVE, mkt)
                    touched_mkts_live.add(mkt)
                else:
                    pipe_ev.sadd(EV_MKT_IDX_PRE, mkt)
                    touched_mkts_pre.add(mkt)
                # Count adjustments
                prev_scope = (prev_scope_map.get(seid) or "").strip().lower()
                if prev_cs is None:
                    # brand new row
                    if is_live:
                        pipe_ev.hincrby(EV_MKT_COUNT_LIVE, mkt, 1)
                        touched_mkts_live.add(mkt)
                    else:
                        pipe_ev.hincrby(EV_MKT_COUNT_PRE, mkt, 1)
                        touched_mkts_pre.add(mkt)
                    market_idx_changed = True
                else:
                    # Update; only change counts on scope flip
                    if prev_scope and prev_scope != scope_str:
                        if prev_scope == "live":
                            pipe_ev.hincrby(EV_MKT_COUNT_LIVE, mkt, -1)
                            touched_mkts_live.add(mkt)
                        else:
                            pipe_ev.hincrby(EV_MKT_COUNT_PRE, mkt, -1)
                            touched_mkts_pre.add(mkt)
                        if is_live:
                            pipe_ev.hincrby(EV_MKT_COUNT_LIVE, mkt, 1)
                            touched_mkts_live.add(mkt)
                        else:
                            pipe_ev.hincrby(EV_MKT_COUNT_PRE, mkt, 1)
                            touched_mkts_pre.add(mkt)
                        market_idx_changed = True
                # Remember current scope for this seid
                pipe_ev.hset(EV_IDX_SCOPE, seid, scope_str)
                if prev_cs is None:
                    add_seids.add(seid)
                else:
                    upd_seids.add(seid)
            # Always assert sort/live membership idempotently
            worst_ev = (row.get("ev", {}).get("worst", {}) or {}).get("ev_pct")
            power_ev = (row.get("ev", {}).get("power", {}) or {}).get("ev_pct")
            if worst_ev is not None:
                if is_live:
                    pipe_ev.zadd(EV_SORT_LIVE_FMT.format(mkt=mkt), {seid: float(worst_ev)})
                    pipe_ev.zadd(EV_SORT_LIVE_METHOD_FMT.format(mkt=mkt, method="worst"), {seid: float(worst_ev)})
                    if power_ev is not None:
                        pipe_ev.zadd(EV_SORT_LIVE_METHOD_FMT.format(mkt=mkt, method="power"), {seid: float(power_ev)})
                    pipe_ev.sadd(EV_IS_LIVE, seid)
                    pipe_ev.zrem(EV_SORT_PRE_FMT.format(mkt=mkt), seid)
                else:
                    pipe_ev.zadd(EV_SORT_PRE_FMT.format(mkt=mkt), {seid: float(worst_ev)})
                    pipe_ev.zadd(EV_SORT_PRE_METHOD_FMT.format(mkt=mkt, method="worst"), {seid: float(worst_ev)})
                    if power_ev is not None:
                        pipe_ev.zadd(EV_SORT_PRE_METHOD_FMT.format(mkt=mkt, method="power"), {seid: float(power_ev)})
                    pipe_ev.srem(EV_IS_LIVE, seid)
                    pipe_ev.zrem(EV_SORT_LIVE_FMT.format(mkt=mkt), seid)
            # Track in new_ev_seen now that we decided to persist
            new_ev_seen.add(seid)
        pipe_ev.execute()

        # Deletions via seen diff
        try:
            old_ev_seen = set(redis_client.smembers(EV_SEEN) or [])
        except Exception:
            old_ev_seen = set()
        del_seids = old_ev_seen - new_ev_seen
        if del_seids:
            pipe_del = redis_client.pipeline(transaction=False)
            del_list = list(del_seids)
            try:
                del_eids = redis_client.hmget(EV_IDX_EID, del_list)
                del_ents = redis_client.hmget(EV_IDX_ENT, del_list)
                del_mkts = redis_client.hmget(EV_IDX_MKT, del_list)
                idx_map = {s: {"eid": a, "ent": b, "mkt": c} for s, a, b, c in zip(del_list, del_eids, del_ents, del_mkts)}
            except Exception:
                idx_map = {s: {"eid": None, "ent": None, "mkt": None} for s in del_list}
            # Fetch scopes for deletions to decrement correct counters
            try:
                del_scopes = redis_client.hmget(EV_IDX_SCOPE, del_list)
                del_scope_map = {s: (sc.decode() if isinstance(sc, (bytes, bytearray)) else sc) for s, sc in zip(del_list, del_scopes)}
            except Exception:
                del_scope_map = {}
            for seid in del_list:
                pipe_del.hdel(EV_ROWS, seid)
                pipe_del.hdel(EV_CS, seid)
                pipe_del.srem(EV_IS_LIVE, seid)
                pipe_del.hdel(EV_IDX_SCOPE, seid)
                eid = idx_map[seid]["eid"]; ent = idx_map[seid]["ent"]; mkt = idx_map[seid]["mkt"]
                if eid:
                    pipe_del.srem(f"{EV_BY_EVENT_PREFIX}{eid}", seid)
                if ent:
                    pipe_del.srem(f"{EV_BY_ENTITY_PREFIX}{ent}", seid)
                if eid and mkt:
                    pipe_del.srem(f"{EV_BY_EVENT_MKT_PREFIX}{eid}|{mkt}", seid)
                    pipe_del.zrem(EV_SORT_PRE_FMT.format(mkt=mkt), seid)
                    pipe_del.zrem(EV_SORT_LIVE_FMT.format(mkt=mkt), seid)
                # decrement market counts for the right scope
                if mkt:
                    mkt_dec = mkt.decode() if isinstance(mkt, (bytes, bytearray)) else mkt
                    sc = (del_scope_map.get(seid) or "").strip().lower()
                    if sc == "live":
                        pipe_del.hincrby(EV_MKT_COUNT_LIVE, mkt_dec, -1)
                        # mark touched for reconciliation
                        try:
                            touched_mkts_live.add(mkt_dec)
                        except Exception:
                            pass
                    else:
                        pipe_del.hincrby(EV_MKT_COUNT_PRE, mkt_dec, -1)
                        try:
                            touched_mkts_pre.add(mkt_dec)
                        except Exception:
                            pass
                    market_idx_changed = True
                pipe_del.hdel(EV_IDX_EID, seid)
                pipe_del.hdel(EV_IDX_ENT, seid)
                pipe_del.hdel(EV_IDX_MKT, seid)
            pipe_del.execute()

        # Replace EV_SEEN with current snapshot
        pipe_seen = redis_client.pipeline(transaction=False)
        if old_ev_seen:
            pipe_seen.delete(EV_SEEN)
        if new_ev_seen:
            pipe_seen.sadd(EV_SEEN, *list(new_ev_seen))
        pipe_seen.execute()

        # Reconcile market index sets based on counts (avoid negatives, remove empty)
        if 'touched_mkts_pre' in locals() and 'touched_mkts_live' in locals() and (touched_mkts_pre or touched_mkts_live):
            mkts_pre = list(touched_mkts_pre)
            mkts_live = list(touched_mkts_live)
            try:
                pre_counts = redis_client.hmget(EV_MKT_COUNT_PRE, mkts_pre) if mkts_pre else []
                live_counts = redis_client.hmget(EV_MKT_COUNT_LIVE, mkts_live) if mkts_live else []
            except Exception:
                pre_counts, live_counts = [], []
            pre_map = {m: (int(v) if v not in (None, b"", "") else 0) for m, v in zip(mkts_pre, pre_counts)}
            live_map = {m: (int(v) if v not in (None, b"", "") else 0) for m, v in zip(mkts_live, live_counts)}
            pipe_idx = redis_client.pipeline(transaction=False)
            for m, cnt in pre_map.items():
                if cnt <= 0:
                    pipe_idx.hdel(EV_MKT_COUNT_PRE, m)
                    pipe_idx.srem(EV_MKT_IDX_PRE, m)
                else:
                    pipe_idx.sadd(EV_MKT_IDX_PRE, m)
            for m, cnt in live_map.items():
                if cnt <= 0:
                    pipe_idx.hdel(EV_MKT_COUNT_LIVE, m)
                    pipe_idx.srem(EV_MKT_IDX_LIVE, m)
                else:
                    pipe_idx.sadd(EV_MKT_IDX_LIVE, m)
            mkts_all = set(mkts_pre) | set(mkts_live)
            need_pre = [m for m in mkts_all if m not in pre_map]
            need_live = [m for m in mkts_all if m not in live_map]
            if need_pre:
                vals = redis_client.hmget(EV_MKT_COUNT_PRE, need_pre)
                for m, v in zip(need_pre, vals):
                    pre_map[m] = int(v) if v not in (None, b"", "") else 0
            if need_live:
                vals = redis_client.hmget(EV_MKT_COUNT_LIVE, need_live)
                for m, v in zip(need_live, vals):
                    live_map[m] = int(v) if v not in (None, b"", "") else 0
            for m in mkts_all:
                if (pre_map.get(m, 0) <= 0) and (live_map.get(m, 0) <= 0):
                    pipe_idx.srem(EV_MKT_IDX_ALL, m)
                else:
                    pipe_idx.sadd(EV_MKT_IDX_ALL, m)
            pipe_idx.execute()

        # Publish EV deltas (also when market index changed)
        if add_seids or upd_seids or del_seids or ('market_idx_changed' in locals() and market_idx_changed):
            pub_pipe_ev = redis_client.pipeline(transaction=False)
            pub_pipe_ev.incr(EV_VERSION_KEY)
            res_ev = pub_pipe_ev.execute()
            v_ev = int(res_ev[0]) if res_ev and isinstance(res_ev[0], int) else None
            msg_ev = json.dumps({
                "v": v_ev,
                "add": list(add_seids)[:500],
                "upd": list(upd_seids)[:500],
                "del": list(del_seids)[:500],
            }, separators=(",", ":"))
            redis_client.publish(EV_PUB, msg_ev)

    # Compute global removals via props:seen diff
    del_sids: set = set()
    try:
        old_seen = set(redis_client.smembers(PROPS_SEEN) or [])
    except Exception:
        old_seen = set()
    del_sids = old_seen - new_seen

    if del_sids:
        # Batch fetch index data for all deleted SIDs
        del_sids_list = list(del_sids)
        try:
            eid_vals = redis_client.hmget(PROPS_IDX_EID, del_sids_list)
            ent_vals = redis_client.hmget(PROPS_IDX_ENT, del_sids_list)
            mkt_vals = redis_client.hmget(PROPS_IDX_MKT, del_sids_list)
            idx_map = {sid: {"eid": eid, "ent": ent, "mkt": mkt} 
                       for sid, eid, ent, mkt in zip(del_sids_list, eid_vals, ent_vals, mkt_vals)}
        except Exception:
            idx_map = {sid: {"eid": None, "ent": None, "mkt": None} for sid in del_sids_list}
        
        # Batch fetch primary_current values for SIDs being deleted
        primary_keys_to_check = []
        primary_key_map = {}  # primary_key -> sid
        for sid in del_sids_list:
            idx = idx_map.get(sid, {})
            eid = idx.get("eid")
            ent = idx.get("ent")
            mkt = idx.get("mkt")
            if eid and ent and mkt:
                primary_key = f"{eid}|{ent}|{mkt}"
                primary_keys_to_check.append(primary_key)
                primary_key_map[primary_key] = sid
        
        current_primaries = {}
        if primary_keys_to_check:
            try:
                primary_vals = redis_client.hmget(PROPS_PRIMARY_CURRENT, primary_keys_to_check)
                current_primaries = {pk: (val.decode() if isinstance(val, bytes) else val) 
                                    for pk, val in zip(primary_keys_to_check, primary_vals) if val}
            except Exception:
                pass
        
        pipe2 = redis_client.pipeline(transaction=False)
        for sid in del_sids_list:
            idx = idx_map.get(sid, {})
            eid = idx.get("eid")
            ent = idx.get("ent")
            mkt = idx.get("mkt")
            
            pipe2.hdel(PROPS_ROWS_PRIM, sid)
            # delete family string keys
            pipe2.delete(f"{PROPS_ROWS_ALT_PREFIX}{sid}")
            pipe2.delete(f"{PROPS_CS_ALT_PREFIX}{sid}")
            pipe2.hdel(PROPS_CS_PRIM, sid)
            if mkt:
                pipe2.zrem(PROPS_SORT_PRE_FMT.format(mkt=mkt), sid)
                pipe2.zrem(PROPS_SORT_LIVE_FMT.format(mkt=mkt), sid)
            pipe2.srem(PROPS_IS_LIVE, sid)
            if eid:
                pipe2.srem(f"{PROPS_BY_EVENT_PREFIX}{eid}", sid)
                if mkt:
                    pipe2.srem(f"{PROPS_BY_EVENT_MKT_PREFIX}{eid}|{mkt}", sid)
                    pipe2.srem(f"{PROPS_BY_EVENT_MKT_PREGAME_PREFIX}{eid}|{mkt}", sid)
                    pipe2.srem(f"{PROPS_BY_EVENT_MKT_LIVE_PREFIX}{eid}|{mkt}", sid)
            if ent:
                pipe2.srem(f"{PROPS_BY_ENTITY_PREFIX}{ent}", sid)
            if eid and ent and mkt:
                for side_ou in ("o", "u"):
                    pipe2.zrem(f"{PROPS_ALT_IDX_PREFIX}{eid}|{ent}|{mkt}|{side_ou}", sid)
            # Cleanup new keys for frontend ladders tool
            # 1. Remove sid2primary mapping
            pipe2.hdel(PROPS_SID2PRIMARY, sid)
            # 2. Remove SID from (ent, mkt) set
            if ent and mkt:
                pipe2.srem(PROPS_SIDS_ENT_MKT_FMT.format(ent=ent, mkt=mkt), sid)
            # 3. If this was a primary SID, remove from primary_current
            if eid and ent and mkt:
                primary_key = f"{eid}|{ent}|{mkt}"
                current_primary = current_primaries.get(primary_key)
                if current_primary == sid:
                    pipe2.hdel(PROPS_PRIMARY_CURRENT, primary_key)
            pipe2.hdel(PROPS_IDX_EID, sid)
            pipe2.hdel(PROPS_IDX_ENT, sid)
            pipe2.hdel(PROPS_IDX_MKT, sid)
        pipe2.execute()

    # Update props:seen to current snapshot
    pipe3 = redis_client.pipeline(transaction=False)
    if old_seen:
        # Replace by deleting old and adding new; or compute set ops with SINTER if needed
        pipe3.delete(PROPS_SEEN)
    if new_seen:
        pipe3.sadd(PROPS_SEEN, *list(new_seen))
    # Update active markets SET (efficient delta approach)
    try:
        old_mkts = set(redis_client.smembers(PROPS_MKTS) or [])
    except Exception:
        old_mkts = set()
    add_mkts = new_mkts - old_mkts
    del_mkts = old_mkts - new_mkts
    if add_mkts:
        pipe3.sadd(PROPS_MKTS, *list(add_mkts))
    if del_mkts:
        pipe3.srem(PROPS_MKTS, *list(del_mkts))
    pipe3.execute()

    # Log delta summary for observability
    elapsed = time.time() - start_time
    try:
        logger.info(f"props_upsert: add={len(add_sids)} upd={len(upd_sids)} del={len(del_sids)} seen={len(new_seen)} time={elapsed:.2f}s")
    except Exception:
        pass

    # Publish deltas
    if add_sids or upd_sids or del_sids:
        pub_pipe = redis_client.pipeline(transaction=False)
        pub_pipe.incr(PROPS_VERSION_KEY)
        res = pub_pipe.execute()
        v = int(res[0]) if res and isinstance(res[0], int) else None
        msg = json.dumps({
            "v": v,
            "add": list(add_sids)[:500],
            "upd": list(upd_sids)[:500],
            "del": list(del_sids)[:500],
        }, separators=(",", ":"))
        redis_client.publish(PROPS_PUB, msg)

@dataclass
class NormalizedOdds:
    """Normalized odds data structure from OddsBlaze"""
    event_id: str
    market: str
    market_code: str
    player_id: Optional[str]
    player_name: Optional[str] 
    side: str  # over/under/home/away/yes/no
    line: Optional[float]
    price: int
    book: str
    desktop_link: Optional[str]
    mobile_link: Optional[str]
    sgp_id: Optional[str]
    is_main: bool
    last_update: str
    position: Optional[str] = None
    team_abbr: Optional[str] = None
    limit_max: Optional[float] = None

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
        "User-Agent": "OddSmash/1.0"
    })
    
    return s

SESSION = build_session()

# --------------- Metrics helpers (from current ingestor) ---------------
def american_to_prob(o: float) -> float:
    return (100.0/(o+100.0)) if o > 0 else (-o/(-o+100.0))

def am_to_dec(o: float) -> float:
    return (1 + o/100.0) if o > 0 else (1 + 100.0/abs(o))

def dec_to_am(d: float) -> int:
    if d <= 1:
        return 0
    return round(100 * (d - 1)) if d >= 2 else round(-100 / (d - 1))

def prob_to_am(p: float | None) -> int | None:
    if p is None or p <= 0 or p >= 1:
        return None
    return round(-100 * (p/(1-p))) if p > 0.5 else round(100 * ((1-p)/p))

def compute_side_metrics(books: Dict[str, Dict[str, Any]], side_a: str, side_b: str) -> Dict[str, Any]:
    """Calculate metrics for two-sided markets (over/under, yes/no, home/away)."""
    full_books = {b: v for b, v in books.items()
                  if isinstance(v.get(side_a), dict) and isinstance(v.get(side_b), dict)
                  and v[side_a].get("price") is not None and v[side_b].get("price") is not None}

    if len(full_books) >= 2:
        p_a = [american_to_prob(full_books[b][side_a]["price"]) for b in full_books]
        p_b = [american_to_prob(full_books[b][side_b]["price"]) for b in full_books]
        pa = sum(p_a)/len(p_a); pb = sum(p_b)/len(p_b)
        vig = pa + pb
        fair_a = pa/vig if vig > 0 else None
        fair_b = pb/vig if vig > 0 else None
    else:
        fair_a = fair_b = None

    out: Dict[str, Any] = {}
    for side, fair_p in ((side_a, fair_a), (side_b, fair_b)):
        side_prices = [(b, books[b][side]["price"])
                       for b in books
                       if isinstance(books[b].get(side), dict) and books[b][side].get("price") is not None]
        if not side_prices:
            continue

        decimals = [(b, am_to_dec(p)) for b, p in side_prices]
        avg_dec = sum(d for _, d in decimals) / len(decimals)
        avg_price = dec_to_am(avg_dec)

        best_book, best_dec = max(decimals, key=lambda t: t[1])
        best_price = round(100 * (best_dec - 1)) if best_dec >= 2 else round(-100 / (best_dec - 1))

        if fair_p is not None:
            profit = (best_price/100.0) if best_price > 0 else (100.0/abs(best_price))
            ev_pct = (fair_p * profit - (1 - fair_p)) * 100.0
        else:
            ev_pct = None

        value_pct = (best_dec / avg_dec - 1) * 100.0

        out[side] = {
            "avg_price": int(avg_price),
            "avg_decimal": avg_dec,
            "fair_odds": prob_to_am(fair_p),
            "ev_pct": ev_pct,
            "best_book": best_book,
            "best_price": int(best_price),
            "value_pct": value_pct,
        }
    return out

def is_player_prop(market_name: str, odds_item: Dict[str, Any]) -> bool:
    """Determine if this is a player prop vs game prop."""
    market_lower = market_name.lower()
    
    # Direct keyword check
    if any(keyword in market_lower for keyword in PLAYER_MARKET_KEYWORDS):
        return True
    
    # Check if it has player data
    if odds_item.get("player") and odds_item["player"].get("id"):
        return True
        
    # Explicit game markets
    if market_name in GAME_MARKETS:
        return False
        
    return False

def normalize_market_name(market_name: str) -> str:
    """Convert OddsBlaze market name to internal code."""
    if market_name in MARKET_NAME_MAP:
        return MARKET_NAME_MAP[market_name]

    slug = market_name.lower().replace("+", " and ")
    slug = re.sub(r"[^a-z0-9]+", "_", slug)
    slug = re.sub(r"_+", "_", slug).strip("_")
    return slug

def parse_odds_side(
    odds_item: Dict[str, Any],
    market_code: str,
    home_abbr: str,
    home_name: str,
    away_abbr: str,
    away_name: str,
) -> Tuple[str, Optional[float]]:
    """Extract side and line from OddsBlaze odds item, with spread/moneyline home/away inference."""
    selection = odds_item.get("selection", {})
    raw_side = (selection.get("side") or "").lower()
    line = selection.get("line")

    # Totals and player O/U
    if raw_side in ("over", "under"):
        return raw_side, line

    # Yes/No markets
    if raw_side in ("yes", "no"):
        return raw_side, None

    # Explicit home/away
    if raw_side in ("home", "away"):
        return raw_side, line

    name_lower = (selection.get("name") or odds_item.get("name") or "").lower()
    home_abbr_l = (home_abbr or "").lower(); away_abbr_l = (away_abbr or "").lower()
    home_name_l = (home_name or "").lower(); away_name_l = (away_name or "").lower()

    # For spreads and moneyline, infer side from team name/abbr in selection name
    if market_code in ("spread", "moneyline"):
        if home_name_l and home_name_l in name_lower:
            return "home", line
        if away_name_l and away_name_l in name_lower:
            return "away", line
        if home_abbr_l and home_abbr_l in name_lower:
            return "home", line
        if away_abbr_l and away_abbr_l in name_lower:
            return "away", line
        # Fallback: unknown side for this market
        return "unknown", line

    # Generic inference for other markets
    if "over" in name_lower:
        return "over", line
    if "under" in name_lower:
        return "under", line
    if "yes" in name_lower or "to score" in name_lower:
        return "yes", None
    if "no" in name_lower:
        return "no", None
    return "unknown", line

def pick_best_candidate(cands: List[Dict[str, Any]], side: str) -> Optional[Dict[str, Any]]:
    """Select best candidate per side with main>line>price priority."""
    if not cands:
        return None

    mains = [c for c in cands if c.get("is_main")]
    pool0 = mains if mains else cands

    numeric = [c for c in pool0 if isinstance(c.get("line"), (int, float))]
    chosen_line = None

    if side == "over" and numeric:
        chosen_line = min(c["line"] for c in numeric)
        pool = [c for c in numeric if c["line"] == chosen_line]
    elif side == "under" and numeric:
        chosen_line = max(c["line"] for c in numeric)
        pool = [c for c in numeric if c["line"] == chosen_line]
    elif side == "home" and numeric:
        chosen_line = max(c["line"] for c in numeric)
        pool = [c for c in numeric if c["line"] == chosen_line]
    elif side == "away" and numeric:
        chosen_line = min(c["line"] for c in numeric)
        pool = [c for c in numeric if c["line"] == chosen_line]
    else:
        pool = pool0

    best_price = max(pool, key=lambda x: x["price"])["price"]
    tied = [c for c in pool if c["price"] == best_price]

    if len(tied) == 1:
        chosen = tied[0].copy()
    else:
        chosen = tied[0].copy()
        chosen["book"] = ", ".join(sorted(c["book"] for c in tied))

    if chosen_line is not None:
        chosen["line"] = chosen_line

    chosen.pop("is_main", None)
    return chosen

def fetch_sportsbook_odds(sportsbook: str) -> Optional[Dict[str, Any]]:
    """Fetch odds for a single sportsbook from OddsBlaze."""
    # New API structure: query params instead of path segments
    params = {
        "key": ODDSBLAZE_API_KEY,
        "sportsbook": sportsbook,
        "league": VENDOR_SPORT_KEY
    }
    
    try:
        resp = SESSION.get(ODDSBLAZE_API_BASE, params=params, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        
        logger.debug(f"Fetched {sportsbook}: {len(data.get('events', []))} events")
        return data
        
    except requests.RequestException as e:
        logger.error(f"Failed to fetch {sportsbook}: {e}")
        return None
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JSON from {sportsbook}: {e}")
        return None

def normalize_sportsbook_data(data: Dict[str, Any]) -> Tuple[List[NormalizedOdds], Dict[str, Dict]]:
    """Normalize OddsBlaze sportsbook data into our standard format."""
    if not data or "events" not in data:
        return [], {}
        
    sportsbook = data.get("sportsbook", {})
    book_id = sportsbook.get("id", "unknown")
    updated_at = data.get("updated", "")
    
    normalized = []
    events_info = {}
    
    for event in data["events"]:
        event_id = event["id"]
        raw_live = bool(event.get("live", False))
        
        # Extract event info
        teams = event.get("teams", {})
        home_team = teams.get("home", {})
        away_team = teams.get("away", {})
        # Normalize vendor quirks in abbreviations
        home_abbr_norm = normalize_team_abbr(home_team.get("abbreviation", ""), home_team.get("name"))
        away_abbr_norm = normalize_team_abbr(away_team.get("abbreviation", ""), away_team.get("name"))
        # Drop clearly finished or way-future events
        try:
            dt_obj = datetime.fromisoformat((event.get("date", "")).replace("Z", "+00:00")).astimezone(timezone.utc)
        except Exception:
            dt_obj = None
        now_utc = datetime.now(timezone.utc)
        if dt_obj:
            if now_utc > dt_obj + timedelta(hours=8):
                continue
            if now_utc < dt_obj - timedelta(days=14):
                continue
        start_iso = event.get("date", "")
        is_live = coerce_live(raw_live, start_iso)
        
        events_info[event_id] = {
            "id": event_id,
            "home": {
                "id": home_team.get("id", ""),
                "name": home_team.get("name", ""),
                "abbr": home_abbr_norm,
            },
            "away": {
                "id": away_team.get("id", ""),
                "name": away_team.get("name", ""),
                "abbr": away_abbr_norm,
            },
            "start": start_iso,
            "live": is_live
        }
        
        # Process both live and pregame events uniformly
            
        for odds_item in event.get("odds", []):
            market_name = odds_item.get("market", "")
            if not market_name:
                continue
                
            market_code = normalize_market_name(market_name)
            is_player = is_player_prop(market_name, odds_item)
            
            # main flag from vendor
            is_main = bool(odds_item.get("main", False))
            # For spread markets, only keep selections explicitly marked main=true
            if market_code == "spread" and not is_main:
                continue
                
            side, line = parse_odds_side(
                odds_item,
                market_code,
                home_abbr_norm,
                home_team.get("name", ""),
                away_abbr_norm,
                away_team.get("name", ""),
            )
            if side == "unknown":
                continue
                
            # Parse price (handle formats like "-114", "+150")
            price_str = odds_item.get("price", "")
            if not price_str:
                continue
                
            try:
                # Remove any non-numeric characters except +/- at the start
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
                
            # Player info (use vendor IDs; no external cache - same approach as NBA)
            player_id = None
            player_name = None
            position = None
            team_abbr = None
            
            if is_player:
                player_data = odds_item.get("player", {})
                player_name = player_data.get("name", "")
                position = player_data.get("position", "")
                
                team_data = player_data.get("team", {})
                team_abbr = normalize_team_abbr(team_data.get("abbreviation", ""), team_data.get("name"))
                
                # Use vendor ID directly, or create synthetic ID from name
                raw_pid = player_data.get("id")
                if raw_pid:
                    player_id = raw_pid
                elif player_name:
                    # Create synthetic ID from player name + team
                    safe = re.sub(r"[^a-z0-9]+", "_", player_name.lower()).strip("_")
                    team_part = (team_abbr or "").lower()
                    player_id = f"ob_{safe}_{team_part}" if team_part else f"ob_{safe}"
                else:
                    continue  # Skip if no player name or ID
                        
            # Extract links (both desktop and mobile)
            links = odds_item.get("links", {})
            desktop_link = links.get("desktop")
            mobile_link = links.get("mobile")
            sgp_id = odds_item.get("sgp")
            # Limits (ProphetX and future): parse limits.max -> float
            limit_max_val: Optional[float] = None
            try:
                lims = odds_item.get("limits", {})
                raw_lim = lims.get("max")
                if isinstance(raw_lim, (int, float)):
                    limit_max_val = float(raw_lim)
                elif isinstance(raw_lim, str) and raw_lim.strip():
                    limit_max_val = float(raw_lim.strip())
            except Exception:
                limit_max_val = None
            
            normalized.append(NormalizedOdds(
                event_id=event_id,
                market=market_name, 
                market_code=market_code,
                player_id=player_id,
                player_name=player_name,
                side=side,
                line=line,
                price=price,
                book=book_id,
                desktop_link=desktop_link,
                mobile_link=mobile_link,
                sgp_id=sgp_id,
                is_main=is_main,
                last_update=updated_at,
                position=position,
                team_abbr=team_abbr,
                limit_max=limit_max_val
            ))
            
    return normalized, events_info

def group_odds_by_market(normalized_odds: List[NormalizedOdds]) -> Dict[str, List[NormalizedOdds]]:
    """Group normalized odds by market code."""
    market_groups = defaultdict(list)
    for odds in normalized_odds:
        market_groups[odds.market_code].append(odds)
    return dict(market_groups)

def build_market_primary_key(market_odds: List[NormalizedOdds], events_info: Dict[str, Dict], scope: str = "pregame") -> Dict[str, Any]:
    """Build market-level primary key payload."""
    if not market_odds:
        return {}
        
    # Group by event and player
    events = defaultdict(lambda: {"event": {}, "players": {}})
    has_player_data = False
    # All odds in this call are same market; capture normalized market_code
    current_market_code = market_odds[0].market_code if market_odds else ""
    
    for odds in market_odds:
        event_data = events[odds.event_id]
        
        # Set event info from events_info if available
        if odds.event_id in events_info:
            event_info = events_info[odds.event_id]
            event_data["event"] = {
                "id": odds.event_id,
                "home": event_info["home"]["abbr"],
                "away": event_info["away"]["abbr"],
                "start": event_info["start"],
                "live": event_info["live"]
            }
        else:
            event_data["event"] = {
                "id": odds.event_id,
                "start": odds.last_update
            }
        
        if odds.player_id:
            # Player prop
            player_key = odds.player_id
            if player_key not in event_data["players"]:
                event_data["players"][player_key] = {
                    "name": odds.player_name,
                    "position": odds.position,
                    "team": odds.team_abbr,
                    "player_id": odds.player_id,
                    "primary_line": odds.line,
                    "books": {},
                    "best": {},
                    "metrics": {}
                }
                
            player_data = event_data["players"][player_key]
            has_player_data = True
            
            # Add book data
            if odds.book not in player_data["books"]:
                player_data["books"][odds.book] = {}
            existing_entry = player_data["books"][odds.book].get(odds.side)
            incoming_is_main = bool(odds.is_main)
            if existing_entry is None:
                player_data["books"][odds.book][odds.side] = {
                    "price": odds.price,
                    "line": odds.line,
                    "links": {
                        "desktop": odds.desktop_link,
                        "mobile": odds.mobile_link
                    },
                    "sgp": odds.sgp_id,
                    "_is_main": incoming_is_main,
                }
            else:
                existing_is_main = bool(existing_entry.get("_is_main"))
                # Prefer main=true; don't let non-main overwrite a main entry
                if existing_is_main and not incoming_is_main:
                    pass
                elif incoming_is_main and not existing_is_main:
                    player_data["books"][odds.book][odds.side] = {
                        "price": odds.price,
                        "line": odds.line,
                        "links": {
                            "desktop": odds.desktop_link,
                            "mobile": odds.mobile_link
                        },
                        "sgp": odds.sgp_id,
                        "_is_main": True,
                    }
                else:
                    # Both non-main or both main: keep first seen
                    pass
        else:
            # Game prop - handled in dedicated game primary key builder
            continue

    if not has_player_data:
        return {}

    # Remove events that ended up without any player entries (pure game markets)
    events = {event_id: data for event_id, data in events.items() if data["players"]}
    if not events:
        return {}
            
    # Calculate best odds and metrics for each player; also select primary_line
    for event_id, event_data in events.items():
        for player_id, player_data in event_data["players"].items():
            books = player_data["books"]
            # Collect all numeric lines and is_main flags for selection
            line_counts: Dict[float, int] = {}
            main_lines: Set[float] = set()
            for book_sides in books.values():
                for side_entry in book_sides.values():
                    ln = side_entry.get("line")
                    if isinstance(ln, (int, float)):
                        line_counts[ln] = line_counts.get(ln, 0) + 1
                        if side_entry.get("_is_main"):
                            main_lines.add(ln)
            # Select primary line
            chosen_line = player_data.get("primary_line")
            if line_counts:
                # 1) Prefer any line that appears with main=true (take the most common among them)
                if main_lines:
                    chosen_line = max(((ln, line_counts.get(ln, 0)) for ln in main_lines), key=lambda kv: kv[1])[0]
                else:
                    # 2) For passing TDs, default to 1.5 if present
                    if current_market_code == "passing_tds" and 1.5 in line_counts:
                        chosen_line = 1.5
                    else:
                        # 3) Otherwise, consensus: line with highest count
                        chosen_line = max(line_counts.items(), key=lambda kv: kv[1])[0]
            player_data["primary_line"] = chosen_line
            # Normalize per-book sides so primary shows a single line per book
            books = player_data["books"]
            for book, sides in list(books.items()):
                over = sides.get("over")
                under = sides.get("under")
                if chosen_line is not None and (over or under):
                    over_matches = bool(over and over.get("line") == chosen_line)
                    under_matches = bool(under and under.get("line") == chosen_line)
                    # If exactly one side matches primary line, drop the other side if it doesn't match
                    if over_matches ^ under_matches:
                        if over and not over_matches:
                            sides.pop("over", None)
                        if under and not under_matches:
                            sides.pop("under", None)
                    # If both exist but disagree on line, prefer the main=true side
                    elif over and under and over.get("line") != under.get("line"):
                        over_main = bool(over.get("_is_main"))
                        under_main = bool(under.get("_is_main"))
                        if over_main and not under_main:
                            sides.pop("under", None)
                        elif under_main and not over_main:
                            sides.pop("over", None)

            # Calculate comprehensive metrics first to get EV data
            metrics_result = {}
            has_over_under = any("over" in book_data and "under" in book_data for book_data in books.values())
            has_yes_no = any("yes" in book_data and "no" in book_data for book_data in books.values())
            
            if has_over_under:
                metrics_result = compute_side_metrics(books, "over", "under")
            elif has_yes_no:
                metrics_result = compute_side_metrics(books, "yes", "no")
            
            # Find best odds with proper line + odds logic for each side
            all_sides = set()
            for book_data in books.values():
                all_sides.update(book_data.keys())
            
            for side in all_sides:
                candidates = []
                
                # Collect all books for this side
                for book, sides in books.items():
                    if side in sides:
                        candidates.append({
                            "book": book,
                            "price": sides[side]["price"], 
                            "line": sides[side]["line"],
                            "links": sides[side]["links"]
                        })
                
                if not candidates:
                    continue
                # If we have a chosen primary line, filter to that line when possible
                if player_data.get("primary_line") is not None:
                    pline = player_data["primary_line"]
                    filtered = [c for c in candidates if c.get("line") == pline]
                    if filtered:
                        candidates = filtered
                
                # Determine best based on side type and line value
                if side == "over":
                    # OVER: Lower line is better, then better odds
                    # Sort by: 1) line (ascending), 2) price (descending)
                    best_candidate = min(candidates, key=lambda x: (
                        x["line"] if x["line"] is not None else float('inf'),  # Lower line first
                        -x["price"]  # Higher price (better odds) second
                    ))
                    best_line = best_candidate["line"]
                    best_price = best_candidate["price"]
                    
                    # Find all books with the same best line and price
                    best_candidates = [c for c in candidates 
                                     if c["line"] == best_line and c["price"] == best_price]
                    
                elif side == "under":
                    # UNDER: Higher line is better, then better odds  
                    # Sort by: 1) line (descending), 2) price (descending)
                    best_candidate = max(candidates, key=lambda x: (
                        x["line"] if x["line"] is not None else float('-inf'),  # Higher line first
                        x["price"]  # Higher price (better odds) second
                    ))
                    best_line = best_candidate["line"]
                    best_price = best_candidate["price"]
                    
                    # Find all books with the same best line and price
                    best_candidates = [c for c in candidates 
                                     if c["line"] == best_line and c["price"] == best_price]
                    
                else:
                    # YES/NO and other markets: just best price (highest American odds)
                    best_price = max(candidates, key=lambda x: x["price"])["price"]
                    best_candidates = [c for c in candidates if c["price"] == best_price]
                
                # Handle multiple books with same best line+price
                if len(best_candidates) == 1:
                    # Single best book
                    best_book_data = best_candidates[0].copy()
                    best_book_data["book"] = best_candidates[0]["book"]
                else:
                    # Multiple books with same best line+price - comma-separated names
                    book_names = [c["book"] for c in best_candidates]
                    best_book_data = best_candidates[0].copy()  # Use first one's data
                    best_book_data["book"] = ", ".join(sorted(book_names))
                # Ensure line is present in best block
                best_book_data["line"] = best_line if "best_line" in locals() else best_candidates[0].get("line")
                
                # Add EV and fair odds if available in metrics
                if side in metrics_result:
                    side_metrics = metrics_result[side]
                    best_book_data.update({
                        "fair_odds": side_metrics.get("fair_odds"),
                        "ev_pct": side_metrics.get("ev_pct"),
                        "value_pct": side_metrics.get("value_pct")
                    })
                
                player_data["best"][side] = best_book_data
            
            # Store the full metrics (or fallback to simple averages)
            if metrics_result:
                player_data["metrics"].update(metrics_result)
            else:
                # Fallback to simple averages for single-sided markets
                over_prices = [s["over"]["price"] for s in books.values() if "over" in s]
                under_prices = [s["under"]["price"] for s in books.values() if "under" in s]
                
                if over_prices:
                    player_data["metrics"]["avg_over"] = sum(over_prices) // len(over_prices)
                if under_prices:
                    player_data["metrics"]["avg_under"] = sum(under_prices) // len(under_prices)
                
    return {
        "updated_at": int(time.time()),
        "events": dict(events)
    }

def build_game_market_primary_key(market_odds: List[NormalizedOdds], events_info: Dict[str, Dict], scope: str = "pregame") -> Dict[str, Any]:
    """Build game-level primary key payload (no players) for a single market_code.
    Aggregates all events, computes books/best/metrics per event.
    """
    if not market_odds:
        return {}

    events: Dict[str, Any] = {}

    for odds in market_odds:
        # Only game markets (no player)
        if odds.player_id:
            continue

        ev = events.setdefault(odds.event_id, {
            "event": {},
            "books": {},
            "best": {},
            "metrics": {}
        })

        # Event info
        if not ev["event"]:
            if odds.event_id in events_info:
                info = events_info[odds.event_id]
                ev["event"] = {
                    "id": odds.event_id,
                    "home": info["home"]["abbr"],
                    "away": info["away"]["abbr"],
                    "start": info["start"],
                    "live": info["live"],
                }
            else:
                ev["event"] = {"id": odds.event_id, "start": odds.last_update}

        # Books by side (prefer main=true; do not let non-main overwrite a main entry)
        if odds.book not in ev["books"]:
            ev["books"][odds.book] = {}
        side_key = (odds.side or "total").lower()
        existing = ev["books"][odds.book].get(side_key)
        if existing is None:
            # First seen
            ev["books"][odds.book][side_key] = {
                "price": odds.price,
                "line": odds.line,
                "links": {"desktop": odds.desktop_link, "mobile": odds.mobile_link},
                "_is_main": bool(odds.is_main),
            }
        else:
            existing_is_main = bool(existing.get("_is_main"))
            incoming_is_main = bool(odds.is_main)
            # If we already have a main line, do not overwrite with non-main
            if existing_is_main and not incoming_is_main:
                pass
            # If incoming is main and existing is not, replace
            elif incoming_is_main and not existing_is_main:
                ev["books"][odds.book][side_key] = {
                    "price": odds.price,
                    "line": odds.line,
                    "links": {"desktop": odds.desktop_link, "mobile": odds.mobile_link},
                    "_is_main": True,
                }
            else:
                # Both non-main or both main: keep the first seen; optionally could pick closer to consensus later
                pass

    # Compute metrics and best per event
    for ev in events.values():
        books = ev["books"]
        sides: Set[str] = set()
        for b in books.values():
            sides.update([k for k in b.keys()])

        # Metrics for common two-sided cases
        if "over" in sides and "under" in sides:
            ev["metrics"] = compute_side_metrics(books, "over", "under")
        elif "home" in sides and "away" in sides:
            ev["metrics"] = compute_side_metrics(books, "home", "away")
        elif "yes" in sides and "no" in sides:
            ev["metrics"] = compute_side_metrics(books, "yes", "no")

        # Determine best per side (line-aware with main priority)
        best: Dict[str, Any] = {}
        for side in sides:
            # Collect candidates
            cands = []
            for book, sb in books.items():
                if side in sb and isinstance(sb[side].get("price"), int):
                    cands.append({
                        "book": book,
                        "price": sb[side]["price"],
                        "line": sb[side].get("line"),
                        "links": sb[side].get("links", {}),
                        "is_main": bool(sb[side].get("_is_main")),
                    })
            best_candidate = pick_best_candidate(cands, side)
            if not best_candidate:
                continue
            best[side] = best_candidate

            # Add metrics if available
            if side in ev.get("metrics", {}):
                best[side].update({
                    "fair_odds": ev["metrics"][side].get("fair_odds"),
                    "ev_pct": ev["metrics"][side].get("ev_pct"),
                    "value_pct": ev["metrics"][side].get("value_pct"),
                })

        ev["best"] = best

    return {"updated_at": int(time.time()), "events": events}

def store_game_market_keys(ing: BaseIngestor, market_code_to_odds: Dict[str, List[NormalizedOdds]], events_info: Dict[str, Dict], scope: str = "pregame") -> None:
    """Store game-level primary keys for each market_code.
    Key pattern: odds:{sport}:props:{market_code}:game:primary:{scope}
    """
    with ing.pipeline() as pipe:
        for market_code, odds_list in market_code_to_odds.items():
            payload = build_game_market_primary_key(odds_list, events_info, scope)
            if not payload or not payload.get("events"):
                continue
            key = f"odds:{SPORT_CODE}:props:{market_code}:game:primary:{scope}"
            ttl = 90 if scope == "live" else 1800
            pipe.setex(key, ttl, json.dumps(payload, separators=(",", ":")))
            logger.debug(f"Stored game market key: {key}")
        pipe.execute()

def build_event_key(event_odds: List[NormalizedOdds], event_id: str, events_info: Dict[str, Dict], scope: str = "pregame") -> Dict[str, Any]:
    """Build event-level key payload for game views and tools."""
    if not event_odds:
        return {}
        
    # Group by market type
    markets = {}
    event_info = {}
    
    for odds in event_odds:
        if odds.event_id != event_id:
            continue
            
        # Extract event info from events_info if available
        if not event_info:
            if event_id in events_info:
                info = events_info[event_id]
                event_info = {
                    "id": event_id,
                    "home": info["home"]["abbr"],
                    "away": info["away"]["abbr"], 
                    "start": info["start"],
                    "live": info["live"]
                }
            else:
                event_info = {
                    "id": event_id,
                    "start": odds.last_update
                }
            
        market_code = odds.market_code
        
        if odds.player_id:
            # Player prop
            if f"prop:{market_code}" not in markets:
                markets[f"prop:{market_code}"] = {"players": {}}
                
            player_data = markets[f"prop:{market_code}"]["players"]
            if odds.player_id not in player_data:
                player_data[odds.player_id] = {
                    "name": odds.player_name,
                    "position": odds.position,
                    "team": odds.team_abbr,
                    "books": {},
                    "primary_line": odds.line
                }
                
            if odds.book not in player_data[odds.player_id]["books"]:
                player_data[odds.player_id]["books"][odds.book] = {}
                
            player_data[odds.player_id]["books"][odds.book][odds.side] = {
                "price": odds.price,
                "line": odds.line,
                "links": {
                    "desktop": odds.desktop_link,
                    "mobile": odds.mobile_link
                }
            }
        else:
            # Game prop
            if market_code not in markets:
                markets[market_code] = {"books": {}}
                
            if odds.book not in markets[market_code]["books"]:
                markets[market_code]["books"][odds.book] = {}
                
            markets[market_code]["books"][odds.book][odds.side] = {
                "price": odds.price,
                "line": odds.line,
                "links": {
                    "desktop": odds.desktop_link,
                    "mobile": odds.mobile_link
                }
            }
            
    return {
        "updated_at": int(time.time()),
        "event": event_info,
        "markets": markets
    }

def store_event_keys(ing: BaseIngestor, all_odds: List[NormalizedOdds], events_info: Dict[str, Dict], scope: str = "pregame"):
    """Store event-level keys for game views."""
    # Group by event
    events_odds = defaultdict(list)
    for odds in all_odds:
        events_odds[odds.event_id].append(odds)
        
    with ing.pipeline() as pipe:
        for event_id, odds_list in events_odds.items():
            event_payload = build_event_key(odds_list, event_id, events_info, scope)
            if not event_payload.get("markets"):
                continue
                
            key = f"odds:{SPORT_CODE}:event:{event_id}:{scope}"
            payload_json = json.dumps(event_payload, separators=(",", ":"))
            
            ttl = 90 if scope == "live" else 1800  # 90s for live, 30min for pregame
            pipe.setex(key, ttl, payload_json)
            logger.debug(f"Stored event key: {key}")

def store_index_keys(ing: BaseIngestor, all_odds: List[NormalizedOdds], scope: str = "pregame"):
    """Store navigation index keys."""
    if not all_odds:
        return
        
    # Collect unique values
    event_ids = set()
    markets = set()
    events_by_market = defaultdict(set)
    
    for odds in all_odds:
        event_ids.add(odds.event_id)
        markets.add(odds.market_code)
        events_by_market[odds.market_code].add(odds.event_id)
        
    with ing.pipeline() as pipe:
        ttl = 90 if scope == "live" else 300
        
        # Events index (sorted by start time - for now use current timestamp)
        events_key = f"idx:{SPORT_CODE}:events:{scope}"
        pipe.delete(events_key)
        current_ts = int(time.time())
        for event_id in event_ids:
            pipe.zadd(events_key, {event_id: current_ts})
        pipe.expire(events_key, ttl + 600)  # Slightly longer TTL (extra 10min)
        
        # Markets index (optimized: JSON instead of SADD)
        markets_key = f"idx:{SPORT_CODE}:props:markets"
        markets_json = json.dumps(list(markets))
        pipe.setex(markets_key, ttl + 600, markets_json)  # Single operation instead of 50+ SADD calls
        
        # Events by market index (optimized: JSON instead of SADD)
        for market_code, event_set in events_by_market.items():
            market_events_key = f"idx:{SPORT_CODE}:props:{market_code}:events:{scope}"
            events_json = json.dumps(list(event_set))
            pipe.setex(market_events_key, ttl + 600, events_json)  # Single operation instead of 20+ SADD calls

def store_market_keys(ing: BaseIngestor, market_data: Dict[str, List[NormalizedOdds]], events_info: Dict[str, Dict], scope: str = "pregame"):
    """Store market-level primary keys."""
    with ing.pipeline() as pipe:
        for market_code, odds_list in market_data.items():
            if not odds_list:
                continue
                
            # Build primary key payload
            primary_payload = build_market_primary_key(odds_list, events_info, scope)
            if not primary_payload.get("events"):
                continue
                
            # Store primary market key
            key = f"odds:{SPORT_CODE}:props:{market_code}:primary:{scope}"
            payload_json = json.dumps(primary_payload, separators=(",", ":"))
            
            # Set TTL based on scope
            ttl = 90 if scope == "live" else 1800  # 90s for live, 30min for pregame
            
            pipe.setex(key, ttl, payload_json)
            logger.debug(f"Stored market key: {key} ({len(payload_json)} bytes)")

def build_player_alts_payload(market_odds: List[NormalizedOdds], events_info: Dict[str, Dict], scope: str = "pregame") -> Dict[str, Any]:
    """Build per-event player alternates payload including ALL lines (including primary)."""
    events: Dict[str, Any] = {}
    for odds in market_odds:
        if not odds.player_id:
            continue
        ev = events.setdefault(odds.event_id, {"event": {}, "players": {}})
        if not ev["event"]:
            info = events_info.get(odds.event_id, {})
            ev["event"] = {
                "id": odds.event_id,
                "home": info.get("home", {}).get("abbr"),
                "away": info.get("away", {}).get("abbr"),
                "start": info.get("start"),
                "live": info.get("live", False)
            }
        players = ev["players"]
        p = players.setdefault(odds.player_id, {
            "name": odds.player_name,
            "position": odds.position,
            "team": odds.team_abbr,
            "lines": {}
        })
        line_key = "pk" if odds.line is None else str(odds.line)
        lines = p["lines"].setdefault(line_key, {})
        book_entry = lines.setdefault(odds.book, {})
        book_entry[(odds.side or "total").lower()] = {
            "price": odds.price,
            "links": {"desktop": odds.desktop_link, "mobile": odds.mobile_link}
        }
    return {"updated_at": int(time.time()), "events": events}

def store_player_alts_keys(ing: BaseIngestor, market_code_to_odds: Dict[str, List[NormalizedOdds]], events_info: Dict[str, Dict], scope: str = "pregame") -> None:
    with ing.pipeline() as pipe:
        for market_code, odds_list in market_code_to_odds.items():
            payload = build_player_alts_payload(odds_list, events_info, scope)
            if not payload or not payload.get("events"):
                continue
            for event_id in payload["events"].keys():
                key = f"odds:{SPORT_CODE}:props:{market_code}:alts:event:{event_id}:{scope}"
                # Build per-event payload slice
                ev_payload = {
                    "updated_at": payload["updated_at"],
                    "event": payload["events"][event_id]["event"],
                    "players": payload["events"][event_id]["players"],
                }
                ttl = 90 if scope == "live" else 1800
                pipe.setex(key, ttl, json.dumps(ev_payload, separators=(",", ":")))
                logger.debug(f"Stored player alts key: {key}")
        pipe.execute()


def build_ev_records_from_alts(market_code_to_odds: Dict[str, List[NormalizedOdds]], events_info: Dict[str, Dict], sport: str, scope: str, alpha: float = 1.3, ev_threshold: float = 2.0) -> List[Dict[str, Any]]:
    """Generate EV summary rows from alternates (and primary) in-memory without Redis reads."""
    ev_rows: List[Dict[str, Any]] = []
    now_ts = int(time.time())

    # Build per-event, per-player(or game), per-line cohorts similar to alts payload
    for market_code, odds_list in market_code_to_odds.items():
        # Player props
        per_event_player_line: Dict[str, Dict[str, Dict[str, Dict[str, Dict[str, Any]]]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(dict)))
        per_event_player_meta: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)
        # Game markets
        per_event_game_line: Dict[str, Dict[str, Dict[str, Dict[str, Any]]]] = defaultdict(lambda: defaultdict(dict))

        is_player_market = True  # will be detected per odds
        for o in odds_list:
            if o.player_id:
                cohort = per_event_player_line[o.event_id][o.player_id]
                line_key = "pk" if o.line is None else str(o.line)
                line_entry = cohort.setdefault(line_key, {}).setdefault(o.book, {})
                line_entry[(o.side or "total").lower()] = {
                    "price": o.price,
                    "links": {"desktop": o.desktop_link, "mobile": o.mobile_link},
                }
                # Capture player meta for enrichment
                meta = per_event_player_meta[o.event_id].setdefault(o.player_id, {})
                if o.player_name:
                    meta.setdefault("player_name", o.player_name)
                if o.team_abbr:
                    meta.setdefault("team", o.team_abbr)
                if o.position:
                    meta.setdefault("position", o.position)
            else:
                is_player_market = False
                event_bucket = per_event_game_line[o.event_id]
                line_key = "pk" if o.line is None else str(o.line)
                line_entry = event_bucket.setdefault(line_key, {}).setdefault(o.book, {})
                line_entry[(o.side or "total").lower()] = {
                    "price": o.price,
                    "links": {"desktop": o.desktop_link, "mobile": o.mobile_link},
                }

        # Evaluate EV for player props
        for event_id, players in per_event_player_line.items():
            for player_id, lines in players.items():
                for line_key, books in lines.items():
                    ev = compute_ev_for_line(books, alpha=alpha)
                    for side, data in ev.items():
                        if data.get("ev_pct") is None or data["ev_pct"] < ev_threshold:
                            continue
                        # Event meta
                        einfo = events_info.get(event_id, {})
                        home_abbr = ((einfo.get("home") or {}).get("abbr"))
                        away_abbr = ((einfo.get("away") or {}).get("abbr"))
                        start_time = einfo.get("start")
                        # Player meta
                        pmeta = per_event_player_meta.get(event_id, {}).get(player_id, {})
                        # Resolve best book links for this side
                        best_links = {}
                        try:
                            best_entry = books[data["best_book"]][side]
                            best_links = best_entry.get("links", {}) or {}
                        except Exception:
                            best_links = {}
                        ev_rows.append({
                            "id": f"{event_id}:{market_code}:{player_id}:{line_key}:{side}",
                            "sport": sport,
                            "scope": scope,
                            "event_id": event_id,
                            "market": market_code,
                            "side": side,
                            "player_id": player_id,
                            "player_name": pmeta.get("player_name"),
                            "team": pmeta.get("team"),
                            "position": pmeta.get("position"),
                            "line": None if line_key == "pk" else float(line_key),
                            "ev_percentage": data["ev_pct"],
                            "best_book": data["best_book"],
                            "best_odds": data["best_odds"],
                            "fair_odds": data["fair_odds"],
                            "links": {"desktop": best_links.get("desktop"), "mobile": best_links.get("mobile")},
                            "timestamp": now_ts,
                            "market_key": f"odds:{sport}:props:{market_code}:alts:event:{event_id}:{scope}",
                            "home": home_abbr,
                            "away": away_abbr,
                            "start": start_time,
                        })

        # Evaluate EV for game markets
        for event_id, lines in per_event_game_line.items():
            for line_key, books in lines.items():
                ev = compute_ev_for_line(books, alpha=alpha)
                for side, data in ev.items():
                    if data.get("ev_pct") is None or data["ev_pct"] < ev_threshold:
                        continue
                    einfo = events_info.get(event_id, {})
                    home_abbr = ((einfo.get("home") or {}).get("abbr"))
                    away_abbr = ((einfo.get("away") or {}).get("abbr"))
                    start_time = einfo.get("start")
                    # Resolve best book links for this side
                    best_links = {}
                    try:
                        best_entry = books[data["best_book"]][side]
                        best_links = best_entry.get("links", {}) or {}
                    except Exception:
                        best_links = {}
                    ev_rows.append({
                        "id": f"{event_id}:{market_code}:{line_key}:{side}",
                        "sport": sport,
                        "scope": scope,
                        "event_id": event_id,
                        "market": market_code,
                        "side": side,
                        "line": None if line_key == "pk" else float(line_key),
                        "ev_percentage": data["ev_pct"],
                        "best_book": data["best_book"],
                        "best_odds": data["best_odds"],
                        "fair_odds": data["fair_odds"],
                        "links": {"desktop": best_links.get("desktop"), "mobile": best_links.get("mobile")},
                        "timestamp": now_ts,
                        "market_key": f"odds:{sport}:props:{market_code}:game:alts:event:{event_id}:{scope}",
                        "home": home_abbr,
                        "away": away_abbr,
                        "start": start_time,
                    })

    # Deduplicate by id keeping highest EV
    best_by_id: Dict[str, Dict[str, Any]] = {}
    for row in ev_rows:
        rid = row["id"]
        if rid not in best_by_id or row["ev_percentage"] > best_by_id[rid]["ev_percentage"]:
            best_by_id[rid] = row
    # Sort and cap
    out = sorted(best_by_id.values(), key=lambda r: r["ev_percentage"], reverse=True)[:200]
    return out


def build_game_alts_payload(market_odds: List[NormalizedOdds], events_info: Dict[str, Dict], scope: str = "pregame") -> Dict[str, Any]:
    """Build per-event game alternates payload including all lines (primary + alts)."""

    events: Dict[str, Any] = {}
    for odds in market_odds:
        if odds.player_id:
            continue

        ev = events.setdefault(odds.event_id, {"event": {}, "lines": {}})
        if not ev["event"]:
            info = events_info.get(odds.event_id, {})
            ev["event"] = {
                "id": odds.event_id,
                "home": info.get("home", {}).get("abbr"),
                "away": info.get("away", {}).get("abbr"),
                "start": info.get("start"),
                "live": info.get("live", False),
            }

        line_key = "pk" if odds.line is None else str(odds.line)
        line_entry = ev["lines"].setdefault(line_key, {"line": odds.line, "books": {}})
        book_entry = line_entry["books"].setdefault(odds.book, {})
        side_key = (odds.side or "total").lower()
        book_entry[side_key] = {
            "price": odds.price,
            "links": {"desktop": odds.desktop_link, "mobile": odds.mobile_link},
            "_is_main": bool(odds.is_main),
        }

    return {"updated_at": int(time.time()), "events": events}


def store_game_alts_keys(ing: BaseIngestor, market_code_to_odds: Dict[str, List[NormalizedOdds]], events_info: Dict[str, Dict], scope: str = "pregame") -> None:
    with ing.pipeline() as pipe:
        for market_code, odds_list in market_code_to_odds.items():
            payload = build_game_alts_payload(odds_list, events_info, scope)
            if not payload or not payload.get("events"):
                continue

            for event_id, event_payload in payload["events"].items():
                if not event_payload.get("lines"):
                    continue
                key = f"odds:{SPORT_CODE}:props:{market_code}:game:alts:event:{event_id}:{scope}"
                ev_payload = {
                    "updated_at": payload["updated_at"],
                    "event": event_payload["event"],
                    "lines": event_payload["lines"],
                }
                ttl = 90 if scope == "live" else 1800
                pipe.setex(key, ttl, json.dumps(ev_payload, separators=(",", ":")))
                logger.debug(f"Stored game alts key: {key}")
        pipe.execute()
def run_ingestion():
    """Main ingestion loop - fetch all sportsbooks and merge data."""
    logger.info("Starting OddsBlaze NFL ingestion")
        
    # Initialize ingestor
    ing = BaseIngestor("nfl", "nfl", ttl_sec=1800)  # 30 minutes
    
    all_normalized = []
    all_events_info = {}
    successful_books = []
    
    # Fetch from each sportsbook
    for book in SPORTSBOOKS:
        logger.info(f"Fetching odds from {book}")
        data = fetch_sportsbook_odds(book)
        
        if data:
            normalized, events_info = normalize_sportsbook_data(data)
            all_normalized.extend(normalized)
            all_events_info.update(events_info)  # Merge event info from all books
            successful_books.append(book)
            logger.info(f"Processed {book}: {len(normalized)} odds")
        else:
            logger.warning(f"Failed to fetch odds from {book}")
            
        # Small delay between books to be respectful
        time.sleep(0.5)
        
    if not all_normalized:
        logger.warning("No odds data collected from any sportsbook - running cleanup sweep")
    
    logger.info(f"Total normalized odds: {len(all_normalized)} from {len(successful_books)} books")
    
    # Group by market (optional; kept for metrics/logging)
    market_groups = group_odds_by_market(all_normalized)
    logger.info(f"Markets found: {list(market_groups.keys())}")
    
    # New props upsert path (rows, quotes, indexes, primaries) + live sweep
    try:
        rc = get_redis_client()
        upsert_props(rc, all_normalized, all_events_info)
        # Optional live sweep as a safety
        sweep_live_set(rc, max_age_hours=6)
    except Exception as e:
        logger.error(f"Props upsert/sweep failed: {e}")
    
    # Statistics
    unique_events = len(set(odds.event_id for odds in all_normalized))
    unique_players = len(set(odds.player_id for odds in all_normalized if odds.player_id))
    
    logger.info(f"Ingestion completed: {len(market_groups)} markets, {unique_events} events, {unique_players} players")

def main():
    """Entry point with argument parsing."""
    parser = argparse.ArgumentParser(description="OddsBlaze NFL Odds Ingestor")
    parser.add_argument("--test", action="store_true", help="Test mode - single run")
    args = parser.parse_args()
    
    if args.test:
        logger.info("Running in test mode")
        run_ingestion()
    else:
        # Production mode - would be called by cron every minute
        run_ingestion()

if __name__ == "__main__":
    main()