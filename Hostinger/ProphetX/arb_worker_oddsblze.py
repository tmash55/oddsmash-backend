#!/usr/bin/env python3
"""
OddsBlaze Arbitrage Worker
Fetches pre-calculated arbitrage opportunities from OddsBlaze API

Features:
- Efficient diff-based updates (only writes changed arbs)
- Support for bet limits (max bet amounts from sportsbooks)
- Live vs pregame separation
- Pub/Sub notifications for real-time updates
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
import hashlib
import re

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

# Output Config (new keyspace design)
ARBS_VERSION_KEY = "arbs:v"                  # INT version (bump on change)
ARBS_ROWS_KEY = "arbs:rows"                  # HASH field=arb_id, value=compact JSON
ARBS_CS_KEY = "arbs:cs"                      # HASH field=arb_id, value=checksum of core fields
ARBS_SORT_ROI_KEY = "arbs:sort:roi"          # ZSET score=roi_bps, member=arb_id
ARBS_SEEN_KEY = "arbs:seen"                  # SET of current arb_ids (for diff/deletes)
ARBS_IDX_EID_KEY = "arbs:idx:eid"            # HASH arb_id -> event_id (for fast cleanup)
ARBS_IDX_LEGS_KEY = "arbs:idx:legs"          # HASH arb_id -> "overId|underId" (cleanup leg reverse)
ARBS_PUB_CH = "pub:arbs"                      # Pub/Sub channel for FE notifications

# Mode-specific ROI indexes and live membership
ARBS_SORT_ROI_LIVE = "arbs:sort:roi:live"     # ZSET score=roi_bps, member=arb_id
ARBS_SORT_ROI_PREGAME = "arbs:sort:roi:pregame"
ARBS_IS_LIVE = "arbs:is_live"                 # SET of live arb_ids

# Optional helpers
# arbs:by_event:{event_id} -> SET of arb_ids
# arbs:leg:{vendor_leg_id} -> HASH { arb_id, side }

MIN_ARB_PCT = 0.5  # minimum % to track (percent units)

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

# ---------------- New helpers: normalization, IDs, checksums ----------------

def norm_book(s: str) -> str:
    return re.sub(r"[\s\-_]+", "", (s or "").lower())

def norm_market(s: str) -> str:
    return re.sub(r"\s+", "_", (s or "").strip().lower())

def to_int_odds(x: Any) -> int:
    s = str(x).strip().upper()
    if s in ("EV", "EVEN", "PK", "PICK"):
        return 100
    try:
        return int(s.replace("+", ""))
    except Exception:
        return 0


def extract_max_bet(leg: Dict[str, Any]) -> Optional[float]:
    """
    Extract max bet limit from leg data.
    
    OddsBlaze format:
    "limits": {
        "max": 164.19
    }
    
    Returns None if no limit specified.
    """
    limits = leg.get("limits")
    if not limits or not isinstance(limits, dict):
        return None
    
    max_bet = limits.get("max")
    if max_bet is None:
        return None
    
    try:
        return float(max_bet)
    except (ValueError, TypeError):
        return None


def leg_sig(book_id: str, market: str, event_id: str, sel_name: str, side: str, line: Any) -> str:
    return f"{norm_book(book_id)}|{norm_market(market)}|{event_id}|{(sel_name or '').strip()}|{(side or '').lower()}|{line}"

def arb_id_from_legs(event_id: str, market: str, legs: List[Dict[str, Any]]) -> str:
    sigs: List[str] = []
    for leg in legs:
        sportsbook = leg.get("sportsbook", {}) or {}
        selection = leg.get("selection", {}) or {}
        sigs.append(leg_sig(
            sportsbook.get("id", ""),
            market,
            event_id,
            selection.get("name", ""),
            selection.get("side", ""),
            selection.get("line"),
        ))
    sigs.sort()
    raw = "||".join(sigs)
    return hashlib.sha1(raw.encode()).hexdigest()

def _parse_live_flag(raw: Any) -> bool:
    if raw is None:
        return False
    if isinstance(raw, bool):
        return raw
    s = str(raw).strip().lower()
    if s in ("1", "true", "yes", "y", "live", "inplay", "in-play"):
        return True
    if s in ("0", "false", "no", "n", "pre", "pregame", "pre-game"):
        return False
    try:
        return bool(int(s))
    except Exception:
        return False

def _vendor_is_live(v: Dict[str, Any]) -> bool:
    ev = (v.get("event") or {})
    for key in ("live", "is_live", "inplay"):
        if key in ev:
            return _parse_live_flag(ev.get(key))
    # Top-level fallbacks some vendors use
    for key in ("live", "is_live", "inplay"):
        if key in v:
            return _parse_live_flag(v.get(key))
    # Status-style fields
    s = str((ev.get("status") or v.get("status") or v.get("state") or "")).strip().lower()
    if s in ("live", "inplay", "in-play"):
        return True
    if s in ("pre", "pregame", "pre-game"):
        return False
    return False

def checksum(row: Dict[str, Any]) -> str:
    """
    Generate checksum for detecting changes.
    Includes limits in checksum so we detect when max bet changes.
    """
    live_bit = 1 if ((row.get("ev") or {}).get("live")) else 0
    o_max = (row.get("o") or {}).get("max") or ""
    u_max = (row.get("u") or {}).get("max") or ""
    core = f"{row.get('roi_bps',0)}|{(row.get('o') or {}).get('od')}|{(row.get('u') or {}).get('od')}|{live_bit}|{row.get('ln')}|{o_max}|{u_max}"
    return hashlib.sha1(core.encode()).hexdigest()

def _pick_legs(v: Dict[str, Any]) -> Dict[str, Any]:
    odds = (v.get("odds") or [])
    sel_side = lambda l: (l.get("selection", {}).get("side", "").lower())
    # Prefer Over/Under
    over_leg = next((l for l in odds if sel_side(l) == "over"), None)
    under_leg = next((l for l in odds if sel_side(l) == "under"), None)
    if over_leg and under_leg:
        return {"over": over_leg, "under": under_leg, "legs": odds}
    # Then Yes/No
    yes_leg = next((l for l in odds if sel_side(l) == "yes"), None)
    no_leg = next((l for l in odds if sel_side(l) == "no"), None)
    if yes_leg and no_leg:
        return {"over": yes_leg, "under": no_leg, "legs": odds}
    # Then Home/Away
    home_leg = next((l for l in odds if sel_side(l) == "home"), None)
    away_leg = next((l for l in odds if sel_side(l) == "away"), None)
    if home_leg and away_leg:
        return {"over": home_leg, "under": away_leg, "legs": odds}
    # Infer Home/Away by team names/abbreviations when side labels are missing (e.g., moneylines)
    try:
        ev = (v.get("event") or {})
        teams = (ev.get("teams") or {})
        home = (teams.get("home") or {})
        away = (teams.get("away") or {})
        home_name = (home.get("name") or "").lower()
        away_name = (away.get("name") or "").lower()
        home_abbr = (home.get("abbreviation") or "").lower()
        away_abbr = (away.get("abbreviation") or "").lower()
        def is_home_sel(o: Dict[str, Any]) -> bool:
            nm = (o.get("selection", {}).get("name") or o.get("name") or "").lower()
            return (nm == home_name) or (home_abbr and home_abbr in nm) or (home_name and home_name in nm)
        def is_away_sel(o: Dict[str, Any]) -> bool:
            nm = (o.get("selection", {}).get("name") or o.get("name") or "").lower()
            return (nm == away_name) or (away_abbr and away_abbr in nm) or (away_name and away_name in nm)
        inferred_home = next((o for o in odds if is_home_sel(o)), None)
        inferred_away = next((o for o in odds if is_away_sel(o)), None)
        if inferred_home and inferred_away:
            return {"over": inferred_home, "under": inferred_away, "legs": odds}
    except Exception:
        pass
    # If we cannot determine two opposing sides, return Nones so caller can skip
    return {"over": None, "under": None, "legs": odds}

def compact_row(v: Dict[str, Any]) -> Dict[str, Any]:
    """
    Build a compact row for storage in Redis.
    
    Now includes limits.max for each leg when available.
    """
    ev = v.get("event", {})
    teams = ev.get("teams", {})
    pick = _pick_legs(v)
    over_leg = pick["over"]
    under_leg = pick["under"]
    # Defensive: if over/under missing, raise to skip
    if not over_leg or not under_leg:
        raise ValueError("Missing over/under legs")

    # Extract league data with defensive handling
    league_data = v.get("league", {}) or {}
    league_id = league_data.get("id", "").lower() if league_data.get("id") else "unknown"
    league_name = league_data.get("name", "") if league_data.get("name") else "Unknown"
    league_sport = league_data.get("sport", "") if league_data.get("sport") else ""
    
    # Fallback: infer league from market or event if missing
    if league_id == "unknown" or not league_sport:
        market_name = v.get("market", "").lower()
        # Infer sport from market keywords
        if any(kw in market_name for kw in ["passing", "rushing", "receiving", "touchdown"]):
            if not league_sport:
                league_sport = "Football"
            if league_id == "unknown":
                league_id = "nfl"  # default to NFL for football props
        elif any(kw in market_name for kw in ["hits", "strikeouts", "home runs", "rbi"]):
            if not league_sport:
                league_sport = "Baseball"
            if league_id == "unknown":
                league_id = "mlb"
        elif any(kw in market_name for kw in ["points", "rebounds", "assists", "threes"]):
            if not league_sport:
                league_sport = "Basketball"
            if league_id == "unknown":
                league_id = "wnba"

    # Extract max bet limits for each leg
    over_max = extract_max_bet(over_leg)
    under_max = extract_max_bet(under_leg)

    row = {
        "eid": ev.get("id"),
        "mkt": norm_market(v.get("market", "")),
        "ln": (over_leg.get("selection", {}) or {}).get("line"),
        # Vendor pct assumed in percent units; convert to basis points (bps)
        "roi_bps": int(round((v.get("pct", 0.0)) * 100)),
        "ev": {
            "dt": ev.get("date"),
            "live": _vendor_is_live(v),
            "home": {
                "abbr": (teams.get("home", {}) or {}).get("abbreviation"),
                "name": (teams.get("home", {}) or {}).get("name"),
            },
            "away": {
                "abbr": (teams.get("away", {}) or {}).get("abbreviation"),
                "name": (teams.get("away", {}) or {}).get("name"),
            },
        },
        "lg": {
            "id": league_id,
            "name": league_name,
            "sport": league_sport,
        },
        "o": {
            "bk": (over_leg.get("sportsbook", {}) or {}).get("id", "").lower(),
            "name": over_leg.get("name"),
            "od": to_int_odds(over_leg.get("price")),
            "id": over_leg.get("id"),
            "u": ((over_leg.get("links", {}) or {}).get("desktop")),
            "m": ((over_leg.get("links", {}) or {}).get("mobile")),
            # NEW: Max bet limit for this leg
            "max": over_max,
        },
        "u": {
            "bk": (under_leg.get("sportsbook", {}) or {}).get("id", "").lower(),
            "name": under_leg.get("name"),
            "od": to_int_odds(under_leg.get("price")),
            "id": under_leg.get("id"),
            "u": ((under_leg.get("links", {}) or {}).get("desktop")),
            "m": ((under_leg.get("links", {}) or {}).get("mobile")),
            # NEW: Max bet limit for this leg
            "max": under_max,
        },
        "ts": int(datetime.fromisoformat(
            (v.get("updated", "") or "").replace('Z','+00:00')
        ).timestamp()*1000) if v.get("updated") else int(datetime.utcnow().timestamp()*1000)
    }
    
    # Calculate effective max bet (minimum of both legs, if both have limits)
    # This is the actual max you can bet on this arb
    if over_max is not None and under_max is not None:
        row["max_bet"] = min(over_max, under_max)
    elif over_max is not None:
        row["max_bet"] = over_max
    elif under_max is not None:
        row["max_bet"] = under_max
    else:
        row["max_bet"] = None
    
    return row

def _collect_new_rows(vendor_arbs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Build new snapshot maps from vendor arbs."""
    new_ids: set = set()
    rows_json: Dict[str, str] = {}
    rows_obj: Dict[str, Dict[str, Any]] = {}
    checksums: Dict[str, str] = {}
    scores: Dict[str, int] = {}
    event_ids: Dict[str, str] = {}
    legs_map: Dict[str, str] = {}  # "overId|underId"
    
    # instrumentation
    total = 0
    below_threshold = 0
    missing_pair = 0
    exceptions = 0
    with_limits = 0

    for v in vendor_arbs:
        try:
            total += 1
            pct = v.get("pct", 0.0)
            # unit-agnostic threshold: accept if either units or fraction meets threshold
            if not (pct >= MIN_ARB_PCT or (pct * 100) >= MIN_ARB_PCT):
                below_threshold += 1
                continue
            odds = (v.get("odds") or [])
            if len(odds) < 2:
                continue
            row = compact_row(v)
            eid = row.get("eid")
            market = v.get("market", "")
            pick = _pick_legs(v)
            over_leg = pick["over"]
            under_leg = pick["under"]
            if not over_leg or not under_leg:
                missing_pair += 1
                continue
            arbid = arb_id_from_legs(eid, market, [over_leg, under_leg])

            # Track arbs with limits
            if row.get("max_bet") is not None:
                with_limits += 1

            row_json = json.dumps(row, separators=(',',':'))
            cs = checksum(row)
            score = int(row.get("roi_bps", 0))
            over_id = over_leg.get("id")
            under_id = under_leg.get("id")
            legs_join = f"{over_id or ''}|{under_id or ''}"

            new_ids.add(arbid)
            rows_json[arbid] = row_json
            rows_obj[arbid] = row
            checksums[arbid] = cs
            scores[arbid] = score
            event_ids[arbid] = eid
            legs_map[arbid] = legs_join
        except Exception as e:
            logger.debug(f"Skipping vendor arb due to error: {e}")
            exceptions += 1
            continue
            
    logger.info(f"Arb collect summary: total={total} kept={len(new_ids)} below_threshold={below_threshold} missing_pair={missing_pair} with_limits={with_limits} errors={exceptions}")
    return {
        "ids": new_ids,
        "rows_json": rows_json,
        "rows_obj": rows_obj,
        "checksums": checksums,
        "scores": scores,
        "event_ids": event_ids,
        "legs_map": legs_map,
    }

