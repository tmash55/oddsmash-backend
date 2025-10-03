from __future__ import annotations
import os, time, argparse, concurrent.futures, math
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Tuple

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from loguru import logger
from dotenv import load_dotenv

from common.base_ingestor import BaseIngestor, now_iso
from common.player_resolver import resolve_player, _load_cache_or_warm, normalize_name

# --------------- Config ---------------
logger.add("/opt/oddsmash/logs/nfl_ingestor.log", rotation="10 MB", retention="14 days")
load_dotenv("/opt/oddsmash/.env", override=False)

SPORT_CODE = "nfl"
VENDOR_SPORT_KEY = "americanfootball_nfl"

ODDS_API_BASE = os.getenv("ODDS_API_BASE") or os.getenv("ODDS_API_BASE_URL") or "https://api.the-odds-api.com/v4"
ODDS_API_KEY = os.environ["ODDS_API_KEY"]
ODDS_FORMAT = "american"
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "12"))

BOOKMAKERS = os.getenv(
    "BOOKMAKERS_NFL",
    "draftkings,fanduel,betmgm,williamhill_us,espnbet,fanatics,hardrockbet,betrivers,novig,ballybet,pinnacle,bet365_us,betopenly,prophetx,unibet,rebet,fliff,betonline"
).replace(" ", "")

# Include BOTH game lines + your props in one request
MARKETS = os.getenv(
    "NFL_MARKETS",
    "h2h,spreads,totals,"
    "player_assists,"
    "player_defensive_interceptions,"
    "player_field_goals,player_field_goals_alternate,"
    "player_kicking_points,player_kicking_points_alternate,"
    "player_pass_attempts,player_pass_attempts_alternate,"
    "player_pass_completions,player_pass_completions_alternate,"
    "player_pass_interceptions,player_pass_interceptions_alternate,"
    "player_pass_longest_completion,player_pass_longest_completion_alternate,"
    "player_pass_rush_reception_tds,"
    "player_pass_rush_reception_yds,"
    "player_pass_tds,player_pass_tds_alternate,"
    "player_pass_yds,player_pass_yds_alternate,"
    "player_pass_yds_q1,"
    "player_pats,player_pats_alternate,"
    "player_receptions,player_receptions_alternate,"
    "player_reception_longest,player_reception_longest_alternate,"
    "player_reception_tds,player_reception_tds_alternate,"
    "player_reception_yds,player_reception_yds_alternate,"
    "player_rush_attempts,player_rush_attempts_alternate,"
    "player_rush_longest,player_rush_longest_alternate,"
    "player_rush_reception_tds,"
    "player_rush_reception_yds,player_rush_reception_yds_alternate,"
    "player_rush_tds,"
    "player_rush_yds,player_rush_yds_alternate,"
    "player_sacks,player_sacks_alternate,"
    "player_solo_tackles,player_solo_tackles_alternate,"
    "player_tackles_assists,player_tackles_assists_alternate,"
    "player_tds_over,"
    "player_1st_td,"
    "player_anytime_td,"
    "player_last_td"
).replace(" ", "")

MARKET_NAME_MAP = {
    "player_assists": "Assists",
    "player_defensive_interceptions": "Defensive Interceptions",
    "player_field_goals": "Field Goals",
    "player_field_goals_alternate": "Field Goals",
    "player_kicking_points": "Kicking Points",
    "player_kicking_points_alternate": "Kicking Points",
    "player_pass_attempts": "Pass Attempts",
    "player_pass_attempts_alternate": "Pass Attempts",
    "player_pass_completions": "Pass Completions",
    "player_pass_completions_alternate": "Pass Completions",
    "player_pass_interceptions": "Pass Intercepts",
    "player_pass_interceptions_alternate": "Pass Intercepts",
    "player_pass_longest_completion": "Longest Pass Completion",
    "player_pass_longest_completion_alternate": "Longest Pass Completion",
    "player_pass_rush_reception_tds": "Pass + Rush + Reception Touchdowns",
    "player_pass_rush_reception_yds": "Pass + Rush + Reception Yards",
    "player_pass_tds": "Pass Touchdowns",
    "player_pass_tds_alternate": "Pass Touchdowns",
    "player_pass_yds": "Pass Yards",
    "player_pass_yds_alternate": "Pass Yards",
    "player_pass_yds_q1": "1st Quarter Pass Yards",
    "player_pats": "Points After Touchdown",
    "player_pats_alternate": "Points After Touchdown",
    "player_receptions": "Receptions",
    "player_receptions_alternate": "Receptions",
    "player_reception_longest": "Longest Reception",
    "player_reception_longest_alternate": "Longest Reception",
    "player_reception_tds": "Reception Touchdowns",
    "player_reception_yds": "Reception Yards",
    "player_reception_yds_alternate": "Reception Yards",
    "player_rush_attempts": "Rush Attempts",
    "player_rush_attempts_alternate": "Rush Attempts",
    "player_rush_longest": "Longest Rush",
    "player_rush_longest_alternate": "Longest Rush",
    "player_rush_reception_tds": "Rush + Reception Touchdowns",
    "player_rush_reception_yds": "Rush + Reception Yards",
    "player_rush_reception_yds_alternate": "Rush + Reception Yards",
    "player_rush_tds": "Rush Touchdowns",
    "player_rush_yds": "Rush Yards",
    "player_rush_yds_alternate": "Rush Yards",
    "player_sacks": "Sacks",
    "player_sacks_alternate": "Sacks",
    "player_solo_tackles": "Solo Tackles",
    "player_solo_tackles_alternate": "Solo Tackles",
    "player_tackles_assists": "Tackles + Assists",
    "player_tackles_assists_alternate": "Tackles + Assists",
    "player_tds_over": "Touchdowns",
    "player_1st_td": "1st Touchdown Scorer",
    "player_anytime_td": "Anytime Touchdown Scorer",
    "player_last_td": "Last Touchdown Scorer"
}

