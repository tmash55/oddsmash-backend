from __future__ import annotations
import os, time, argparse, concurrent.futures
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Tuple
import re
import zlib

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from loguru import logger
from dotenv import load_dotenv

from common.base_ingestor import BaseIngestor, now_iso

# --------------- Config ---------------
logger.add("/opt/oddsmash/logs/ncaaf_ingestor.log", rotation="10 MB", retention="14 days")
load_dotenv("/opt/oddsmash/.env", override=False)

SPORT_CODE = "ncaaf"
VENDOR_SPORT_KEY = "americanfootball_ncaaf"

ODDS_API_BASE = os.getenv("ODDS_API_BASE") or os.getenv("ODDS_API_BASE_URL") or "https://api.the-odds-api.com/v4"
ODDS_API_KEY = os.environ["ODDS_API_KEY"]
ODDS_FORMAT = "american"
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "12"))

BOOKMAKERS = os.getenv(
    "BOOKMAKERS_NCAAF",
    "draftkings,fanduel,betmgm,williamhill_us,espnbet,fanatics,hardrockbet,betrivers,novig,ballybet,pinnacle,bet365_us,betopenly,prophetx,unibet,rebet,fliff,betonline"
).replace(" ", "")

# Include BOTH game lines + your props in one request
MARKETS = os.getenv(
    "NCAAF_MARKETS",
    "h2h,spreads,totals,"
    "player_assists,"
    "player_defensive_interceptions,"
    "player_field_goals,"
    "player_kicking_points,"
    "player_pass_attempts,"
    "player_pass_completions,"
    "player_pass_interceptions,"
    "player_pass_longest_completion,"
    "player_pass_rush_reception_tds,"
    "player_pass_rush_reception_yds,"
    "player_pass_tds,"
    "player_pass_yds,"
    "player_pass_yds_q1,"
    "player_pats,"
    "player_receptions,"
    "player_reception_longest,"
    "player_reception_tds,"
    "player_reception_yds,"
    "player_rush_attempts,"
    "player_rush_longest,"
    "player_rush_reception_tds,"
    "player_rush_reception_yds,"
    "player_rush_tds,"
    "player_rush_yds,"
    "player_sacks,"
    "player_solo_tackles,"
    "player_tackles_assists,"
    "player_tds_over,"
    "player_1st_td,"
    "player_anytime_td,"
    "player_last_td"
).replace(" ", "")

MARKET_NAME_MAP = {
    "player_assists": "Assists",
    "player_defensive_interceptions": "Defensive Interceptions",
    "player_field_goals": "Field Goals",
    "player_kicking_points": "Kicking Points",
    "player_pass_attempts": "Pass Attempts",
    "player_pass_completions": "Pass Completions",
    "player_pass_interceptions": "Pass Intercepts",
    "player_pass_longest_completion": "Longest Pass Completion",
    "player_pass_rush_reception_tds": "Pass + Rush + Reception Touchdowns",
    "player_pass_rush_reception_yds": "Pass + Rush + Reception Yards",
    "player_pass_tds": "Pass Touchdowns",
    "player_pass_yds": "Pass Yards",
    "player_pass_yds_q1": "1st Quarter Pass Yards",
    "player_pats": "Points After Touchdown",
    "player_receptions": "Receptions",
    "player_reception_longest": "Longest Reception",
    "player_reception_tds": "Reception Touchdowns",
    "player_reception_yds": "Reception Yards",
    "player_rush_attempts": "Rush Attempts",
    "player_rush_longest": "Longest Rush",
    "player_rush_reception_tds": "Rush + Reception Touchdowns",
    "player_rush_reception_yds": "Rush + Reception Yards",
    "player_rush_tds": "Rush Touchdowns",
    "player_rush_yds": "Rush Yards",
    "player_sacks": "Sacks",
    "player_solo_tackles": "Solo Tackles",
    "player_tackles_assists": "Tackles + Assists",
    "player_tds_over": "Touchdowns",
    "player_1st_td": "1st Touchdown Scorer",
    "player_anytime_td": "Anytime Touchdown Scorer",
    "player_last_td": "Last Touchdown Scorer"
}

