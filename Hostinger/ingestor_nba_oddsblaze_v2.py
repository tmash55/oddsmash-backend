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

from common.base_ingestor import BaseIngestor

# --------------- Config ---------------
logger.add("/opt/oddsmash/logs/nba_oddsblaze.log", rotation="10 MB", retention="14 days")
load_dotenv("/opt/oddsmash/.env", override=False)

SPORT_CODE = "nba"
VENDOR_SPORT_KEY = "nba"

# OddsBlaze API Configuration
ODDSBLAZE_API_BASE = os.getenv("ODDSBLAZE_API_BASE", "https://api.oddsblaze.com/v2")
ODDSBLAZE_API_KEY = os.environ["ODDSBLAZE_API_KEY"]
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "15"))

# Sportsbooks to fetch (OddsBlaze format)
SPORTSBOOKS = [
    "draftkings", "fanduel", "betmgm", "caesars", "betrivers", "bally-bet", "espn", "hard-rock",
    "fanatics", "circa", "betparx", "bwin", "sports-interaction", "thescore", "fliff", "bodog",
    "bovada", "betonline", "pinnacle", "prophetx",
]

# ---------------- Market normalization ----------------
PLAYER_MARKET_KEYWORDS = {
    "player", "points", "rebounds", "assists", "threes", "three pointers", "threes made",
    "blocks", "steals", "turnovers", "pra", "points + rebounds", "points + assists", "rebounds + assists",
    "double-double", "triple-double", "first basket", "top points",
}

GAME_MARKETS = {
    "Moneyline", "Point Spread", "Total Points", "Total Points Odd/Even", "Overtime?",
    "1st Half Moneyline", "1st Half Point Spread", "1st Half Total Points",
    "2nd Half Total Points",
    "1st Quarter Moneyline", "1st Quarter Point Spread", "1st Quarter Total Points",
    "2nd Quarter Moneyline", "2nd Quarter Point Spread", "2nd Quarter Total Points",
    "3rd Quarter Moneyline", "3rd Quarter Point Spread", "3rd Quarter Total Points",
    "4th Quarter Moneyline", "4th Quarter Point Spread", "4th Quarter Total Points",
}