ALTERNATIVE_MARKETS = {
    "player_field_goals_alternate",
    "player_kicking_points_alternate",
    "player_pass_attempts_alternate",
    "player_pass_completions_alternate",
    "player_pass_interceptions_alternate",
    "player_pass_longest_completion_alternate",
    "player_pass_rush_reception_tds_alternate",
    "player_pass_rush_reception_yds_alternate",
    "player_pass_tds_alternate",
    "player_pass_yds_alternate",
    "player_pats_alternate",
    "player_receptions_alternate",
    "player_reception_longest_alternate",
    "player_reception_tds_alternate",
    "player_reception_yds_alternate",
    "player_rush_attempts_alternate",
    "player_rush_longest_alternate",
    "player_rush_reception_tds_alternate",
    "player_rush_yds_alternate",
    "player_rush_tds_alternate",
    "player_sacks_alternate",
    "player_solo_tackles_alternate",
    "player_tackles_assists_alternate"
}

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

# --------------- Projections: constants and helpers ---------------
PROJ_PRICE_BAND = (-120, 100)
PROJ_MIN_BOOKS = 3
PROJ_MIN_BOOKS_FALLBACK = 2

def _is_valid_price(price: float) -> bool:
    return PROJ_PRICE_BAND[0] <= price <= PROJ_PRICE_BAND[1]

def _select_primary_line(lines: Dict[str, Dict[str, Any]]) -> tuple[str | None, Dict[str, Any]]:
    valid_lines: Dict[str, Dict[str, Any]] = {}
    for line_key, entry in lines.items():
        if line_key == "pk":
            continue
        sportsbooks = entry.get("sportsbooks", entry)
        qualifying_books: list[str] = []
        over_prices: list[float] = []
        under_prices: list[float] = []
        for book, sides in sportsbooks.items():
            o = (sides.get("over") or {}).get("price")
            u = (sides.get("under") or {}).get("price")
            if o is None or u is None:
                continue
            if not (_is_valid_price(o) and _is_valid_price(u)):
                continue
                qualifying_books.append(book)
            over_prices.append(o)
            under_prices.append(u)
        if len(qualifying_books) >= PROJ_MIN_BOOKS_FALLBACK:
            # Average in decimal domain to avoid nonsense when mixing + and - American odds
            over_decs = [am_to_dec(p) for p in over_prices]
            under_decs = [am_to_dec(p) for p in under_prices]
            avg_over_dec = sum(over_decs) / len(over_decs) if over_decs else 0.0
            avg_under_dec = sum(under_decs) / len(under_decs) if under_decs else 0.0
            # Convert back to American for reporting
            avg_over = dec_to_am(avg_over_dec)
            avg_under = dec_to_am(avg_under_dec)
            # Use decimal spread for tie-breaker
            price_spread = abs(avg_over_dec - avg_under_dec)
            valid_lines[line_key] = {
                "books": qualifying_books,
                "books_count": len(qualifying_books),
                "avg_over": avg_over,
                "avg_under": avg_under,
                "price_spread": price_spread,
            }
    if not valid_lines:
        # Relaxed fallback: allow any price (still require both sides present) and accept 1+ book
        fallback_lines: Dict[str, Dict[str, Any]] = {}
        for line_key, entry in lines.items():
            if line_key == "pk":
                continue
            sportsbooks = entry.get("sportsbooks", entry)
            qualifying_books: list[str] = []
            over_prices: list[float] = []
            under_prices: list[float] = []
            for book, sides in sportsbooks.items():
                o = (sides.get("over") or {}).get("price")
                u = (sides.get("under") or {}).get("price")
                if o is None or u is None:
                    continue
                qualifying_books.append(book)
                over_prices.append(o)
                under_prices.append(u)
            if len(qualifying_books) >= 1:
                over_decs = [am_to_dec(p) for p in over_prices]
                under_decs = [am_to_dec(p) for p in under_prices]
                avg_over_dec = sum(over_decs) / len(over_decs) if over_decs else 0.0
                avg_under_dec = sum(under_decs) / len(under_decs) if under_decs else 0.0
                avg_over = dec_to_am(avg_over_dec)
                avg_under = dec_to_am(avg_under_dec)
                price_spread = abs(avg_over_dec - avg_under_dec)
                fallback_lines[line_key] = {
                    "books": qualifying_books,
                    "books_count": len(qualifying_books),
                    "avg_over": avg_over,
                    "avg_under": avg_under,
                    "price_spread": price_spread,
                    "low_confidence": True,
                }
        if not fallback_lines:
        return None, {}
        best_line_key, best_details = max(
            fallback_lines.items(), key=lambda kv: (kv[1]["books_count"], -kv[1]["price_spread"]) 
        )
        return best_line_key, best_details
    best_line_key, best_details = max(
        valid_lines.items(), key=lambda kv: (kv[1]["books_count"], -kv[1]["price_spread"]) 
    )
    return best_line_key, best_details

