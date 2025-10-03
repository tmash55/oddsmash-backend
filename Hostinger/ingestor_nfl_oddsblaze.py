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

from common.base_ingestor import BaseIngestor, now_iso
from ev_calculator import compute_ev_for_line
from common.player_resolver import resolve_player, _load_cache_or_warm, normalize_name

# --------------- Config ---------------
logger.add("/opt/oddsmash/logs/nfl_oddsblaze.log", rotation="10 MB", retention="14 days")
load_dotenv("/opt/oddsmash/.env", override=False)

SPORT_CODE = "nfl"
VENDOR_SPORT_KEY = "nfl"

# OddsBlaze API Configuration
ODDSBLAZE_API_BASE = os.getenv("ODDSBLAZE_API_BASE", "https://api.oddsblaze.com/v2")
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
    "draftkings", "fanduel", "betmgm", "caesars", "betrivers", "bally-bet", "espn", "hard-rock", "fanatics", "circa", "betparx", "bwin", "sports-interaction", "thescore"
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

def normalize_sportsbook_data(data: Dict[str, Any], player_cache: Dict[str, Dict]) -> Tuple[List[NormalizedOdds], Dict[str, Dict]]:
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
        is_live = event.get("live", False)
        
        # Extract event info
        teams = event.get("teams", {})
        home_team = teams.get("home", {})
        away_team = teams.get("away", {})
        # Normalize vendor quirks in abbreviations
        home_abbr_norm = normalize_team_abbr(home_team.get("abbreviation", ""), home_team.get("name"))
        away_abbr_norm = normalize_team_abbr(away_team.get("abbreviation", ""), away_team.get("name"))
        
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
            "start": event.get("date", ""),
            "live": is_live
        }
        
        # Skip live events for now (we'll handle them separately)
        if is_live:
            continue
            
        for odds_item in event.get("odds", []):
            market_name = odds_item.get("market", "")
            if not market_name:
                continue
                
            market_code = normalize_market_name(market_name)
            is_player = is_player_prop(market_name, odds_item)
            
            # Do not filter out non-main lines here; some books mark one side main=true and the other false
            is_main = bool(odds_item.get("main", False))
                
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
                
            # Player info for player props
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
                
                # Match to our player cache
                if player_name:
                    normalized_name = normalize_name(player_name)
                    cache_entry = player_cache.get(normalized_name)
                    if cache_entry:
                        player_id = cache_entry["player_id"]
                        if not team_abbr:
                            team_abbr = cache_entry.get("team_abbr", "")
                        if not position:
                            position = cache_entry.get("position", "")
                    else:
                        logger.debug(f"Player not found in cache: {player_name} ({normalized_name})")
                        continue  # Skip unknown players
                        
            # Extract links (both desktop and mobile)
            links = odds_item.get("links", {})
            desktop_link = links.get("desktop")
            mobile_link = links.get("mobile")
            sgp_id = odds_item.get("sgp")
            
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
                team_abbr=team_abbr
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
    
    # Load player cache
    try:
        player_cache = _load_cache_or_warm("nfl")
        logger.info(f"Loaded player cache: {len(player_cache)} players")
    except Exception as e:
        logger.error(f"Failed to load player cache: {e}")
        return
        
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
            normalized, events_info = normalize_sportsbook_data(data, player_cache)
            all_normalized.extend(normalized)
            all_events_info.update(events_info)  # Merge event info from all books
            successful_books.append(book)
            logger.info(f"Processed {book}: {len(normalized)} odds")
        else:
            logger.warning(f"Failed to fetch odds from {book}")
            
        # Small delay between books to be respectful
        time.sleep(0.5)
        
    if not all_normalized:
        logger.warning("No odds data collected from any sportsbook")
        return
        
    logger.info(f"Total normalized odds: {len(all_normalized)} from {len(successful_books)} books")
    
    # Group by market and store
    market_groups = group_odds_by_market(all_normalized)
    logger.info(f"Markets found: {list(market_groups.keys())}")
    
    # Store all key types
    scope = "pregame"  # TODO: Handle live vs pregame properly
    
    # 1. Market-level primary keys (for props table)
    store_market_keys(ing, market_groups, all_events_info, scope=scope)
    
    # 1a. Player alternates (includes primary line as well), per event
    store_player_alts_keys(ing, market_groups, all_events_info, scope=scope)

    # 1b. Game-level alternates (includes primary) per event
    store_game_alts_keys(ing, market_groups, all_events_info, scope=scope)

    # 1c. Game-level primary keys (no players), by market
    store_game_market_keys(ing, market_groups, all_events_info, scope=scope)

    # 1d. EV summary (from alternates & primary in-memory)
    try:
        ev_rows = build_ev_records_from_alts(market_groups, all_events_info, SPORT_CODE, scope)
        ev_key = f"ev:{SPORT_CODE}:{scope}"
        ev_payload = json.dumps(ev_rows, separators=(",", ":"))
        ttl = 90 if scope == "live" else 1800
        with ing.pipeline() as pipe:
            pipe.setex(ev_key, ttl, ev_payload)
            pipe.execute()
        logger.debug(f"Stored EV summary: {ev_key} ({len(ev_rows)} rows)")
    except Exception as e:
        logger.warning(f"EV summary generation failed: {e}")

    # 2. Event-level keys (for game views and tools)
    store_event_keys(ing, all_normalized, all_events_info, scope=scope)
    
    # 3. Index keys (for navigation)
    store_index_keys(ing, all_normalized, scope=scope)
    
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