MARKET_NAME_MAP = {
    # Player markets (common)
    "Player Points": "player_points",
    "player-points": "player_points",
    "Player Rebounds": "player_rebounds",
    "player-rebounds": "player_rebounds",
    "Player Assists": "player_assists",
    "player-assists": "player_assists",
    "Player Points + Rebounds + Assists": "player_points_rebounds_assists",
    "player-points-rebounds-assists": "player_points_rebounds_assists",
    "Player Points + Rebounds": "player_points_rebounds",
    "player-points-rebounds": "player_points_rebounds",
    "Player Points + Assists": "player_points_assists",
    "player-points-assists": "player_points_assists",
    "Player Rebounds + Assists": "player_rebounds_assists",
    "player-rebounds-assists": "player_rebounds_assists",
    "Player Threes": "player_threes_made",
    "Player Three Pointers": "player_threes_made",
    "Player 3-Point Field Goals": "player_threes_made",
    "Player Threes Made": "player_threes_made",
    "player-threes-made": "player_threes_made",
    "Player Blocks": "player_blocks",
    "player-blocks": "player_blocks",
    "Player Steals": "player_steals",
    "player-steals": "player_steals",
    "Player Blocks + Steals": "player_blocks_steals",
    "Player Turnovers": "player_turnovers",
    "player-turnovers": "player_turnovers",
    "First Basket": "first_basket",
    "first-basket": "first_basket",
    "Player Double-Double": "player_double_double",
    "player-double-double": "player_double_double",
    "Player Triple-Double": "player_triple_double",
    "player-triple-double": "player_triple_double",
    "Top Points Scorer": "top_points_scorer",
    "top-points-scorer": "top_points_scorer",
    "1st Quarter Player Points": "1q_player_points",
    "1st-quarter-player-points": "1q_player_points",
    # Game markets
    "Moneyline": "moneyline",
    "moneyline": "moneyline",
    "Point Spread": "spread",
    "point-spread": "spread",
    "Total Points": "total",
    "total-points": "total",
    "Total Points Odd/Even": "total_points_odd_even",
    "total-points-odd-even": "total_points_odd_even",
    "Overtime?": "overtime",
    "overtime": "overtime",
    "1st Half Moneyline": "1h_moneyline",
    "1st-half-moneyline": "1h_moneyline",
    "1st Half Point Spread": "1h_spread",
    "1st-half-point-spread": "1h_spread",
    "1st Half Total Points": "1h_total",
    "1st-half-total-points": "1h_total",
    "2nd Half Total Points": "2h_total",
    "2nd-half-total-points": "2h_total",
    "1st Quarter Moneyline": "1q_moneyline",
    "1st-quarter-moneyline": "1q_moneyline",
    "1st Quarter Point Spread": "1q_spread",
    "1st-quarter-point-spread": "1q_spread",
    "1st Quarter Total Points": "1q_total",
    "1st-quarter-total-points": "1q_total",
    "2nd Quarter Moneyline": "2q_moneyline",
    "2nd-quarter-moneyline": "2q_moneyline",
    "2nd Quarter Point Spread": "2q_spread",
    "2nd-quarter-point-spread": "2q_spread",
    "2nd Quarter Total Points": "2q_total",
    "2nd-quarter-total-points": "2q_total",
    "3rd Quarter Moneyline": "3q_moneyline",
    "3rd-quarter-moneyline": "3q_moneyline",
    "3rd Quarter Point Spread": "3q_spread",
    "3rd-quarter-point-spread": "3q_spread",
    "3rd Quarter Total Points": "3q_total",
    "3rd-quarter-total-points": "3q_total",
    "4th Quarter Moneyline": "4q_moneyline",
    "4th-quarter-moneyline": "4q_moneyline",
    "4th Quarter Point Spread": "4q_spread",
    "4th-quarter-point-spread": "4q_spread",
    "4th Quarter Total Points": "4q_total",
    "4th-quarter-total-points": "4q_total",
}

# ---------------- Props/EV storage (Redis) ----------------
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

PFX = f"props:{SPORT_CODE}:"
PROPS_VERSION_KEY = f"{PFX}v"
PROPS_ROWS_PRIM = f"{PFX}rows:prim"
PROPS_ROWS_ALT_PREFIX = f"{PFX}rows:alt:"
PROPS_CS_PRIM = f"{PFX}cs:prim"
PROPS_CS_ALT_PREFIX = f"{PFX}cs:alt:"
PROPS_BY_EVENT_PREFIX = f"{PFX}by_event:"
PROPS_BY_ENTITY_PREFIX = f"{PFX}by_entity:"
PROPS_BY_EVENT_MKT_PREFIX = f"{PFX}by_event_mkt:"
PROPS_BY_EVENT_MKT_PREGAME_PREFIX = f"{PFX}by_event_mkt:pregame:"
PROPS_BY_EVENT_MKT_LIVE_PREFIX = f"{PFX}by_event_mkt:live:"
PROPS_ALT_IDX_PREFIX = f"{PFX}alt_idx:"
PROPS_IS_LIVE = f"{PFX}is_live"
PROPS_IDX_EID = f"{PFX}idx:eid"
PROPS_IDX_ENT = f"{PFX}idx:ent"
PROPS_IDX_MKT = f"{PFX}idx:mkt"
PROPS_SEEN = f"{PFX}seen"
PROPS_SORT_PRE_FMT = f"{PFX}sort:roi:pregame" + ":{mkt}"
PROPS_SORT_LIVE_FMT = f"{PFX}sort:roi:live" + ":{mkt}"
PROPS_PUB = f"pub:props:{SPORT_CODE}"