def _extract_fair_prob_from_metrics(metrics: Dict[str, Any], side: str) -> float | None:
    """Return de-vigged fair prob if available; otherwise approximate from avg price."""
    side_data = metrics.get(side, {})
    fair_odds = side_data.get("fair_odds")
    if fair_odds is not None:
        return american_to_prob(fair_odds)
    avg_price = side_data.get("avg_price")
    if isinstance(avg_price, (int, float)):
        try:
            return american_to_prob(avg_price)
        except Exception:
            return None
    return None

def _fit_poisson_lambda(
    p_map: Dict[int, float]
) -> float | None:
    """Fit Poisson rate λ from any available thresholds.

    p_map maps n -> P(X >= n). Supports n in {1,2,3,4,...}.
    """
    # Single closed-form for n=1
    if 1 in p_map and all(k == 1 for k in p_map.keys()):
        p = p_map[1]
        return -1 * math.log(1 - p) if 0 < p < 1 else None

    # General case: minimize squared error over available thresholds via binary search
    if not p_map:
            return None

    def p_ge_n(lmb: float, n: int) -> float:
        # P(X >= n) = 1 - e^-λ * sum_{k=0..n-1} λ^k/k!
        s = 0.0
        term = 1.0
        for k in range(0, n):
            if k > 0:
                term *= lmb / k
            s += term
        return 1.0 - math.exp(-lmb) * s

    low, high = 0.0, 15.0
    for _ in range(28):
        mid = (low + high) / 2.0
        # Compare mid vs mid+epsilon to choose direction by total error derivative sign
        def total_err(lmb: float) -> float:
            e = 0.0
            for n, p in p_map.items():
                if not (0 < p < 1):
                    continue
                e += (p_ge_n(lmb, n) - p) ** 2
            return e
        e_mid = total_err(mid)
        e_hi = total_err(mid + 0.25)
        if e_hi < e_mid:
                low = mid
            else:
                high = mid
    return (low + high) / 2.0

def _compute_fantasy_points(projections: Dict[str, float]) -> float:
    return _compute_points_with_profile(projections, ppr_points=0.5, pass_td_points=4.0)

def _compute_points_with_profile(
    projections: Dict[str, float], *, ppr_points: float, pass_td_points: float
) -> float:
    points = 0.0
    # Yardage
    if "pass_yds" in projections:
        points += projections["pass_yds"] * 0.04
    if "rush_yds" in projections:
        points += projections["rush_yds"] * 0.1
    if "rec_yds" in projections:
        points += projections["rec_yds"] * 0.1
    # Receptions
    if "receptions" in projections:
        points += projections["receptions"] * ppr_points
    # Touchdowns
    if "pass_tds" in projections:
        points += projections["pass_tds"] * pass_td_points
    if "rush_tds" in projections:
        points += projections["rush_tds"] * 6.0
    if "rec_tds" in projections:
        points += projections["rec_tds"] * 6.0
    # If no explicit rush/rec TDs, use generic or Anytime TD as non-passing TD estimate
    if "rush_tds" not in projections and "rec_tds" not in projections:
        if "tds" in projections:
            points += projections["tds"] * 6.0
        elif "any_td_lambda" in projections:
            points += projections["any_td_lambda"] * 6.0
    # Turnovers
    if "pass_ints" in projections:
        points += projections["pass_ints"] * (-2.0)
    return round(points, 1)

def _ypr_baseline_for_position(position: str) -> float:
    pos = (position or "").upper()
    if pos == "WR":
        return 12.0
    if pos == "TE":
        return 10.0
    if pos == "RB":
        return 7.0
    return 11.0

def _infer_receptions_or_yards(player_obj: Dict[str, Any]) -> None:
    """If exactly one of receptions/rec_yds is present, infer the other using a position YPR baseline.

    Adds flags under inputs to indicate inference and baseline used. Clamps to reasonable ranges.
    """
    projections = player_obj.get("projections", {})
    inputs = player_obj.get("inputs", {})
    position = player_obj.get("position", "")
    ypr = _ypr_baseline_for_position(position)

    has_rec_yards = "rec_yds" in projections and isinstance(projections.get("rec_yds"), (int, float))
    has_receptions = "receptions" in projections and isinstance(projections.get("receptions"), (int, float))

    # Only infer when exactly one is present
    if has_rec_yards and not has_receptions:
        try:
            rec_yds = float(projections["rec_yds"]) if projections["rec_yds"] is not None else None
            if rec_yds is not None and rec_yds > 0 and ypr > 0:
                est_rec = rec_yds / ypr
                # Clamp and round
                est_rec = max(0.5, min(12.0, est_rec))
                projections["receptions"] = round(est_rec, 1)
                r_in = inputs.setdefault("Receptions", {})
                r_in["inferred"] = True
                r_in["ypr_used"] = ypr
                r_in["from_rec_yds"] = rec_yds
                player_obj["inputs"] = inputs
        except Exception:
            pass
    elif has_receptions and not has_rec_yards:
        try:
            recs = float(projections["receptions"]) if projections["receptions"] is not None else None
            if recs is not None and recs > 0 and ypr > 0:
                est_yds = recs * ypr
                # Clamp and round
                est_yds = max(5.0, min(200.0, est_yds))
                projections["rec_yds"] = round(est_yds, 1)
                y_in = inputs.setdefault("Reception Yards", {})
                y_in["inferred"] = True
                y_in["ypr_used"] = ypr
                y_in["from_receptions"] = recs
                player_obj["inputs"] = inputs
        except Exception:
            pass