ALTERNATIVE_MARKETS = set()

YES_NO_OR_SINGLE_PRICE = {
    "player_anytime_td",
    "player_1st_td",
    "player_last_td",
    "player_tds_over"
}

# --------------- HTTP session (pooling + retries) ---------------
def build_session() -> requests.Session:
    s = requests.Session()
    retries = Retry(
        total=4, backoff_factor=0.4,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"], raise_on_status=False,
    )
    adapter = HTTPAdapter(pool_connections=32, pool_maxsize=32, max_retries=retries)
    s.mount("https://", adapter)
    s.headers.update({"Accept": "application/json"})
    return s

SESSION = build_session()

def fetch_events(hours_ahead: int) -> List[Dict[str, Any]]:
    url = f"{ODDS_API_BASE}/sports/{VENDOR_SPORT_KEY}/events"
    resp = SESSION.get(url, params={"apiKey": ODDS_API_KEY}, timeout=HTTP_TIMEOUT)
    resp.raise_for_status()
    events = resp.json()
    now = datetime.now(timezone.utc); end = now + timedelta(hours=hours_ahead)
    return [e for e in events
            if now <= datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00")) <= end]

def fetch_event_odds(event_id: str) -> Dict[str, Any]:
    url = f"{ODDS_API_BASE}/sports/{VENDOR_SPORT_KEY}/events/{event_id}/odds"
    params = {
        "apiKey": ODDS_API_KEY,
        "bookmakers": BOOKMAKERS,
        "oddsFormat": ODDS_FORMAT,
        "includeSids": "true",
        "includeLinks": "true",
        "markets": MARKETS,
    }
    resp = SESSION.get(url, params=params, timeout=HTTP_TIMEOUT)
    resp.raise_for_status()
    return resp.json()

# --------------- Metrics helpers ---------------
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

# --------------- Normalizers ---------------
def _ensure_line_key(x) -> str:
    try:
        return str(float(x))
    except Exception:
        return "pk"

def _side_name_for(mkey: str, outcome_name: str) -> str:
    n = (outcome_name or "").strip().lower()
    if n in ("over", "under"):
        return n
    if mkey in YES_NO_OR_SINGLE_PRICE:
        return "yes" if n not in ("yes", "no") else n
    return "price"

def _normalize_name_key(name: str) -> str:
    """Create a stable key from a player's display name for grouping/keys.
    Lowercase, collapse non-alphanumerics to underscores.
    """
    s = (name or "").strip().lower()
    s = s.replace("’", "'")
    s = re.sub(r"[^a-z0-9]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    return s

def _pseudo_player_id(name: str) -> int:
    """Deterministic integer from player name for systems that require player_id.
    Uses CRC32 for stability across runs.
    """
    n = (name or "").strip().lower()
    return int(zlib.crc32(n.encode("utf-8")))

def normalize_game_markets(
    ing: BaseIngestor,
    event_props: Dict[str, Any]
) -> List[Dict[str, Any]]:
    eid = event_props["id"]
    home = event_props.get("home_team")
    away = event_props.get("away_team")
    commence_time = event_props.get("commence_time")

    skeletons = {
        "totals": {"label": "Total Points", "type": "total"},
        "spreads": {"label": "Point Spread", "type": "spread"},
        "h2h": {"label": "Moneyline", "type": "moneyline"},
    }
    agg: Dict[str, Dict[str, Any]] = {
        k: {
            "market_key": k,
            "market_label": v["label"],
            "market_type": v["type"],
            "description": v["label"],
            "has_alternates": False,
            "lines": {},
            "primary_line": None,
            "event_id": eid,
            "sport_key": VENDOR_SPORT_KEY,
            "home_team": home,
            "away_team": away,
            "commence_time": commence_time,
            "last_update": now_iso(),
        }
        for k, v in skeletons.items()
    }

    for bm in event_props.get("bookmakers", []):
        book = bm.get("title", "").lower()
        for m in bm.get("markets", []):
            key = m.get("key")
            if key not in agg:
                continue

            if key == "totals":
                for oc in m.get("outcomes", []):
                    point_str = _ensure_line_key(oc.get("point"))
                    try:
                        point_val = None if point_str == "pk" else float(point_str)
                    except Exception:
                        point_val = None
                    side = (oc.get("name") or "").lower()
                    price = oc.get("price")
                    if price is None:
                        continue
                    line_entry = agg[key]["lines"].setdefault(
                        point_str, {"point": point_val, "sportsbooks": {}}
                    )
                    sb = line_entry["sportsbooks"].setdefault(book, {})
                    sb[side] = {
                        "price": price,
                        "sid": oc.get("sid"),
                        "link": oc.get("link"),
                        "last_update": now_iso()
                    }

            elif key == "spreads":
                for oc in m.get("outcomes", []):
                    point_str = _ensure_line_key(oc.get("point"))
                    try:
                        point_val = None if point_str == "pk" else float(point_str)
                    except Exception:
                        point_val = None
                    team = oc.get("name", "")
                    side = "home" if team == home else "away"
                    price = oc.get("price")
                    if price is None:
                        continue
                    line_entry = agg[key]["lines"].setdefault(
                        point_str, {"point": point_val, "sportsbooks": {}}
                    )
                    sb = line_entry["sportsbooks"].setdefault(book, {})
                    sb[side] = {
                        "price": price,
                        "sid": oc.get("sid"),
                        "link": oc.get("link"),
                        "last_update": now_iso()
                    }

            elif key == "h2h":
                for oc in m.get("outcomes", []):
                    point_str = "pk"
                    point_val = None
                    team = oc.get("name", "")
                    side = "home" if team == home else "away"
                    price = oc.get("price")
                    if price is None:
                        continue
                    line_entry = agg[key]["lines"].setdefault(
                        point_str, {"point": point_val, "sportsbooks": {}}
                    )
                    sb = line_entry["sportsbooks"].setdefault(book, {})
                    sb[side] = {
                        "price": price,
                        "sid": oc.get("sid"),
                        "link": oc.get("link"),
                        "last_update": now_iso()
                    }

    # ---- add METRICS for game lines ----
    for k, payload in agg.items():
        metrics: Dict[str, Any] = {}
        pair = ("over", "under") if k == "totals" else ("home", "away")
        for line_key, entry in payload["lines"].items():
            metrics[line_key] = compute_side_metrics(
                entry["sportsbooks"], pair[0], pair[1]
            )
        payload["metrics"] = metrics

    return list(agg.values())


def _normalize_name_key(name: str) -> str:
    s = (name or "").strip().lower()
    s = re.sub(r"[\'\.,-]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def normalize_player_props(
    ing: BaseIngestor,
    event_props: Dict[str, Any]
) -> List[Dict[str, Any]]:
    eid = event_props["id"]
    home = event_props.get("home_team")
    away = event_props.get("away_team")
    commence_time = event_props.get("commence_time")

    grouped: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for bm in event_props.get("bookmakers", []):
        book = bm.get("title", "").lower()
        for m in bm.get("markets", []):
            mkey = m.get("key")
            if mkey not in MARKET_NAME_MAP:
                continue
            display = MARKET_NAME_MAP[mkey]
            is_alt = mkey in ALTERNATIVE_MARKETS

            for oc in m.get("outcomes", []):
                player_name = oc.get("description") or oc.get("participant") or ""
                if not player_name:
                    continue

                # For NCAAF, use API-provided player name directly (no player_id/team lookup)
                player_key = _normalize_name_key(player_name)

                side = _side_name_for(mkey, oc.get("name", ""))
                line = _ensure_line_key(oc.get("point")) if side in ("over", "under") else "pk"
                price = oc.get("price")
                if price is None:
                    continue

                market_bucket = grouped.setdefault(display, {})
                player_bucket = market_bucket.setdefault(player_key, {
                    "market": display,
                    "description": player_name,
                    "player_name": player_name,
                    "player_id": _pseudo_player_id(player_name),
                    "player_key": player_key,
                    "event_id": eid,
                    "home_team": home,
                    "away_team": away,
                    "commence_time": commence_time,
                    "has_alternates": is_alt,
                    "lines": {},
                })

                player_bucket["lines"].setdefault(line, {})
                player_bucket["lines"][line].setdefault(book, {})
                player_bucket["lines"][line][book][side] = {
                    "price": price,
                    "sid": oc.get("sid"),
                    "link": oc.get("link"),
                    "last_update": now_iso()
                }

    # ---- add METRICS for player props ----
    out: List[Dict[str, Any]] = []
    for _, player_payloads in grouped.items():
        for payload in player_payloads.values():
            metrics: Dict[str, Any] = {}
            for line_key, books in payload["lines"].items():
                sides = set()
                for b in books.values():
                    sides.update(k for k in b if k in ("over", "under", "yes", "no"))
                if {"over", "under"} <= sides:
                    metrics[line_key] = compute_side_metrics(books, "over", "under")
                elif {"yes", "no"} <= sides:
                    metrics[line_key] = compute_side_metrics(books, "yes", "no")
                else:
                    metrics[line_key] = compute_side_metrics(books, "yes", "no")
            payload["metrics"] = metrics
            out.append(payload)

    return out
# --------------- Per-event processing (with Redis pipeline) ---------------
def process_event(
    e: Dict[str, Any],
    ing: BaseIngestor,
) -> Tuple[str, int, int]:
    """Process a single event: fetch odds, normalize, and store in Redis."""
    eid = e["id"]
    event_odds = fetch_event_odds(eid)

    game_payloads = normalize_game_markets(ing, event_odds)
    prop_payloads = normalize_player_props(ing, event_odds)

    with ing.pipeline() as pipe:
        for p in game_payloads:
            ing.store_game_market(p, pipe=pipe)
        for p in prop_payloads:
            ing.store_player_prop(p, pipe=pipe)

    return eid, len(game_payloads), len(prop_payloads)


def run(hours_ahead: int, workers: int):
    """Main runner for this sport ingestor."""
    ing = BaseIngestor(SPORT_CODE, VENDOR_SPORT_KEY)
    events = fetch_events(hours_ahead)

    logger.info("NCAAF events in next %sh: %s", hours_ahead, len(events))
    if not events:
        return

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = {ex.submit(process_event, e, ing): e["id"] for e in events}
        for fut in concurrent.futures.as_completed(futs):
            eid = futs[fut]
            try:
                _eid, g, p = fut.result()
                logger.info(
                    "Event %s stored: %s game markets, %s player props",
                    _eid, g, p
                )
            except requests.HTTPError as he:
                txt = ""
                if hasattr(he, "response") and he.response is not None:
                    try:
                        txt = he.response.text
                    except Exception:
                        txt = "<no response text>"
                logger.error("HTTP error event %s: %s %s", eid, he, txt)
            except Exception as ex_:
                logger.exception("Error processing event %s: %s", eid, ex_)


def main():
    ap = argparse.ArgumentParser(
        description="NCAAF odds ingestor (game lines + player props + metrics)"
    )
    ap.add_argument(
        "--hours",
        type=int,
        default=int(os.getenv("NCAAF_LOOKAHEAD_HOURS", "504"))
    )
    ap.add_argument(
        "--workers",
        type=int,
        default=int(os.getenv("NCAAF_WORKERS", "6"))
    )
    args = ap.parse_args()
    run(args.hours, args.workers)


if __name__ == "__main__":
    main()