# Frontend ladder keys
PROPS_PLAYERS_MKT_FMT = f"{PFX}players:mkt" + ":{mkt}"  # SET of player entities per market
PROPS_SIDS_ENT_MKT_FMT = f"{PFX}sids:ent" + ":{ent}:mkt:{mkt}"  # SET of SIDs for each (entity, market) pair
PROPS_PLAYER_INFO_FMT = f"{PFX}player" + ":{ent}"  # HASH with player card info (name, team, position)
PROPS_PRIMARY_CURRENT = f"{PFX}primary_current"    # HASH mapping {eid}|{ent}|{mkt} to current primary SID
PROPS_SID2PRIMARY = f"{PFX}sid2primary"             # HASH mapping any SID to its primary SID
PROPS_MKTS = f"{PFX}mkts"                           # SET of all active markets

# NOTE: EV computation is now handled by dedicated ev_worker_nba.py
# All ev:nba:* keys are written by the worker, not this ingestor

def _norm_book_id(book: str) -> str:
    raw = (book or "").strip().lower()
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
    return re.sub(r"[\s\-_]+", "", raw)

def _side_to_ou(side: str) -> Optional[str]:
    s = (side or "").lower()
    if s in ("over", "yes"):
        return "o"
    if s in ("under", "no"):
        return "u"
    if s == "home":
        return "o"
    if s == "away":
        return "u"
    return None

def _norm_team_abbr(abbr: str) -> str:
    a = (abbr or "").upper()
    aliases = {
        "BCE": "BOS",
    }
    return aliases.get(a, a)

def coerce_live(vendor_live: bool, start_iso: str) -> bool:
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

@dataclass
class NormalizedOdds:
    event_id: str
    market: str
    market_code: str
    player_id: Optional[str]
    player_name: Optional[str]
    side: str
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

def build_session() -> requests.Session:
    s = requests.Session()
    retry_strategy = Retry(total=3, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])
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

def normalize_market_name(market_name: str) -> str:
    if market_name in MARKET_NAME_MAP:
        return MARKET_NAME_MAP[market_name]
    slug = market_name.lower().replace("+", " and ")
    slug = re.sub(r"[^a-z0-9]+", "_", slug)
    slug = re.sub(r"_+", "_", slug).strip("_")
    return slug

def is_player_prop(market_name: str, odds_item: Dict[str, Any]) -> bool:
    market_lower = market_name.lower()
    if any(keyword in market_lower for keyword in PLAYER_MARKET_KEYWORDS):
        return True
    if odds_item.get("player") and odds_item["player"].get("id"):
        return True
    if market_name in GAME_MARKETS:
        return False
    return False

def parse_odds_side(
    odds_item: Dict[str, Any],
    market_code: str,
    home_abbr: str,
    home_name: str,
    away_abbr: str,
    away_name: str,
) -> Tuple[str, Optional[float]]:
    selection = odds_item.get("selection", {})
    raw_side = (selection.get("side") or "").lower()
    line = selection.get("line")
    if raw_side in ("over", "under"):
        return raw_side, line
    if raw_side in ("yes", "no"):
        return raw_side, None
    if raw_side in ("home", "away"):
        return raw_side, line
    name_lower = (selection.get("name") or odds_item.get("name") or "").lower()
    home_abbr_l = (home_abbr or "").lower(); away_abbr_l = (away_abbr or "").lower()
    home_name_l = (home_name or "").lower(); away_name_l = (away_name or "").lower()
    if market_code in ("spread", "moneyline") or market_code.endswith("_spread"):
        if home_name_l and home_name_l in name_lower:
            return "home", line
        if away_name_l and away_name_l in name_lower:
            return "away", line
        if home_abbr_l and home_abbr_l in name_lower:
            return "home", line
        if away_abbr_l and away_abbr_l in name_lower:
            return "away", line
        return "unknown", line
    # Player-pick markets (no over/under): treat as a positive selection
    if market_code in ("first_basket", "top_points_scorer"):
        return "yes", None
    if "over" in name_lower:
        return "over", line
    if "under" in name_lower:
        return "under", line
    if "yes" in name_lower or "to score" in name_lower:
        return "yes", None
    if "no" in name_lower:
        return "no", None
    return "unknown", line