def _extract_player_projections(player_payload: Dict[str, Any]) -> Dict[str, Any] | None:
    lines = player_payload.get("lines", {})
    metrics = player_payload.get("metrics", {})
    market = player_payload.get("market", "")

    projections: Dict[str, float] = {}
    inputs: Dict[str, Any] = {}

    if market in ("Pass Yards", "Reception Yards", "Rush Yards"):
        stat_key = {
            "Pass Yards": "pass_yds",
            "Reception Yards": "rec_yds",
            "Rush Yards": "rush_yds",
        }[market]
        line_key, details = _select_primary_line({k: {"sportsbooks": v} for k, v in lines.items()})
        if line_key and details:
            try:
                projection_line = float(line_key)
                projections[stat_key] = projection_line
                inputs[market] = {
                    "line": projection_line,
                    "avg_over": details.get("avg_over"),
                    "avg_under": details.get("avg_under"),
                    "books": details.get("books_count"),
                }
            except Exception:
                pass

    elif market == "Receptions":
        line_key, details = _select_primary_line({k: {"sportsbooks": v} for k, v in lines.items()})
        if line_key and details:
            try:
                projection_line = float(line_key)
                projections["receptions"] = projection_line
                inputs[market] = {
                    "line": projection_line,
                    "avg_over": details.get("avg_over"),
                    "avg_under": details.get("avg_under"),
                    "books": details.get("books_count"),
                }
            except Exception:
                pass

    # Attempts/completions counts (store for knowledge, not used in fantasy total)
    elif market in ("Pass Attempts", "Pass Completions", "Rush Attempts"):
        stat_key = {
            "Pass Attempts": "pass_attempts",
            "Pass Completions": "pass_completions",
            "Rush Attempts": "rush_attempts",
        }[market]
        line_key, details = _select_primary_line({k: {"sportsbooks": v} for k, v in lines.items()})
        if line_key and details:
            try:
                projection_line = float(line_key)
                projections[stat_key] = projection_line
                inputs[market] = {
                    "line": projection_line,
                    "avg_over": details.get("avg_over"),
                    "avg_under": details.get("avg_under"),
                    "books": details.get("books_count"),
                }
            except Exception:
                pass

    # Longest markets (store for boom/bust, not used in fantasy total)
    elif market in ("Longest Pass Completion", "Longest Reception", "Longest Rush"):
        stat_key = {
            "Longest Pass Completion": "longest_pass_completion",
            "Longest Reception": "longest_reception",
            "Longest Rush": "longest_rush",
        }[market]
        line_key, details = _select_primary_line({k: {"sportsbooks": v} for k, v in lines.items()})
        if line_key and details:
            try:
                projection_line = float(line_key)
                projections[stat_key] = projection_line
                inputs[market] = {
                    "line": projection_line,
                    "avg_over": details.get("avg_over"),
                    "avg_under": details.get("avg_under"),
                    "books": details.get("books_count"),
                }
            except Exception:
                pass

    elif market in ("Pass Touchdowns", "Reception Touchdowns", "Rush Touchdowns", "Pass Intercepts", "Touchdowns"):
        # Collect available thresholds beyond just 0.5/1.5/2.5
        p_map: Dict[int, float] = {}
        for lk, m in metrics.items():
            try:
                # Normalize like '0.5' -> 1, '1.5' -> 2, '2.5' -> 3, etc.
                n = int(float(lk) + 0.5)
            except Exception:
                continue
            p = _extract_fair_prob_from_metrics(m, "over")
            if p is None:
                continue
            p_map[n] = p
        lam = _fit_poisson_lambda(p_map)
        if lam is not None:
            if market == "Pass Touchdowns":
                projections["pass_tds"] = lam
            elif market == "Reception Touchdowns":
                projections["rec_tds"] = lam
            elif market == "Rush Touchdowns":
                projections["rush_tds"] = lam
            elif market == "Pass Intercepts":
                projections["pass_ints"] = lam
            elif market == "Touchdowns":
                projections["tds"] = lam
            inputs[market] = {
                "p_over_0_5": p_map.get(1),
                "p_over_1_5": p_map.get(2),
                "lambda": lam,
                "p_2_plus": 1 - math.exp(-lam) * (1 + lam),
            }

    elif market == "Anytime Touchdown Scorer":
        pk_metrics = metrics.get("pk") or {}
        # Preferred: de‑vigged fair prob from yes/no metrics
        p_yes = _extract_fair_prob_from_metrics(pk_metrics, "yes")
        # Fallback: if no 'no' side (common), approximate using avg YES implied probability
        if (p_yes is None or not (0 < p_yes < 1)) and isinstance(pk_metrics.get("yes"), dict):
            avg_yes_price = pk_metrics["yes"].get("avg_price")
            if isinstance(avg_yes_price, (int, float)):
                try:
                    p_yes = american_to_prob(avg_yes_price)
                except Exception:
                    p_yes = None
        if p_yes is not None and 0 < p_yes < 1:
            lam = -1 * math.log(1 - p_yes)
                    projections["any_td_prob"] = p_yes
            projections["any_td_lambda"] = lam
            # Add average YES price for frontend display (American odds)
            try:
                avg_yes_price = (pk_metrics.get("yes") or {}).get("avg_price")
                if isinstance(avg_yes_price, (int, float)):
                    projections["any_td_avg_price"] = int(avg_yes_price)
            except Exception:
                pass
            inputs[market] = {"p_any": p_yes, "lambda": lam, "p_2_plus": 1 - math.exp(-lam) * (1 + lam)}

    if not projections:
        return None

    fantasy_points = _compute_fantasy_points(projections)
        return {
            "projections": projections,
            "inputs": inputs,
            "fantasy_points_half_ppr_4pt": fantasy_points,
    }