def _diff_and_store(redis_client, snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Compute diffs vs current Redis state and apply changes with a pipeline."""
    new_ids: set = snapshot["ids"]
    rows_json: Dict[str, str] = snapshot["rows_json"]
    rows_obj: Dict[str, Dict[str, Any]] = snapshot["rows_obj"]
    checksums: Dict[str, str] = snapshot["checksums"]
    scores: Dict[str, int] = snapshot["scores"]
    event_ids: Dict[str, str] = snapshot["event_ids"]
    legs_map: Dict[str, str] = snapshot["legs_map"]

    # Load old ids from SET; fallback to HKEYS if first run
    try:
        old_ids = set(redis_client.smembers(ARBS_SEEN_KEY) or [])
        if not old_ids:
            old_ids = set(redis_client.hkeys(ARBS_ROWS_KEY) or [])
    except Exception:
        old_ids = set()

    to_add = new_ids - old_ids
    to_remove = old_ids - new_ids
    maybe_update = new_ids & old_ids

    to_update: set = set()
    if maybe_update:
        try:
            old_cs_values = redis_client.hmget(ARBS_CS_KEY, list(maybe_update))
            cs_map = {k: v for k, v in zip(list(maybe_update), old_cs_values)}
            for aid in maybe_update:
                if (cs_map.get(aid) or "") != checksums.get(aid):
                    to_update.add(aid)
        except Exception:
            to_update = set(maybe_update)

    adds = len(to_add)
    updates = len(to_update)
    removes = len(to_remove)

    if (adds + updates + removes) == 0:
        return {"adds": 0, "updates": 0, "removes": 0, "add_ids": [], "upd_ids": [], "del_ids": []}

    # Prefetch indexes for updates and removes in batches to reduce RTTs
    upd_ids_list = list(to_update)
    rem_ids_list = list(to_remove)
    prev_eids_upd = {}
    prev_legs_upd = {}
    prev_eids_rem = {}
    prev_legs_rem = {}
    try:
        if upd_ids_list:
            prev_eids_vals = redis_client.hmget(ARBS_IDX_EID_KEY, upd_ids_list)
            prev_legs_vals = redis_client.hmget(ARBS_IDX_LEGS_KEY, upd_ids_list)
            prev_eids_upd = {k: v for k, v in zip(upd_ids_list, prev_eids_vals)}
            prev_legs_upd = {k: v for k, v in zip(upd_ids_list, prev_legs_vals)}
        if rem_ids_list:
            prev_eids_vals = redis_client.hmget(ARBS_IDX_EID_KEY, rem_ids_list)
            prev_legs_vals = redis_client.hmget(ARBS_IDX_LEGS_KEY, rem_ids_list)
            prev_eids_rem = {k: v for k, v in zip(rem_ids_list, prev_eids_vals)}
            prev_legs_rem = {k: v for k, v in zip(rem_ids_list, prev_legs_vals)}
    except Exception:
        pass

    pipe = redis_client.pipeline(transaction=False)

    # Apply adds
    for aid in to_add:
        row_json = rows_json[aid]
        row_obj = rows_obj[aid]
        pipe.hset(ARBS_ROWS_KEY, aid, row_json)
        pipe.hset(ARBS_CS_KEY, aid, checksums[aid])
        pipe.zadd(ARBS_SORT_ROI_KEY, {aid: scores[aid]})
        # Mode-specific ROI index + live membership
        is_live = bool((row_obj.get("ev") or {}).get("live"))
        z_key = ARBS_SORT_ROI_LIVE if is_live else ARBS_SORT_ROI_PREGAME
        pipe.zadd(z_key, {aid: scores[aid]})
        if is_live:
            pipe.sadd(ARBS_IS_LIVE, aid)
        else:
            pipe.srem(ARBS_IS_LIVE, aid)
        pipe.sadd(ARBS_SEEN_KEY, aid)
        # Index by event
        eid = event_ids.get(aid)
        if eid:
            pipe.sadd(f"arbs:by_event:{eid}", aid)
            pipe.hset(ARBS_IDX_EID_KEY, aid, eid)
        # Reverse lookup by vendor leg ids
        legs_join = legs_map.get(aid, "|")
        pipe.hset(ARBS_IDX_LEGS_KEY, aid, legs_join)
        over_id, under_id = legs_join.split("|", 1) if "|" in legs_join else (legs_join, "")
        if over_id:
            pipe.hset(f"arbs:leg:{over_id}", mapping={"arb_id": aid, "side": "o"})
        if under_id:
            pipe.hset(f"arbs:leg:{under_id}", mapping={"arb_id": aid, "side": "u"})

    # Apply updates
    # Prefetch live membership for updates to detect transitions
    prev_live_upd: Dict[str, bool] = {}
    if upd_ids_list:
        try:
            chk_pipe = redis_client.pipeline(transaction=False)
            for aid in upd_ids_list:
                chk_pipe.sismember(ARBS_IS_LIVE, aid)
            live_results = chk_pipe.execute()
            def _to_bool(val: Any) -> bool:
                if isinstance(val, (int, bool)):
                    return bool(val)
                s = str(val).strip()
                if s == "1":
                    return True
                if s == "0":
                    return False
                return bool(val)
            prev_live_upd = {aid: _to_bool(val) for aid, val in zip(upd_ids_list, live_results)}
        except Exception:
            prev_live_upd = {aid: False for aid in upd_ids_list}

    for aid in to_update:
        row_json = rows_json[aid]
        row_obj = rows_obj[aid]
        pipe.hset(ARBS_ROWS_KEY, aid, row_json)
        pipe.hset(ARBS_CS_KEY, aid, checksums[aid])
        pipe.zadd(ARBS_SORT_ROI_KEY, {aid: scores[aid]})
        # Handle mode-specific ROI index transitions
        prev_live = bool(prev_live_upd.get(aid, False))
        new_live = bool((row_obj.get("ev") or {}).get("live"))
        if prev_live != new_live:
            if prev_live:
                pipe.zrem(ARBS_SORT_ROI_LIVE, aid)
                pipe.zadd(ARBS_SORT_ROI_PREGAME, {aid: scores[aid]})
                pipe.srem(ARBS_IS_LIVE, aid)
            else:
                pipe.zrem(ARBS_SORT_ROI_PREGAME, aid)
                pipe.zadd(ARBS_SORT_ROI_LIVE, {aid: scores[aid]})
                pipe.sadd(ARBS_IS_LIVE, aid)
        else:
            z_key = ARBS_SORT_ROI_LIVE if new_live else ARBS_SORT_ROI_PREGAME
            pipe.zadd(z_key, {aid: scores[aid]})
        # Event index change handling
        prev_eid = prev_eids_upd.get(aid)
        new_eid = event_ids.get(aid)
        if prev_eid and new_eid and prev_eid != new_eid:
            pipe.srem(f"arbs:by_event:{prev_eid}", aid)
            pipe.sadd(f"arbs:by_event:{new_eid}", aid)
            pipe.hset(ARBS_IDX_EID_KEY, aid, new_eid)
        # Legs mapping change handling
        prev_legs = (prev_legs_upd.get(aid) or "|")
        new_legs = legs_map.get(aid, "|")
        if prev_legs != new_legs:
            prev_over, prev_under = prev_legs.split("|", 1) if "|" in prev_legs else (prev_legs, "")
            if prev_over:
                pipe.delete(f"arbs:leg:{prev_over}")
            if prev_under:
                pipe.delete(f"arbs:leg:{prev_under}")
            over_id, under_id = new_legs.split("|", 1) if "|" in new_legs else (new_legs, "")
            if over_id:
                pipe.hset(f"arbs:leg:{over_id}", mapping={"arb_id": aid, "side": "o"})
            if under_id:
                pipe.hset(f"arbs:leg:{under_id}", mapping={"arb_id": aid, "side": "u"})
            pipe.hset(ARBS_IDX_LEGS_KEY, aid, new_legs)

    # Apply removes
    for aid in to_remove:
        pipe.hdel(ARBS_ROWS_KEY, aid)
        pipe.hdel(ARBS_CS_KEY, aid)
        pipe.zrem(ARBS_SORT_ROI_KEY, aid)
        pipe.zrem(ARBS_SORT_ROI_LIVE, aid)
        pipe.zrem(ARBS_SORT_ROI_PREGAME, aid)
        pipe.srem(ARBS_IS_LIVE, aid)
        pipe.srem(ARBS_SEEN_KEY, aid)
        # Remove event index
        eid = prev_eids_rem.get(aid)
        if eid:
            pipe.srem(f"arbs:by_event:{eid}", aid)
            pipe.hdel(ARBS_IDX_EID_KEY, aid)
        # Remove leg reverse lookups
        legs_join = (prev_legs_rem.get(aid) or "|")
        over_id, under_id = legs_join.split("|", 1) if "|" in legs_join else (legs_join, "")
        if over_id:
            pipe.delete(f"arbs:leg:{over_id}")
        if under_id:
            pipe.delete(f"arbs:leg:{under_id}")
        pipe.hdel(ARBS_IDX_LEGS_KEY, aid)

    # Version bump in same batch as mutations
    pipe.incr(ARBS_VERSION_KEY)
    results = pipe.execute()

    # Extract version (last result)
    new_version = None
    try:
        new_version = int(results[-1])
    except Exception:
        new_version = None

    # Publish changed IDs (cap to avoid huge payloads)
    MAX_IDS = 500
    add_ids = list(to_add)[:MAX_IDS]
    upd_ids = list(to_update)[:MAX_IDS]
    del_ids = list(to_remove)[:MAX_IDS]
    msg_obj = {"v": new_version, "add": add_ids, "upd": upd_ids, "del": del_ids}
    try:
        pub_pipe = redis_client.pipeline(transaction=False)
        pub_pipe.publish(ARBS_PUB_CH, json.dumps(msg_obj))
        pub_pipe.execute()
    except Exception:
        pass

    return {"adds": adds, "updates": updates, "removes": removes, "add_ids": add_ids, "upd_ids": upd_ids, "del_ids": del_ids}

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
        if not arb_data or not isinstance(arb_data.get("arbs"), list):
            logger.warning("No arbitrage data received from OddsBlaze")
            return
        
        vendor_arbs: List[Dict[str, Any]] = arb_data.get("arbs", [])
        snapshot = _collect_new_rows(vendor_arbs)
        stats = _diff_and_store(redis_client, snapshot)

        logger.info(f"Arbitrage diff applied: adds={stats['adds']} updates={stats['updates']} removes={stats['removes']}")
        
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