def fetch_sportsbook_odds(sportsbook: str) -> Optional[Dict[str, Any]]:
    url = f"{ODDSBLAZE_API_BASE}/odds/{sportsbook}/{VENDOR_SPORT_KEY}.json"
    params = {"key": ODDSBLAZE_API_KEY}
    try:
        resp = SESSION.get(url, params=params, timeout=HTTP_TIMEOUT)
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
    if not data or "events" not in data:
        return [], {}
    sportsbook = data.get("sportsbook", {})
    book_id = sportsbook.get("id", "unknown")
    updated_at = data.get("updated", "")
    normalized: List[NormalizedOdds] = []
    events_info: Dict[str, Dict] = {}
    for event in data.get("events", []):
        event_id = event.get("id")
        raw_live = bool(event.get("live", False))
        teams = event.get("teams", {})
        home_team = teams.get("home", {})
        away_team = teams.get("away", {})
        home_abbr = _norm_team_abbr(home_team.get("abbreviation") or "")
        away_abbr = _norm_team_abbr(away_team.get("abbreviation") or "")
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
            "home": {"id": home_team.get("id", ""), "name": home_team.get("name", ""), "abbr": home_abbr},
            "away": {"id": away_team.get("id", ""), "name": away_team.get("name", ""), "abbr": away_abbr},
            "start": start_iso,
            "live": is_live,
        }
        for odds_item in event.get("odds", []):
            market_name = odds_item.get("market", "")
            if not market_name:
                continue
            market_code = normalize_market_name(market_name)
            is_player = is_player_prop(market_name, odds_item)
            is_main = bool(odds_item.get("main", False))
            # For spreads (including quarter/half spreads), only keep selections explicitly marked main=true
            if (market_code == "spread" or market_code.endswith("_spread")) and not is_main:
                continue
            side, line = parse_odds_side(
                odds_item, market_code, home_abbr, home_team.get("name", ""), away_abbr, away_team.get("name", "")
            )
            if side == "unknown":
                continue
            price_str = odds_item.get("price", "")
            if not price_str:
                continue
            try:
                clean_price = price_str.strip()
                if clean_price.startswith(("+", "-")) or clean_price.isdigit():
                    price = int(clean_price)
                else:
                    logger.debug(f"Invalid price format: {price_str}")
                    continue
            except (ValueError, TypeError):
                logger.debug(f"Failed to parse price: {price_str}")
                continue
            if price == 0:
                continue
            # Player info (use vendor IDs; no external cache)
            player_id = None
            player_name = None
            position = None
            team_abbr = None
            if is_player:
                player_data = odds_item.get("player", {})
                player_name = player_data.get("name", "")
                position = player_data.get("position", "")
                tdata = player_data.get("team", {})
                team_abbr = _norm_team_abbr(tdata.get("abbreviation") or "")
                raw_pid = player_data.get("id")
                if raw_pid:
                    player_id = raw_pid
                elif player_name:
                    safe = re.sub(r"[^a-z0-9]+", "_", player_name.lower()).strip("_")
                    team_part = (team_abbr or "").lower()
                    player_id = f"ob_{safe}_{team_part}" if team_part else f"ob_{safe}"
                else:
                    continue
            links = odds_item.get("links", {})
            desktop_link = links.get("desktop")
            mobile_link = links.get("mobile")
            sgp_id = odds_item.get("sgp")
            normalized.append(NormalizedOdds(
                event_id=event_id, market=market_name, market_code=market_code,
                player_id=player_id, player_name=player_name, side=side, line=line, price=price,
                book=book_id, desktop_link=desktop_link, mobile_link=mobile_link, sgp_id=sgp_id,
                is_main=is_main, last_update=updated_at, position=position, team_abbr=team_abbr
            ))
    return normalized, events_info