def _extract_event_consensus_lines(event_props: Dict[str, Any]) -> Dict[str, Any]:
    """Extract consensus event totals and home spread from raw event odds.

    - total: mode of totals points across books within price band (uses Over outcomes)
    - home_spread: mode of home team spread point across books within price band
    """
    home = event_props.get("home_team")
    total_counts: Dict[float, int] = {}
    spread_counts: Dict[float, int] = {}

    for bm in event_props.get("bookmakers", []):
        for m in bm.get("markets", []):
            key = m.get("key")
            if key == "totals":
                # Count by point where Over is priced within band (Under typically shares same point)
                for oc in m.get("outcomes", []):
                    try:
                        n = (oc.get("name") or "").strip().lower()
                        if n != "over":
                            continue
                        price = oc.get("price")
                        if price is None or not _is_valid_price(price):
                            continue
                        pt = float(oc.get("point"))
                        total_counts[pt] = total_counts.get(pt, 0) + 1
                    except Exception:
                        continue
            elif key == "spreads":
                for oc in m.get("outcomes", []):
                    try:
                        team = oc.get("name") or ""
                        if team != home:
                            continue
                        price = oc.get("price")
                        if price is None or not _is_valid_price(price):
                            continue
                        pt = float(oc.get("point"))
                        spread_counts[pt] = spread_counts.get(pt, 0) + 1
                    except Exception:
                        continue

    total = None
    if total_counts:
        total = max(total_counts.items(), key=lambda kv: kv[1])[0]
    home_spread = None
    if spread_counts:
        home_spread = max(spread_counts.items(), key=lambda kv: kv[1])[0]

    return {"total": total, "home_spread": home_spread}

def _parse_commence_dt(commence_time: str | None) -> datetime | None:
    if not commence_time:
        return None
    try:
        return datetime.fromisoformat(str(commence_time).replace("Z", "+00:00"))
    except Exception:
    return None

def _labor_day_thursday_anchor(year: int) -> datetime:
    """Return NFL Week 1 anchor: Thursday after Labor Day (first Monday in September)."""
    # Find Labor Day (first Monday of September)
    sep1 = datetime(year, 9, 1, 0, 0, 0, tzinfo=timezone.utc)
    # weekday(): Monday=0 ... Sunday=6
    offset_to_monday = (0 - sep1.weekday()) % 7
    labor_day = sep1 + timedelta(days=offset_to_monday)
    # Thursday after Labor Day
    return labor_day + timedelta(days=3)