# ---------------- Upsert props + EV (mirror NCAAF/NHL new) ----------------

def sweep_live_set(r, max_age_hours: int = 6):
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

def am_to_dec(o: float) -> float:
    return (1 + o/100.0) if o > 0 else (1 + 100.0/abs(o))

def dec_to_am(d: float) -> int:
    if d <= 1:
        return 0
    return round(100 * (d - 1)) if d >= 2 else round(-100 / (d - 1))

def upsert_props(redis_client, normalized: List["NormalizedOdds"], events_info: Dict[str, Dict]) -> None:
    start_time = time.time()
    now_ms = int(time.time() * 1000)
    entity_map: Dict[tuple, Dict[str, Any]] = {}
    new_seen: set = set()
    new_mkts: set = set()
    del_sids: Set[str] = set()
    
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
        ent = f"pid:{o.player_id}" if o.player_id else "game"
        mkt = o.market_code
        ln = float(o.line) if o.line is not None else 0.0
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
            "lines": {},
            "players": {
                "name": o.player_name,
                "team": o.team_abbr,
                "position": o.position,
            } if o.player_id else {},
        })
        books_by_ln = bucket["lines"].setdefault(ln, {"books": {}})["books"]
        bk = _norm_book_id(o.book)
        book_entry = books_by_ln.setdefault(bk, {})
        side_key = "over" if side_ou == "o" else "under"
        incoming = {"price": int(o.price), "u": o.desktop_link or ""}
        if side_key not in book_entry:
            book_entry[side_key] = incoming
            book_entry[f"_{side_key}_is_main"] = bool(o.is_main)
        else:
            if bool(o.is_main) and not book_entry.get(f"_{side_key}_is_main"):
                book_entry[side_key] = incoming
                book_entry[f"_{side_key}_is_main"] = True

    def compute_best_avg(books: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        best: Dict[str, Any] = {}
        avg: Dict[str, int] = {}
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
            best_over = ((entry.get("best", {}) or {}).get("over", {}) or {}).get("price")
            best_under = ((entry.get("best", {}) or {}).get("under", {}) or {}).get("price")
            avg_over = ((entry.get("avg", {}) or {}) or {}).get("over")
            avg_under = ((entry.get("avg", {}) or {}) or {}).get("under")
            books = entry.get("books") or {}
            # Count how many books offer each side at this line
            cnt_over = 0
            cnt_under = 0
            for bk_data in books.values():
                if isinstance(bk_data, dict):
                    if "over" in bk_data:
                        cnt_over += 1
                    if "under" in bk_data:
                        cnt_under += 1
            # Include counts and averages so checksum changes when composition changes,
            # even if the best price remains the same (important for single-line markets).
            lns.append((ln, best_over, best_under, avg_over, avg_under, cnt_over, cnt_under))
        key = f"{family.get('primary_ln')}|{live_bit}|{tuple(lns)}"
        return hashlib.sha1(key.encode()).hexdigest()

    primary_sids_to_fetch: List[str] = []
    primary_lines_map: Dict[tuple, float] = {}
    NO_MAIN_BOOKS = {"betmgm", "espn", "caesars"}
    for (eid, ent, mkt), bucket in entity_map.items():
        is_spread = (mkt == "spread") or mkt.endswith("_spread")
        main_line_candidates: Set[float] = set()
        coverage_counts: List[tuple] = []
        closest_to_even_by_line: Dict[float, float] = {}
        for ln, ln_data in bucket["lines"].items():
            books = ln_data.get("books", {})
            coverage_counts.append((ln, len(books)))
            min_dist = float('inf')
            for bk, bk_data in books.items():
                if bk_data.get("_over_is_main") or bk_data.get("_under_is_main"):
                    main_line_candidates.add(ln)
                    if is_spread:
                        main_line_candidates.add(-ln)
                if bk in NO_MAIN_BOOKS:
                    for side_data in [bk_data.get("over", {}), bk_data.get("under", {})]:
                        if side_data and "price" in side_data:
                            price = side_data["price"]
                            min_dist = min(min_dist, abs(price - (-110)))
            if min_dist != float('inf'):
                closest_to_even_by_line[ln] = min_dist
                if is_spread and -ln in bucket["lines"]:
                    closest_to_even_by_line[-ln] = min_dist
        if main_line_candidates:
            main_with_cov = [(ln, c) for ln, c in coverage_counts if ln in main_line_candidates]
            primary_ln = max(main_with_cov, key=lambda t: t[1])[0] if main_with_cov else max(coverage_counts, key=lambda t: t[1])[0]
        elif closest_to_even_by_line:
            primary_ln = min(closest_to_even_by_line.items(), key=lambda kv: kv[1])[0]
        else:
            primary_ln = max(coverage_counts, key=lambda t: t[1])[0] if coverage_counts else 0.0
        if is_spread:
            primary_ln = abs(primary_ln)
        primary_lines_map[(eid, ent, mkt)] = primary_ln
        primary_sids_to_fetch.append(build_sid(eid, ent, mkt, primary_ln))

    prev_cs_prim_map: Dict[str, Any] = {}
    prev_cs_alt_map: Dict[str, Any] = {}
    if primary_sids_to_fetch:
        try:
            prim_vals = redis_client.hmget(PROPS_CS_PRIM, primary_sids_to_fetch)
            prev_cs_prim_map = {sid: val for sid, val in zip(primary_sids_to_fetch, prim_vals)}
            alt_pipe = redis_client.pipeline(transaction=False)
            for sid in primary_sids_to_fetch:
                alt_pipe.get(f"{PROPS_CS_ALT_PREFIX}{sid}")
            alt_results = alt_pipe.execute()
            prev_cs_alt_map = {sid: val for sid, val in zip(primary_sids_to_fetch, alt_results)}
        except Exception:
            prev_cs_prim_map, prev_cs_alt_map = {}, {}

    pipe = redis_client.pipeline(transaction=False)
    add_sids: set = set()
    upd_sids: set = set()

    for (eid, ent, mkt), bucket in entity_map.items():
        ev_meta = bucket["ev"]
        is_live = bool(ev_meta.get("live"))
        primary_ln = primary_lines_map.get((eid, ent, mkt), 0.0)
        lines_out: List[Dict[str, Any]] = []
        primary_books = None
        primary_stats = None
        for ln, ln_data in bucket["lines"].items():
            books = {bk: {k: v for k, v in data.items() if k in ("over", "under")} for bk, data in ln_data["books"].items()}
            stats = compute_best_avg(books)
            lines_out.append({"ln": ln, "books": books, "best": stats["best"], "avg": stats["avg"]})
            if ln == primary_ln:
                primary_books = books
                primary_stats = stats
        if primary_books is None:
            primary_ln_data = bucket["lines"].get(primary_ln, {})
            primary_books = {bk: {k: v for k, v in data.items() if k in ("over", "under")} for bk, data in primary_ln_data.get("books", {}).items()}
            primary_stats = compute_best_avg(primary_books)
        family = {
            "eid": eid,
            "ent": ent,
            "mkt": mkt,
            "ev": ev_meta,
            "player": bucket.get("players", {}).get("name"),
            "team": bucket.get("players", {}).get("team"),
            "position": bucket.get("players", {}).get("position"),
            "primary_ln": primary_ln,
            "lines": sorted(lines_out, key=lambda e: e["ln"]),
            "ts": now_ms,
        }
        fam_json = json.dumps(family, separators=(",", ":"))
        fam_cs = checksum_family(family)

        primary_sid = build_sid(eid, ent, mkt, primary_ln)
        books_with_lines = {}
        is_spread = (mkt == "spread") or mkt.endswith("_spread")
        for ln, ln_data in bucket["lines"].items():
            for bk, bk_data in ln_data.get("books", {}).items():
                is_main_here = bk_data.get("_over_is_main") or bk_data.get("_under_is_main")
                is_consensus_primary = (abs(ln) == primary_ln) if is_spread else (ln == primary_ln)
                if is_main_here or is_consensus_primary:
                    if bk not in books_with_lines:
                        books_with_lines[bk] = {}
                    for side_key in ["over", "under"]:
                        if side_key in bk_data:
                            line_out = ln
                            if side_key not in books_with_lines[bk]:
                                books_with_lines[bk][side_key] = {
                                    "price": bk_data[side_key]["price"],
                                    "u": bk_data[side_key].get("u", ""),
                                    "line": line_out,
                                }
        primary_stats_multi = compute_best_avg(books_with_lines) if books_with_lines else primary_stats
        primary_row = {
            "eid": eid,
            "ent": ent,
            "player": bucket.get("players", {}).get("name"),
            "team": bucket.get("players", {}).get("team"),
            "position": bucket.get("players", {}).get("position"),
            "mkt": mkt,
            "ln": primary_ln,
            "ev": ev_meta,
            "books": books_with_lines,
            "best": primary_stats_multi["best"],
            "avg": primary_stats_multi["avg"],
            "ts": now_ms,
        }
        primary_row_json = json.dumps(primary_row, separators=(",", ":"))
        prev_cs_prim = prev_cs_prim_map.get(primary_sid)
        cs_prim = checksum_primary(primary_row)
        if prev_cs_prim != cs_prim:
            pipe.hset(PROPS_ROWS_PRIM, primary_sid, primary_row_json)
            pipe.hset(PROPS_CS_PRIM, primary_sid, cs_prim)
        
        # Family row (all lines) - check independently of primary row
        prev_fam_cs = prev_cs_alt_map.get(primary_sid)
        if prev_fam_cs != fam_cs:
            alt_key = f"{PROPS_ROWS_ALT_PREFIX}{primary_sid}"
            cs_alt_key = f"{PROPS_CS_ALT_PREFIX}{primary_sid}"
            ttl_sec = 300 if is_live else 7200
            pipe.setex(alt_key, ttl_sec, fam_json)
            pipe.setex(cs_alt_key, ttl_sec, fam_cs)
            # Publish to alternate stream (granular, per-SID)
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
        
        # Indexes for primary line (always update if primary changed)
        if prev_cs_prim != cs_prim:
            pipe.sadd(f"{PROPS_BY_EVENT_PREFIX}{eid}", primary_sid)
            pipe.sadd(f"{PROPS_BY_ENTITY_PREFIX}{ent}", primary_sid)
            pipe.hset(PROPS_IDX_EID, primary_sid, eid)
            pipe.hset(PROPS_IDX_ENT, primary_sid, ent)
            pipe.hset(PROPS_IDX_MKT, primary_sid, mkt)
            pipe.sadd(f"{PROPS_BY_EVENT_MKT_PREFIX}{eid}|{mkt}", primary_sid)
            # Frontend ladder keys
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
        new_seen.add(primary_sid)
        # Track active market
        new_mkts.add(mkt)

    pipe.execute()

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
        for sid in del_sids_list:
            idx = idx_map.get(sid, {})
            eid = idx.get("eid")
            ent = idx.get("ent")
            mkt = idx.get("mkt")
            if eid and ent and mkt:
                primary_keys_to_check.append(f"{eid}|{ent}|{mkt}")
        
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
                # Remove from sids set for (entity, market) pair
                pipe2.srem(PROPS_SIDS_ENT_MKT_FMT.format(ent=ent, mkt=mkt), sid)
                # Check if this is the primary SID and remove from primary_current if so
                primary_key = f"{eid}|{ent}|{mkt}"
                if current_primaries.get(primary_key) == sid:
                    # This was the primary, remove the mapping
                    pipe2.hdel(PROPS_PRIMARY_CURRENT, primary_key)
            # Remove sid2primary mapping
            pipe2.hdel(PROPS_SID2PRIMARY, sid)
            pipe2.hdel(PROPS_IDX_EID, sid)
            pipe2.hdel(PROPS_IDX_ENT, sid)
            pipe2.hdel(PROPS_IDX_MKT, sid)
        pipe2.execute()
        
        # Publish deletion message to stream for downstream workers (best odds, EV, etc.)
        try:
            redis_client.xadd(
                f"{PFX}alt:x",
                {
                    "action": "delete",
                    "sids": json.dumps(del_sids_list),
                    "ts": str(int(time.time() * 1000))
                },
                maxlen=200000,
                approximate=True
            )
            logger.info(f"Published deletion message for {len(del_sids_list)} SIDs to stream")
        except Exception as e:
            logger.warning(f"Failed to publish deletion message: {e}")

    # Update props:seen to current snapshot
    pipe3 = redis_client.pipeline(transaction=False)
    if old_seen:
        # Replace by deleting old and adding new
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

    elapsed = time.time() - start_time
    try:
        logger.info(f"nba_props_upsert: add={len(add_sids)} upd={len(upd_sids)} del={len(del_sids)} seen={len(new_seen)} time={elapsed:.2f}s")
    except Exception:
        pass

    # Publish props deltas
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
        # Pub/Sub for real-time (fire-and-forget)
        redis_client.publish(PROPS_PUB, msg)
        # Stream for durability and replay (trimmed to ~200k entries)
        try:
            redis_client.xadd(
                f"{PFX}x",
                {
                    "sport": "nba",
                    "ts": str(int(datetime.now(timezone.utc).timestamp() * 1000)),
                    "v": str(v),
                    "payload": msg
                },
                maxlen=200000,
                approximate=True
            )
        except Exception as e:
            logger.warning(f"Failed to write props stream: {e}")

def run_ingestion():
    logger.info("Starting OddsBlaze NBA ingestion (new props/ev)")
    ing = BaseIngestor(SPORT_CODE, SPORT_CODE, ttl_sec=1800)
    all_normalized: List[NormalizedOdds] = []
    all_events_info: Dict[str, Dict] = {}
    successful_books: List[str] = []
    for book in SPORTSBOOKS:
        logger.info(f"Fetching odds from {book}")
        data = fetch_sportsbook_odds(book)
        if data:
            normalized, events_info = normalize_sportsbook_data(data)
            all_normalized.extend(normalized)
            all_events_info.update(events_info)
            successful_books.append(book)
            logger.info(f"Processed {book}: {len(normalized)} odds")
        else:
            logger.warning(f"Failed to fetch odds from {book}")
        time.sleep(0.5)
    if not all_normalized:
        logger.warning("No odds data collected from any sportsbook - running cleanup sweep")
    logger.info(f"Total normalized odds: {len(all_normalized)} from {len(successful_books)} books")
    try:
        rc = get_redis_client()
        upsert_props(rc, all_normalized, all_events_info)
        sweep_live_set(rc, max_age_hours=6)
    except Exception as e:
        logger.error(f"Props upsert/sweep failed: {e}")
    unique_events = len(set(o.event_id for o in all_normalized))
    unique_players = len(set(o.player_id for o in all_normalized if o.player_id))
    logger.info(f"Ingestion completed: {unique_events} events, {unique_players} players")

def main():
    parser = argparse.ArgumentParser(description="OddsBlaze NBA Odds Ingestor (new)")
    parser.add_argument("--test", action="store_true", help="Test mode - single run")
    args = parser.parse_args()
    if args.test:
        logger.info("Running in test mode")
        run_ingestion()
    else:
        run_ingestion()

if __name__ == "__main__":
    main()