def _nfl_season_week(dt: datetime | None) -> tuple[str, str]:
    """Compute NFL season year and week number.

    - Week 1 starts on the Thursday after Labor Day of the season year.
    - Weeks run Thu→Wed (we use next Thu 00:00 boundary).
    - Dates Jan–Aug belong to prior season.
    """
    if dt is None:
        now_ = datetime.now(timezone.utc)
        dt = now_

    # Determine season year
    if dt.month >= 9:
        season_year = dt.year
        anchor = _labor_day_thursday_anchor(season_year)
        if dt < anchor:
            season_year -= 1
            anchor = _labor_day_thursday_anchor(season_year)
    else:
        season_year = dt.year - 1
        anchor = _labor_day_thursday_anchor(season_year)

    # Compute week index (1-based)
    delta_days = (dt - anchor).total_seconds() / 86400.0
    week = int(delta_days // 7) + 1
    if week < 1:
        week = 1
    return str(season_year), f"{week:02d}"

def maybe_freeze_player_projection(projection: Dict[str, Any], pipe) -> None:
    """If kickoff is within 15 minutes, write a finalized weekly copy and a finalized marker.

    - Final key: nfl:proj_final:{season}:{week}:{player_id}
    - Marker:     nfl:finalized:{event_id}:{player_id} (TTL ~10 days)
    """
    commence_time = projection.get("commence_time")
    cdt = _parse_commence_dt(commence_time)
    if cdt is None:
        return
    now_ = datetime.now(cdt.tzinfo)
    delta_sec = (cdt - now_).total_seconds()
    if delta_sec < 0 or delta_sec > 15 * 60:
        # Only freeze in the last 15 minutes before kickoff
        return

    season, week = _nfl_season_week(cdt)
    player_id = projection.get("player_id", "")
    event_id = projection.get("event_id", "")

    # Marker to prevent repeated work (ok if overwritten)
    marker_key = f"nfl:finalized:{event_id}:{player_id}"
    try:
        pipe.set(marker_key, "1")
        pipe.expire(marker_key, 10 * 24 * 3600)
    except Exception:
        pass

    # Final snapshot (closing lines at kickoff window)
    import json
    final_key = f"nfl:proj_final:{season}:{week}:{player_id}"
    final_obj = dict(projection)
    final_obj["status"] = "final"
    final_obj["finalized_at"] = now_iso()
    try:
        pipe.set(final_key, json.dumps(final_obj))
        pipe.expire(final_key, 10 * 24 * 3600)
    except Exception:
        pass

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


def normalize_player_props(
    ing: BaseIngestor,
    event_props: Dict[str, Any],
    player_cache: Dict[str, Dict]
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

                # In‑memory lookup — no Redis call here
                res = player_cache.get(normalize_name(player_name))
                if not res:
                    continue

                pid = res["player_id"]
                team = res.get("team_abbr")
                side = _side_name_for(mkey, oc.get("name", ""))
                line = _ensure_line_key(oc.get("point")) if side in ("over", "under") else "pk"
                price = oc.get("price")
                if price is None:
                    continue

                market_bucket = grouped.setdefault(display, {})
                player_bucket = market_bucket.setdefault(str(pid), {
                    "market": display,
                    "description": res.get("full_name") or player_name,
                    "player_id": pid,
                    "team": team,
                    "headshot_url": res.get("headshot_url"),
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
def compute_player_projections(prop_payloads: List[Dict[str, Any]], player_cache: Dict[str, Dict]) -> List[Dict[str, Any]]:
    """Aggregate per-player projections across markets and enrich with player metadata."""
    by_player: Dict[str, Dict[str, Any]] = {}
    for payload in prop_payloads:
        pid = payload.get("player_id")
        if not pid:
            continue
        name = payload.get("description", "")
        meta = player_cache.get(normalize_name(name), {}) if isinstance(player_cache, dict) else {}

        proj = _extract_player_projections(payload)
        if not proj:
            continue

        if pid not in by_player:
            by_player[pid] = {
                "player_id": pid,
                "full_name": meta.get("full_name", name),
                "position": meta.get("position", ""),
                "team_abbr": payload.get("team", meta.get("team_abbr", "")),
                "team_id": meta.get("team_id", ""),
                "team_name": meta.get("team_name", ""),
                "sleeper_id": meta.get("sleeper_id", ""),
                "espn_id": meta.get("espn_id", ""),
                "yahoo_id": meta.get("yahoo_id", ""),
                "headshot_url": meta.get("headshot_url", ""),
                "event_id": payload.get("event_id", ""),
                "home_team": payload.get("home_team", ""),
                "away_team": payload.get("away_team", ""),
                "commence_time": payload.get("commence_time", ""),
                "projections": {},
                "inputs": {},
                "fantasy_points_half_ppr_4pt": 0.0,
            }

        agg = by_player[pid]
        agg["projections"].update(proj["projections"])  # merge
        agg["inputs"].update(proj["inputs"])            # merge

    out: List[Dict[str, Any]] = []
    for p in by_player.values():
        proj = p.get("projections", {})
        # Infer receptions or yards if the pair is partially missing
        _infer_receptions_or_yards(p)
        proj = p.get("projections", {})  # refresh after inference
        # default
        p["fantasy_points_half_ppr_4pt"] = _compute_points_with_profile(proj, ppr_points=0.5, pass_td_points=4.0)
        # additional profiles
        p["fantasy_points_half_ppr_6pt"] = _compute_points_with_profile(proj, ppr_points=0.5, pass_td_points=6.0)
        p["fantasy_points_full_ppr_4pt"] = _compute_points_with_profile(proj, ppr_points=1.0, pass_td_points=4.0)
        p["fantasy_points_full_ppr_6pt"] = _compute_points_with_profile(proj, ppr_points=1.0, pass_td_points=6.0)
        p["fantasy_points_standard_4pt"] = _compute_points_with_profile(proj, ppr_points=0.0, pass_td_points=4.0)
        p["fantasy_points_standard_6pt"] = _compute_points_with_profile(proj, ppr_points=0.0, pass_td_points=6.0)
        lam = p.get("projections", {}).get("any_td_lambda") or p.get("projections", {}).get("tds")
        if isinstance(lam, (int, float)) and lam > 0:
            p.setdefault("projections", {})["td_2plus_prob"] = 1 - math.exp(-lam) * (1 + lam)
        out.append(p)
    return out

def store_player_projection(projection: Dict[str, Any], pipe) -> None:
    import json
    commence_time = projection.get("commence_time")
    try:
        commence_dt = datetime.fromisoformat(str(commence_time).replace("Z", "+00:00"))
        ttl = int((commence_dt - datetime.now(commence_dt.tzinfo)).total_seconds()) + 86400
        ttl = max(3600, ttl)
    except Exception:
        ttl = 86400

    event_id = projection.get("event_id", "")
    player_id = projection.get("player_id", "")
    pos = projection.get("position", "") or "NA"
    team_abbr = projection.get("team_abbr", "") or "NA"
    team_id = projection.get("team_id", "") or "NA"
    sleeper_id = projection.get("sleeper_id", "") or "NA"
    espn_id = projection.get("espn_id", "") or "NA"
    yahoo_id = projection.get("yahoo_id", "") or "NA"

    key = f"nfl:proj:{event_id}:{player_id}:{pos}:{team_abbr}:{team_id}:{sleeper_id}:{espn_id}:{yahoo_id}"
    # Ensure we include event and home/away context in the stored blob
    projection.setdefault("event_id", event_id)
    projection.setdefault("home_team", projection.get("home_team", ""))
    projection.setdefault("away_team", projection.get("away_team", ""))
    pipe.set(key, json.dumps(projection))
    pipe.expire(key, ttl)

def build_and_store_rankcache(
    projections: List[Dict[str, Any]],
    pipe,
    ttl_seconds: int,
    event_id: str,
    top_n: int = 300,
) -> None:
    import json

    if not projections:
        return

    # Profiles and the associated projection field to sort by
    profile_to_field = {
        "half_ppr_4pt": "fantasy_points_half_ppr_4pt",
        "half_ppr_6pt": "fantasy_points_half_ppr_6pt",
        "full_ppr_4pt": "fantasy_points_full_ppr_4pt",
        "full_ppr_6pt": "fantasy_points_full_ppr_6pt",
        "standard_4pt": "fantasy_points_standard_4pt",
        "standard_6pt": "fantasy_points_standard_6pt",
    }

    # Bucket projections by position
    by_pos: Dict[str, List[Dict[str, Any]]] = {"QB": [], "RB": [], "WR": [], "TE": []}
    for p in projections:
        pos = (p.get("position") or "").upper()
        if pos in by_pos:
            by_pos[pos].append(p)

    # Build FLEX (RB + WR + TE)
    flex = (by_pos.get("RB", []) + by_pos.get("WR", []) + by_pos.get("TE", []))

    def make_member_key(p: Dict[str, Any]) -> str:
        ev_id = p.get("event_id") or event_id
        pid = p.get("player_id", "")
        pos = p.get("position", "") or "NA"
        team_abbr = p.get("team_abbr", "") or "NA"
        team_id = p.get("team_id", "") or "NA"
        sleeper_id = p.get("sleeper_id", "") or "NA"
        espn_id = p.get("espn_id", "") or "NA"
        yahoo_id = p.get("yahoo_id", "") or "NA"
        return f"nfl:proj:{ev_id}:{pid}:{pos}:{team_abbr}:{team_id}:{sleeper_id}:{espn_id}:{yahoo_id}"

    def serialize_item(p: Dict[str, Any], score_field: str) -> Dict[str, Any]:
        return {
            "player_id": p.get("player_id"),
            "full_name": p.get("full_name"),
            "position": p.get("position"),
            "team_abbr": p.get("team_abbr"),
            "team_id": p.get("team_id"),
            "headshot_url": p.get("headshot_url"),
            "event_id": p.get("event_id"),
            "home_team": p.get("home_team"),
            "away_team": p.get("away_team"),
            "commence_time": p.get("commence_time"),
            "event_total": p.get("event_total"),
            "home_spread": p.get("home_spread"),
            "score": p.get(score_field, 0.0),
            "proj_key": make_member_key(p),
        }

    positions = {
        "QB": by_pos.get("QB", []),
        "RB": by_pos.get("RB", []),
        "WR": by_pos.get("WR", []),
        "TE": by_pos.get("TE", []),
        "FLEX": flex,
    }

    def _is_minimal_projection(p: Dict[str, Any]) -> bool:
        proj = p.get("projections", {}) or {}
        core = ("pass_yds" in proj) or ("pass_tds" in proj) or ("rush_yds" in proj) or ("rec_yds" in proj) or ("receptions" in proj)
        any_only = ("any_td_lambda" in proj) and not core
        return any_only

    def _dedupe_by_player(plist: List[Dict[str, Any]], score_field: str) -> List[Dict[str, Any]]:
        best: Dict[str, Dict[str, Any]] = {}
        for p in plist:
            pid = str(p.get("player_id", ""))
            if not pid:
                continue
            score = p.get(score_field, 0.0) or 0.0
            minimal = _is_minimal_projection(p)
            completeness = len((p.get("projections", {}) or {}))
            ct = p.get("commence_time") or ""
            key = (minimal, -completeness, -float(score), ct)
            prev = best.get(pid)
            if prev is None:
                best[pid] = p
            else:
                prev_score = prev.get(score_field, 0.0) or 0.0
                prev_minimal = _is_minimal_projection(prev)
                prev_completeness = len((prev.get("projections", {}) or {}))
                prev_ct = prev.get("commence_time") or ""
                # Prefer non-minimal over minimal; else higher completeness; else higher score; else later commence_time
                replace = False
                if prev_minimal and not minimal:
                    replace = True
                elif prev_minimal == minimal:
                    if completeness > prev_completeness:
                        replace = True
                    elif completeness == prev_completeness:
                        if score > prev_score:
                            replace = True
                        elif score == prev_score and ct > prev_ct:
                            replace = True
                if replace:
                    best[pid] = p
        return list(best.values())

    for profile, score_field in profile_to_field.items():
        for pos_name, plist in positions.items():
            if not plist:
                # Write an empty list so frontend can still GET
                cache_key = f"nfl:rankcache:{event_id}:{profile}:{pos_name}"
                pipe.set(cache_key, "[]")
                pipe.expire(cache_key, ttl_seconds)
                continue

            # De-duplicate by player_id, preferring richer projections
            uniq_list = _dedupe_by_player(plist, score_field)
            sorted_list = sorted(uniq_list, key=lambda p: p.get(score_field, 0.0), reverse=True)
            trimmed = sorted_list[:top_n]
            payload = [serialize_item(p, score_field) for p in trimmed]
            cache_key = f"nfl:rankcache:{event_id}:{profile}:{pos_name}"
            pipe.set(cache_key, json.dumps(payload))
            pipe.expire(cache_key, ttl_seconds)
# --------------- Per-event processing (with Redis pipeline) ---------------
def process_event(
    e: Dict[str, Any],
    ing: BaseIngestor,
    player_cache: Dict[str, Dict]
) -> Tuple[str, int, int, int]:
    """Process a single event: fetch odds, normalize, compute projections, and store in Redis."""
    eid = e["id"]
    event_odds = fetch_event_odds(eid)

    game_payloads = normalize_game_markets(ing, event_odds)
    prop_payloads = normalize_player_props(ing, event_odds, player_cache)
    projections = compute_player_projections(prop_payloads, player_cache)
    # Attach event-level context (total, spread) to each projection for downstream ranking/UX
    ev_ctx = _extract_event_consensus_lines(event_odds)
    for proj in projections:
        proj["event_total"] = ev_ctx.get("total")
        proj["home_spread"] = ev_ctx.get("home_spread")

    with ing.pipeline() as pipe:
        for p in game_payloads:
            ing.store_game_market(p, pipe=pipe)
        for p in prop_payloads:
            ing.store_player_prop(p, pipe=pipe)
        for proj in projections:
            store_player_projection(proj, pipe=pipe)
            # If within 15 minutes of kickoff, write a finalized weekly copy
            maybe_freeze_player_projection(proj, pipe=pipe)
        # Build and store rankcache blobs for fast frontend reads (same TTL as projections)
        # Compute TTL from the first projection's commence_time; fallback to 24h
        ttl_seconds = 86400
        if projections:
            try:
                ct = projections[0].get("commence_time")
                if ct:
                    cdt = datetime.fromisoformat(str(ct).replace("Z", "+00:00"))
                    ttl_seconds = int((cdt - datetime.now(cdt.tzinfo)).total_seconds()) + 86400
                    ttl_seconds = max(3600, ttl_seconds)
            except Exception:
                ttl_seconds = 86400
        build_and_store_rankcache(projections, pipe=pipe, ttl_seconds=ttl_seconds, event_id=eid)

    return eid, len(game_payloads), len(prop_payloads), len(projections)


def run(hours_ahead: int, workers: int):
    """Main runner for this sport ingestor."""
    ing = BaseIngestor(SPORT_CODE, VENDOR_SPORT_KEY)
    events = fetch_events(hours_ahead)

    # ✅ Preload player cache once for the whole run (1 GET instead of thousands)
    player_cache = _load_cache_or_warm(SPORT_CODE)

    logger.info("NFL events in next %sh: %s", hours_ahead, len(events))
    if not events:
        return

    all_projections: List[Dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = { ex.submit(process_event, e, ing, player_cache): e["id"] for e in events }
        for fut in concurrent.futures.as_completed(futs):
            eid = futs[fut]
            try:
                _eid, g, p, proj = fut.result()
                logger.info("Event %s stored: %s game markets, %s player props, %s projections", _eid, g, p, proj)
                # Fetch just-written projections for this event to include in GLOBAL cache without extra reads
                # We already have them returned as count only; instead accumulate during process_event if needed.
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

    # Build GLOBAL and WEEK rankcache using a fresh pass that recomputes projections from props in-memory
    # Fetch events again to aggregate projections without Redis reads
    try:
        evs = events
        if evs:
            for e in evs:
                try:
                    odds = fetch_event_odds(e["id"])
                    props = normalize_player_props(ing, odds, player_cache)
                    projs = compute_player_projections(props, player_cache)
                    # Attach event totals/spread and freeze finals as needed
                    ev_ctx = _extract_event_consensus_lines(odds)
                    for proj in projs:
                        proj["event_total"] = ev_ctx.get("total")
                        proj["home_spread"] = ev_ctx.get("home_spread")
                    # No pipe here; just aggregate for GLOBAL cache
                    all_projections.extend(projs)
                except Exception:
                    continue
        # Compute TTL based on the earliest commence time among projections
        ttl_seconds = 86400
        min_ct = None
        for p in all_projections:
            ct = p.get("commence_time")
            if not ct:
                continue
            try:
                dt = datetime.fromisoformat(str(ct).replace("Z", "+00:00"))
                if min_ct is None or dt < min_ct:
                    min_ct = dt
            except Exception:
                pass
        if min_ct is not None:
            ttl_seconds = max(3600, int((min_ct - datetime.now(min_ct.tzinfo)).total_seconds()) + 86400)

        with ing.pipeline() as pipe:
            # Use a synthetic event id 'GLOBAL'
            build_and_store_rankcache(all_projections, pipe=pipe, ttl_seconds=ttl_seconds, event_id="GLOBAL")
            # Also build WEEK caches by deriving season/week from commence_time
            week_buckets: Dict[tuple[str,str], List[Dict[str, Any]]] = {}
            for p in all_projections:
                dt = _parse_commence_dt(p.get("commence_time"))
                season, week = _nfl_season_week(dt)
                week_buckets.setdefault((season, week), []).append(p)
            for (season, week), plist in week_buckets.items():
                # TTL to next Thursday 00:00 UTC (start of next NFL week) or fallback 8 days
                try:
                    now_ = datetime.now(timezone.utc)
                    # Compute next Thursday 00:00 UTC
                    days_ahead = (3 - now_.weekday()) % 7  # Thursday = 3
                    next_thu = (now_ + timedelta(days=days_ahead)).replace(hour=0, minute=0, second=0, microsecond=0)
                    if next_thu <= now_:
                        next_thu = next_thu + timedelta(days=7)
                    ttl_week = max(3600, int((next_thu - now_).total_seconds()))
                except Exception:
                    ttl_week = 8 * 24 * 3600
                # Write per-profile per-position caches under WEEK namespace
                build_and_store_rankcache(plist, pipe=pipe, ttl_seconds=ttl_week, event_id=f"WEEK:{season}:{week}")
    except Exception as ex_:
        logger.exception("Error building GLOBAL rankcache: %s", ex_)


def main():
    ap = argparse.ArgumentParser(
        description="NFL odds ingestor (game lines + player props + metrics)"
    )
    ap.add_argument(
        "--hours",
        type=int,
        default=int(os.getenv("NFL_LOOKAHEAD_HOURS", "504"))
    )
    ap.add_argument(
        "--workers",
        type=int,
        default=int(os.getenv("NFL_WORKERS", "6"))
    )
    args = ap.parse_args()
    run(args.hours, args.workers)


if __name__ == "__main__":
    main()