#!/usr/bin/env python3
"""
Realtime in-house arbitrage worker.

This worker is designed to run on the VPS next to the odds SSE consumers. It
subscribes to odds update channels, recomputes only impacted event/market
scopes, and writes compact arb rows to Redis using the frontend's existing
arbs:* contract. Shadow mode remains the default so we can compare against the
vendor feed before flipping production.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import socket
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import redis
from dotenv import load_dotenv
from loguru import logger


# =============================================================================
# Defaults / Config
# =============================================================================

DEFAULT_SPORTS = ("nba", "mlb", "nhl", "wnba", "ufc")
DEFAULT_ENV_FILE = "/opt/oddsmash/.env"
DEFAULT_LOG_FILE = "/opt/oddsmash/logs/realtime_arb_worker.log"

DEFAULT_MIN_ROI_BPS = 25
DEFAULT_MAX_ROI_BPS = 5000
DEFAULT_MIN_AMERICAN_ODDS = -100000
DEFAULT_MAX_AMERICAN_ODDS = 100000
DEFAULT_LIVE_SELECTION_MAX_AGE_SEC = 120
DEFAULT_PREGAME_SELECTION_MAX_AGE_SEC = 900
DEFAULT_DEBOUNCE_MS = 200
DEFAULT_FULL_REBUILD_SEC = 60
DEFAULT_MGET_CHUNK_SIZE = 400
DEFAULT_DIFF_PUBLISH_LIMIT = 500
DEFAULT_ROW_PUBLISH_LIMIT = 250
DEFAULT_SCOPE_TTL_SEC = 6 * 60 * 60
DEFAULT_SHADOW_PREFIX = "arbs:v2"
DEFAULT_EXPAND_CAPPED_EVENTS = False
DEFAULT_MAX_OFFERS_PER_SIDE = 0
DEFAULT_MAX_PAIRS_PER_LINE = 0
DEFAULT_INJURY_ENRICHMENT = True
DEFAULT_INJURY_CACHE_REFRESH_SEC = 60

PREDICTION_BOOKS = {
    "kalshi",
    "polymarket",
    "polymarket-us",
    "predictit",
}

EXCHANGE_BOOKS = {
    "prophetx",
}

EXCLUDED_BOOKS_DEFAULT: Set[str] = set()

REGIONAL_BOOKS = {
    "betmgm-arizona",
    "betmgm-colorado",
    "betmgm-indiana",
    "betmgm-iowa",
    "betmgm-louisiana",
    "betmgm-michigan",
    "betmgm-new-jersey",
    "betmgm-pennsylvania",
    "betmgm-tennessee",
    "betmgm-virginia",
    "betmgm-west-virginia",
    "betmgm-wyoming",
    "caesars-arizona",
    "caesars-michigan",
    "caesars-virginia",
    "draftkings-arizona",
    "draftkings-michigan",
    "fanduel-arizona",
    "fanduel-michigan",
    "hardrockindiana",
    "hard-rock-arizona",
    "hard-rock-illinois",
    "hard-rock-indiana",
    "hard-rock-ohio",
    "hard-rock-tennessee",
    "hard-rock-virginia",
}

REGIONAL_BOOKS_DEFAULT: Set[str] = set()

LEAGUE_META = {
    "nba": {"id": "nba", "name": "NBA", "sport": "Basketball"},
    "wnba": {"id": "wnba", "name": "WNBA", "sport": "Basketball"},
    "mlb": {"id": "mlb", "name": "MLB", "sport": "Baseball"},
    "nhl": {"id": "nhl", "name": "NHL", "sport": "Hockey"},
    "ufc": {"id": "ufc", "name": "UFC", "sport": "MMA"},
    "nfl": {"id": "nfl", "name": "NFL", "sport": "Football"},
    "ncaaf": {"id": "ncaaf", "name": "NCAAF", "sport": "Football"},
    "ncaab": {"id": "ncaab", "name": "NCAAB", "sport": "Basketball"},
    "ncaabaseball": {"id": "ncaabaseball", "name": "NCAA Baseball", "sport": "Baseball"},
    "soccer_epl": {"id": "soccer_epl", "name": "EPL", "sport": "Soccer"},
    "soccer_laliga": {"id": "soccer_laliga", "name": "La Liga", "sport": "Soccer"},
    "soccer_ligue1": {"id": "soccer_ligue1", "name": "Ligue 1", "sport": "Soccer"},
    "soccer_mls": {"id": "soccer_mls", "name": "MLS", "sport": "Soccer"},
    "soccer_ucl": {"id": "soccer_ucl", "name": "Champions League", "sport": "Soccer"},
    "soccer_uel": {"id": "soccer_uel", "name": "Europa League", "sport": "Soccer"},
    "soccer_fifa_world_cup": {"id": "soccer_fifa_world_cup", "name": "FIFA World Cup", "sport": "Soccer"},
    "tennis_atp": {"id": "tennis_atp", "name": "ATP", "sport": "Tennis"},
    "tennis_challenger": {"id": "tennis_challenger", "name": "Challenger", "sport": "Tennis"},
    "tennis_itf_men": {"id": "tennis_itf_men", "name": "ITF Men", "sport": "Tennis"},
    "tennis_itf_women": {"id": "tennis_itf_women", "name": "ITF Women", "sport": "Tennis"},
    "tennis_utr_men": {"id": "tennis_utr_men", "name": "UTR Men", "sport": "Tennis"},
    "tennis_utr_women": {"id": "tennis_utr_women", "name": "UTR Women", "sport": "Tennis"},
    "tennis_wta": {"id": "tennis_wta", "name": "WTA", "sport": "Tennis"},
}


def _csv_set(value: Optional[str], default: Set[str]) -> Set[str]:
    if not value:
        return set(default)
    return {item.strip().lower() for item in value.split(",") if item.strip()}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    raw = (os.getenv(name) or "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "y", "on"}


@dataclass(frozen=True)
class Config:
    sports: Tuple[str, ...]
    shadow: bool
    dry_run: bool
    min_roi_bps: int
    max_roi_bps: int
    min_american_odds: int
    max_american_odds: int
    live_selection_max_age_sec: int
    pregame_selection_max_age_sec: int
    debounce_ms: int
    full_rebuild_sec: int
    mget_chunk_size: int
    diff_publish_limit: int
    row_publish_limit: int
    scope_ttl_sec: int
    expand_capped_events: bool
    max_offers_per_side: int
    max_pairs_per_line: int
    excluded_books: Set[str]
    regional_books: Set[str]
    shadow_prefix: str
    worker_id: str
    injury_enrichment: bool
    injury_cache_refresh_sec: int

    @property
    def key_prefix(self) -> str:
        return self.shadow_prefix if self.shadow else "arbs"

    @property
    def rows_key(self) -> str:
        return f"{self.key_prefix}:rows" if self.shadow else "arbs:rows"

    @property
    def checksum_key(self) -> str:
        return f"{self.key_prefix}:cs" if self.shadow else "arbs:cs"

    @property
    def seen_key(self) -> str:
        return f"{self.key_prefix}:seen" if self.shadow else "arbs:seen"

    @property
    def version_key(self) -> str:
        return f"{self.key_prefix}:v" if self.shadow else "arbs:v"

    @property
    def sort_all_key(self) -> str:
        return f"{self.key_prefix}:sort:roi" if self.shadow else "arbs:sort:roi"

    @property
    def sort_live_key(self) -> str:
        return f"{self.key_prefix}:sort:roi:live" if self.shadow else "arbs:sort:roi:live"

    @property
    def sort_pregame_key(self) -> str:
        return f"{self.key_prefix}:sort:roi:pregame" if self.shadow else "arbs:sort:roi:pregame"

    @property
    def by_event_prefix(self) -> str:
        return f"{self.key_prefix}:by_event:" if self.shadow else "arbs:by_event:"

    @property
    def scope_prefix(self) -> str:
        return f"{self.key_prefix}:scope:"

    @property
    def scopes_key(self) -> str:
        return f"{self.key_prefix}:scopes"

    @property
    def idx_eid_key(self) -> str:
        return f"{self.key_prefix}:idx:eid" if self.shadow else "arbs:idx:eid"

    @property
    def is_live_key(self) -> str:
        return f"{self.key_prefix}:is_live" if self.shadow else "arbs:is_live"

    @property
    def publish_channel(self) -> str:
        return f"pub:{self.key_prefix}" if self.shadow else "pub:arbs"

    @property
    def stats_key(self) -> str:
        return f"{self.key_prefix}:stats:latest" if self.shadow else "arbs:stats:latest"

    @property
    def shard_stats_key(self) -> Optional[str]:
        if not self.worker_id:
            return None
        return f"{self.key_prefix}:stats:{self.worker_id}"


@dataclass(frozen=True)
class Scope:
    sport: str
    event_id: str
    market: str

    @property
    def redis_key(self) -> str:
        return f"odds:{self.sport}:{self.event_id}:{self.market}"


@dataclass
class Offer:
    book: str
    book_canonical: str
    side: str
    line: float
    american: int
    decimal: float
    selection: Dict[str, Any]
    selection_key: str


@dataclass
class Group:
    sport: str
    event_id: str
    market: str
    entity_key: str
    entity_label: str
    entity_id: Optional[str]
    entity_type: Optional[str]
    event: Dict[str, Any]
    lines: Dict[float, Dict[str, List[Offer]]]


@dataclass
class InjuryIndexCache:
    loaded_at: float = 0.0
    players: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    by_name: Dict[str, str] = field(default_factory=dict)
    by_odds_id: Dict[str, str] = field(default_factory=dict)
    by_external_id: Dict[str, str] = field(default_factory=dict)


RUNNING = True


# =============================================================================
# Utility
# =============================================================================

def setup_logging(log_file: str) -> None:
    logger.remove()
    logger.add(lambda msg: print(msg, end=""), level=os.getenv("ARB_LOG_LEVEL", "INFO"))
    try:
        logger.add(log_file, rotation="25 MB", retention="14 days", level=os.getenv("ARB_LOG_LEVEL", "INFO"))
    except Exception as exc:
        logger.warning(f"Could not attach file logger at {log_file}: {exc}")


def get_redis_client() -> redis.Redis:
    use_upstash = _env_bool("ARB_REDIS_USE_UPSTASH", False)
    rest_url = os.environ.get("UPSTASH_REDIS_REST_URL") or os.environ.get("KV_REST_API_URL")
    token = os.environ.get("UPSTASH_REDIS_REST_TOKEN") or os.environ.get("KV_REST_API_TOKEN")
    host = os.environ.get("ARB_REDIS_HOST") or os.environ.get("REDIS_HOST") or "127.0.0.1"
    port = int(os.environ.get("ARB_REDIS_PORT") or os.environ.get("REDIS_PORT") or "6379")
    password = os.environ.get("ARB_REDIS_PASSWORD") or os.environ.get("REDIS_PASSWORD")
    ssl = _env_bool("ARB_REDIS_SSL", False)

    if use_upstash and rest_url and token:
        host = rest_url.replace("https://", "").replace("http://", "").split("/")[0].split(":")[0]
        password = token
        ssl = True

    return redis.Redis(
        host=host,
        port=port,
        password=password,
        ssl=ssl,
        decode_responses=True,
        socket_connect_timeout=float(os.getenv("REDIS_SOCKET_CONNECT_TIMEOUT", "5")),
        socket_timeout=float(os.getenv("REDIS_SOCKET_TIMEOUT", "15")),
        health_check_interval=int(os.getenv("REDIS_HEALTH_CHECK_INTERVAL", "30")),
    )


def build_config(args: argparse.Namespace) -> Config:
    sports_raw = args.sports or os.getenv("ARB_SPORTS") or ",".join(DEFAULT_SPORTS)
    sports = tuple(s.strip().lower() for s in sports_raw.split(",") if s.strip())
    shadow = not args.production and not _env_bool("ARB_WRITE_PRODUCTION", False)
    shadow_prefix = (os.getenv("ARB_SHADOW_PREFIX") or DEFAULT_SHADOW_PREFIX).strip().rstrip(":")
    if shadow and shadow_prefix == "arbs":
        raise ValueError("ARB_SHADOW_PREFIX cannot be arbs because that is the production prefix.")

    return Config(
        sports=sports,
        shadow=shadow,
        dry_run=args.dry_run,
        min_roi_bps=_env_int("ARB_MIN_ROI_BPS", DEFAULT_MIN_ROI_BPS),
        max_roi_bps=_env_int("ARB_MAX_ROI_BPS", DEFAULT_MAX_ROI_BPS),
        min_american_odds=_env_int("ARB_MIN_AMERICAN_ODDS", DEFAULT_MIN_AMERICAN_ODDS),
        max_american_odds=_env_int("ARB_MAX_AMERICAN_ODDS", DEFAULT_MAX_AMERICAN_ODDS),
        live_selection_max_age_sec=_env_int("ARB_LIVE_SELECTION_MAX_AGE_SEC", DEFAULT_LIVE_SELECTION_MAX_AGE_SEC),
        pregame_selection_max_age_sec=_env_int("ARB_PREGAME_SELECTION_MAX_AGE_SEC", DEFAULT_PREGAME_SELECTION_MAX_AGE_SEC),
        debounce_ms=_env_int("ARB_DEBOUNCE_MS", DEFAULT_DEBOUNCE_MS),
        full_rebuild_sec=_env_int("ARB_FULL_REBUILD_SEC", DEFAULT_FULL_REBUILD_SEC),
        mget_chunk_size=_env_int("ARB_MGET_CHUNK_SIZE", DEFAULT_MGET_CHUNK_SIZE),
        diff_publish_limit=_env_int("ARB_DIFF_PUBLISH_LIMIT", DEFAULT_DIFF_PUBLISH_LIMIT),
        row_publish_limit=_env_int("ARB_ROW_PUBLISH_LIMIT", DEFAULT_ROW_PUBLISH_LIMIT),
        scope_ttl_sec=_env_int("ARB_SCOPE_TTL_SEC", DEFAULT_SCOPE_TTL_SEC),
        expand_capped_events=_env_bool("ARB_EXPAND_CAPPED_EVENTS", DEFAULT_EXPAND_CAPPED_EVENTS),
        max_offers_per_side=_env_int("ARB_MAX_OFFERS_PER_SIDE", DEFAULT_MAX_OFFERS_PER_SIDE),
        max_pairs_per_line=_env_int("ARB_MAX_PAIRS_PER_LINE", DEFAULT_MAX_PAIRS_PER_LINE),
        excluded_books=_csv_set(os.getenv("ARB_EXCLUDED_BOOKS"), EXCLUDED_BOOKS_DEFAULT),
        regional_books=_csv_set(os.getenv("ARB_REGIONAL_BOOKS"), REGIONAL_BOOKS_DEFAULT),
        shadow_prefix=shadow_prefix or DEFAULT_SHADOW_PREFIX,
        worker_id=(os.getenv("ARB_WORKER_ID") or "").strip(),
        injury_enrichment=_env_bool("ARB_INJURY_ENRICHMENT", DEFAULT_INJURY_ENRICHMENT),
        injury_cache_refresh_sec=_env_int("ARB_INJURY_CACHE_REFRESH_SEC", DEFAULT_INJURY_CACHE_REFRESH_SEC),
    )


def canonical_book(book: str) -> str:
    normalized = (book or "").strip().lower().replace("_", "-").replace(" ", "-")
    while "--" in normalized:
        normalized = normalized.replace("--", "-")
    aliases = {
        "hardrock": "hard-rock",
        "hardrockindiana": "hard-rock-indiana",
        "bet-rivers": "betrivers",
        "ballybet": "bally-bet",
        "sportsinteraction": "sports-interaction",
        "fanduel-yourway": "fanduelyourway",
        "props-builder": "prop-builder",
    }
    return aliases.get(normalized, normalized)


def selection_book(book: str, selection: Dict[str, Any]) -> str:
    """Preserve regional books encoded in an OddsBlaze selection id."""
    odd_id = str(selection.get("odd_id") or "")
    source_name = odd_id.split("#", 1)[0].strip()
    source_book = canonical_book(source_name)
    if source_book in REGIONAL_BOOKS:
        return source_book
    return canonical_book(book)


def safe_id_part(value: Any) -> str:
    raw = str(value if value is not None else "unknown").strip().lower()
    out = []
    for char in raw:
        if char.isalnum() or char in {"_", "-", "."}:
            out.append(char)
        else:
            out.append("_")
    cleaned = "".join(out).strip("_")
    return cleaned or "unknown"


def sha1_hex(value: str) -> str:
    return hashlib.sha1(value.encode("utf-8")).hexdigest()


def checksum_row(row: Dict[str, Any]) -> str:
    core = {
        "roi_bps": row.get("roi_bps"),
        "true_roi_bps": row.get("true_roi_bps"),
        "ln": row.get("ln"),
        "live": (row.get("ev") or {}).get("live"),
        "o": row.get("o"),
        "u": row.get("u"),
        "sp": row.get("sp"),
        "ent": row.get("ent"),
        "ent_id": row.get("ent_id"),
        "pair": row.get("pair"),
        "inj": row.get("inj"),
        "risk_flags": row.get("risk_flags"),
        "bet_first": row.get("bet_first"),
    }
    return sha1_hex(json.dumps(core, sort_keys=True, separators=(",", ":")))


def coerce_ms(value: Any, default: int) -> int:
    try:
        parsed = int(value)
        return parsed if parsed > 0 else default
    except (TypeError, ValueError):
        return default


def datetime_ms(value: Any) -> Optional[int]:
    if not value:
        return None
    try:
        return int(datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp() * 1000)
    except Exception:
        return None


def ms_to_iso(value: Optional[int]) -> Optional[str]:
    if not value:
        return None
    try:
        return datetime.fromtimestamp(int(value) / 1000, timezone.utc).isoformat().replace("+00:00", "Z")
    except (OSError, OverflowError, TypeError, ValueError):
        return None


def age_sec_from_ms(start_ms: Optional[int], now_ms: int) -> Optional[int]:
    if not start_ms:
        return None
    return max(0, int((now_ms - int(start_ms)) / 1000))


def attach_freshness_fields(row: Dict[str, Any], first_seen_ms: int, last_seen_ms: int, last_updated_ms: int) -> None:
    leg_ages: List[int] = []
    for leg_key in ("o", "u"):
        leg = row.get(leg_key)
        if not isinstance(leg, dict):
            continue
        age_sec = age_sec_from_ms(datetime_ms(leg.get("upd")), last_seen_ms)
        if age_sec is None:
            leg.pop("age_sec", None)
            continue
        leg["age_sec"] = age_sec
        leg_ages.append(age_sec)

    row_age_sec = age_sec_from_ms(first_seen_ms, last_seen_ms) or 0
    updated_age_sec = age_sec_from_ms(last_updated_ms, last_seen_ms) or 0
    odds_age_sec = max(leg_ages) if leg_ages else None
    newest_odds_age_sec = min(leg_ages) if leg_ages else None

    row["fs"] = first_seen_ms
    row["ls"] = last_seen_ms
    row["lu"] = last_updated_ms
    row["ts"] = last_updated_ms
    row["first_seen_ms"] = first_seen_ms
    row["last_seen_ms"] = last_seen_ms
    row["last_updated_ms"] = last_updated_ms
    row["first_seen"] = ms_to_iso(first_seen_ms)
    row["last_seen"] = ms_to_iso(last_seen_ms)
    row["last_updated"] = ms_to_iso(last_updated_ms)
    row["row_age_sec"] = row_age_sec
    row["updated_age_sec"] = updated_age_sec
    row["odds_age_sec"] = odds_age_sec
    row["newest_odds_age_sec"] = newest_odds_age_sec
    row["fresh"] = {
        "first_seen_ms": first_seen_ms,
        "last_seen_ms": last_seen_ms,
        "last_updated_ms": last_updated_ms,
        "row_age_sec": row_age_sec,
        "updated_age_sec": updated_age_sec,
        "odds_age_sec": odds_age_sec,
        "newest_odds_age_sec": newest_odds_age_sec,
    }


def parse_json(value: Any) -> Optional[Dict[str, Any]]:
    if value is None:
        return None
    if isinstance(value, dict):
        return value
    if not isinstance(value, str):
        return None
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def parse_american(value: Any) -> Optional[int]:
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    try:
        text = str(value).strip().upper()
        if text in {"EV", "EVEN"}:
            return 100
        return int(text.replace("+", ""))
    except Exception:
        return None


def american_to_decimal(american: int) -> float:
    if american > 0:
        return 1.0 + american / 100.0
    return 1.0 + 100.0 / abs(american)


def normalize_side(value: Any) -> Optional[str]:
    side = str(value or "").strip().lower()
    if side in {"over", "yes"}:
        return "over"
    if side in {"under", "no"}:
        return "under"
    return None


def normalize_injury_name(value: Any) -> str:
    raw = str(value or "").strip().lower()
    deaccented = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    chars = []
    for char in deaccented:
        if char.isalnum():
            chars.append(char)
        elif char.isspace() or char in {"'", ".", "-", "_"}:
            chars.append(" ")
    return " ".join("".join(chars).split())


def parse_selection_key(selection_key: str) -> Tuple[str, Optional[str], Optional[float]]:
    parts = selection_key.split("|")
    if len(parts) < 3:
        return selection_key, None, None
    try:
        line = float(parts[-1])
    except ValueError:
        line = None
    return "|".join(parts[:-2]), normalize_side(parts[-2]), line


def parse_odds_key(key: str) -> Optional[Tuple[str, str, str, str]]:
    parts = key.split(":")
    if len(parts) < 5 or parts[0] != "odds":
        return None
    sport = parts[1]
    event_id = parts[2]
    book = parts[-1]
    market = ":".join(parts[3:-1])
    if not sport or not event_id or not market or not book:
        return None
    return sport, event_id, market, book


def event_start_ms(event: Dict[str, Any]) -> Optional[int]:
    dt = event.get("commence_time") or event.get("start_time") or event.get("date")
    if not dt:
        return None
    try:
        normalized = str(dt).replace("Z", "+00:00")
        return int(datetime.fromisoformat(normalized).timestamp() * 1000)
    except Exception:
        return None


def is_live_event(event: Dict[str, Any], now_ms: int) -> bool:
    if event.get("is_live") is True:
        return True
    start_ms = event_start_ms(event)
    return bool(start_ms and start_ms <= now_ms)


def is_selection_fresh(selection: Dict[str, Any], event: Dict[str, Any], cfg: Config, now_ms: int) -> bool:
    updated = selection.get("updated")
    if not updated:
        return True
    try:
        updated_ms = int(datetime.fromisoformat(str(updated).replace("Z", "+00:00")).timestamp() * 1000)
    except Exception:
        return True
    max_age_sec = cfg.live_selection_max_age_sec if is_live_event(event, now_ms) else cfg.pregame_selection_max_age_sec
    return now_ms - updated_ms <= max_age_sec * 1000


def is_valid_offer(book: str, american: Optional[int], cfg: Config) -> bool:
    if american is None or american == 0:
        return False
    book_key = canonical_book(book)
    if book_key in cfg.excluded_books or book_key in cfg.regional_books:
        return False
    return cfg.min_american_odds <= american <= cfg.max_american_odds


def book_type(book: str) -> str:
    book_key = canonical_book(book)
    if book_key in PREDICTION_BOOKS:
        return "prediction"
    if book_key in EXCHANGE_BOOKS:
        return "exchange"
    return "sportsbook"


def is_regional_book(book: str) -> bool:
    return canonical_book(book) in REGIONAL_BOOKS


def format_line(line: float) -> Any:
    return int(line) if line.is_integer() else line


def is_explicit_game_market(market: Any) -> bool:
    normalized = str(market or "").lower()
    return any(
        token in normalized
        for token in (
            "moneyline",
            "spread",
            "run_line",
            "puck_line",
            "total",
            "both_teams",
            "team_",
            "_team",
            "3_way",
            "draw_no_bet",
            "double_chance",
            "correct_score",
        )
    )


def market_type_fields(market: Any, has_player_entity: bool = False) -> Dict[str, str]:
    normalized = str(market or "").lower()
    code = "p" if normalized.startswith("player_") or (has_player_entity and not is_explicit_game_market(normalized)) else "g"
    return {"market_type": "player" if code == "p" else "game", "mt": code}


def leg_from_offer(offer: Offer, label: str, line: float) -> Dict[str, Any]:
    sel = offer.selection
    side_label = "Over" if offer.side == "over" else "Under"
    leg = {
        "bk": offer.book,
        "bt": book_type(offer.book),
        "rg": is_regional_book(offer.book) or None,
        "name": f"{label} {side_label} {format_line(line)}".strip(),
        "od": offer.american,
        "id": sel.get("odd_id"),
        "u": sel.get("link") or None,
        "m": sel.get("mobile_link") or None,
        "upd": sel.get("updated") or None,
        "max": (sel.get("limits") or {}).get("max") if isinstance(sel.get("limits"), dict) else None,
    }
    return {k: v for k, v in leg.items() if v is not None}


def event_meta(event: Dict[str, Any], now_ms: int) -> Dict[str, Any]:
    return {
        "dt": event.get("commence_time") or event.get("start_time") or event.get("date") or "",
        "live": is_live_event(event, now_ms),
        "home": {
            "abbr": event.get("home_team"),
            "name": event.get("home_team_name") or event.get("home_team"),
        },
        "away": {
            "abbr": event.get("away_team"),
            "name": event.get("away_team_name") or event.get("away_team"),
        },
    }


def league_meta(sport: str) -> Dict[str, str]:
    return LEAGUE_META.get(sport, {"id": sport, "name": sport.upper(), "sport": sport})


def median_float(values: Sequence[float]) -> Optional[float]:
    clean = sorted(value for value in values if isinstance(value, (int, float)) and value > 0)
    if not clean:
        return None
    mid = len(clean) // 2
    if len(clean) % 2:
        return float(clean[mid])
    return float((clean[mid - 1] + clean[mid]) / 2)


def prob_bps(probability: Optional[float]) -> Optional[int]:
    if probability is None or not isinstance(probability, (int, float)):
        return None
    return round(float(probability) * 10000)


def offer_implied_probability(offer: Offer) -> Optional[float]:
    if not offer.decimal or offer.decimal <= 1:
        return None
    return 1.0 / offer.decimal


def best_offer_by_book(offers: Sequence[Offer]) -> Dict[str, Offer]:
    best: Dict[str, Offer] = {}
    for offer in offers:
        current = best.get(offer.book_canonical)
        if current is None or offer.decimal > current.decimal:
            best[offer.book_canonical] = offer
    return best


def consensus_fair_points(overs: Sequence[Offer], unders: Sequence[Offer]) -> List[Dict[str, float]]:
    """Return no-vig fair probabilities from books that show both sides."""
    over_by_book = best_offer_by_book(overs)
    under_by_book = best_offer_by_book(unders)
    points: List[Dict[str, float]] = []
    for book in sorted(set(over_by_book) & set(under_by_book)):
        over_prob = offer_implied_probability(over_by_book[book])
        under_prob = offer_implied_probability(under_by_book[book])
        if over_prob is None or under_prob is None:
            continue
        total = over_prob + under_prob
        if total <= 0:
            continue
        points.append({
            "book": book,
            "over": over_prob / total,
            "under": under_prob / total,
        })
    return points


def next_best_same_side(selected: Offer, offers: Sequence[Offer]) -> Optional[Offer]:
    candidates = [
        offer
        for offer in offers
        if offer.book_canonical != selected.book_canonical and offer.decimal > 1
    ]
    if not candidates:
        return None
    return sorted(candidates, key=lambda offer: offer.decimal, reverse=True)[0]


def offer_age_sec(offer: Offer, now_ms: int) -> Optional[int]:
    updated_ms = datetime_ms(offer.selection.get("updated"))
    return age_sec_from_ms(updated_ms, now_ms) if updated_ms else None


def compact_side_signal(signal: Dict[str, Any]) -> Dict[str, Any]:
    keep = (
        "score_bps",
        "misprice_bps",
        "same_side_gap_bps",
        "fair_prob_bps",
        "offer_prob_bps",
        "consensus_books",
        "age_sec",
    )
    return {key: signal.get(key) for key in keep if signal.get(key) is not None}


def side_outlier_signal(
    *,
    leg: str,
    side: str,
    selected: Offer,
    side_offers: Sequence[Offer],
    fair_points: Sequence[Dict[str, float]],
    now_ms: int,
) -> Dict[str, Any]:
    offer_prob = offer_implied_probability(selected)
    fair_candidates = [
        float(point[side])
        for point in fair_points
        if point.get("book") != selected.book_canonical and isinstance(point.get(side), (int, float))
    ]
    if not fair_candidates:
        fair_candidates = [
            float(point[side])
            for point in fair_points
            if isinstance(point.get(side), (int, float))
        ]
    fair_prob = median_float(fair_candidates)

    misprice_bps = None
    if offer_prob is not None and fair_prob is not None:
        # Positive means the selected offer is cheaper in implied probability
        # than consensus fair pricing, which makes it the likely outlier.
        misprice_bps = round((fair_prob - offer_prob) * 10000)

    next_offer = next_best_same_side(selected, side_offers)
    next_gap_bps = None
    next_best: Optional[Dict[str, Any]] = None
    if next_offer is not None and offer_prob is not None:
        next_prob = offer_implied_probability(next_offer)
        if next_prob is not None:
            next_gap_bps = round((next_prob - offer_prob) * 10000)
            next_best = {
                "bk": next_offer.book_canonical,
                "od": next_offer.american,
                "gap_bps": next_gap_bps,
            }

    score_source = misprice_bps if misprice_bps is not None else next_gap_bps
    score_bps = max(0, int(score_source or 0))
    method = "consensus_no_vig" if misprice_bps is not None else "same_side_next_best"

    signal = {
        "leg": leg,
        "side": side,
        "book": selected.book_canonical,
        "od": selected.american,
        "score_bps": score_bps,
        "misprice_bps": misprice_bps,
        "same_side_gap_bps": next_gap_bps,
        "fair_prob_bps": prob_bps(fair_prob),
        "offer_prob_bps": prob_bps(offer_prob),
        "consensus_books": len(fair_candidates),
        "age_sec": offer_age_sec(selected, now_ms),
        "method": method,
    }
    if next_best:
        signal["next_best"] = next_best
    return {key: value for key, value in signal.items() if value is not None}


def build_bet_first_signal(
    over: Offer,
    under: Offer,
    overs: Sequence[Offer],
    unders: Sequence[Offer],
    now_ms: int,
) -> Dict[str, Any]:
    fair_points = consensus_fair_points(overs, unders)
    over_signal = side_outlier_signal(
        leg="o",
        side="over",
        selected=over,
        side_offers=overs,
        fair_points=fair_points,
        now_ms=now_ms,
    )
    under_signal = side_outlier_signal(
        leg="u",
        side="under",
        selected=under,
        side_offers=unders,
        fair_points=fair_points,
        now_ms=now_ms,
    )

    over_score = int(over_signal.get("score_bps") or 0)
    under_score = int(under_signal.get("score_bps") or 0)
    if over_score == under_score:
        over_age = int(over_signal.get("age_sec") or 0)
        under_age = int(under_signal.get("age_sec") or 0)
        chosen = over_signal if over_age >= under_age else under_signal
    else:
        chosen = over_signal if over_score > under_score else under_signal

    other = under_signal if chosen is over_signal else over_signal
    score = int(chosen.get("score_bps") or 0)
    score_gap = score - int(other.get("score_bps") or 0)
    consensus_books = int(chosen.get("consensus_books") or 0)
    if score >= 150 and score_gap >= 50 and consensus_books >= 2:
        confidence = "high"
    elif score >= 75 and score_gap >= 25:
        confidence = "medium"
    else:
        confidence = "low"

    side_label = "Over" if chosen.get("side") == "over" else "Under"
    if chosen.get("misprice_bps") is not None:
        reason = f"{side_label} leg is {score / 100:.2f}% below consensus fair probability"
    elif chosen.get("same_side_gap_bps") is not None:
        reason = f"{side_label} leg is {score / 100:.2f}% better than the next best same-side price"
    else:
        reason = f"{side_label} leg has the older source update"

    return {
        "leg": chosen.get("leg"),
        "side": chosen.get("side"),
        "book": chosen.get("book"),
        "od": chosen.get("od"),
        "score_bps": score,
        "confidence": confidence,
        "method": chosen.get("method"),
        "reason": reason,
        "misprice_bps": chosen.get("misprice_bps"),
        "same_side_gap_bps": chosen.get("same_side_gap_bps"),
        "fair_prob_bps": chosen.get("fair_prob_bps"),
        "offer_prob_bps": chosen.get("offer_prob_bps"),
        "next_best": chosen.get("next_best"),
        "candidates": {
            "over": compact_side_signal(over_signal),
            "under": compact_side_signal(under_signal),
        },
    }


# =============================================================================
# Compute
# =============================================================================

class ArbComputer:
    def __init__(self, redis_client: redis.Redis, cfg: Config):
        self.redis = redis_client
        self.cfg = cfg
        self.injury_indexes: Dict[str, InjuryIndexCache] = {}

    def mget_chunked(self, keys: Sequence[str]) -> List[Any]:
        values: List[Any] = []
        for i in range(0, len(keys), self.cfg.mget_chunk_size):
            chunk = list(keys[i : i + self.cfg.mget_chunk_size])
            if chunk:
                values.extend(self.redis.mget(chunk))
        return values

    def get_injury_indexes(self, sport: str) -> Optional[InjuryIndexCache]:
        if not self.cfg.injury_enrichment or sport not in {"nba", "wnba"}:
            return None

        cached = self.injury_indexes.get(sport)
        now = time.time()
        if cached and now - cached.loaded_at < max(5, self.cfg.injury_cache_refresh_sec):
            return cached

        prefix = f"injuries:{sport}"
        try:
            pipe = self.redis.pipeline(transaction=False)
            pipe.hgetall(f"{prefix}:players")
            pipe.hgetall(f"{prefix}:players_by_name")
            pipe.hgetall(f"{prefix}:players_by_odds_id")
            pipe.hgetall(f"{prefix}:players_by_external_id")
            raw_players, by_name, by_odds_id, by_external_id = pipe.execute()
        except Exception as exc:
            logger.warning(f"Failed to refresh {prefix} injury cache: {exc}")
            return cached

        players: Dict[str, Dict[str, Any]] = {}
        for player_id, raw in (raw_players or {}).items():
            parsed = parse_json(raw)
            if parsed:
                players[str(player_id)] = parsed

        fresh = InjuryIndexCache(
            loaded_at=now,
            players=players,
            by_name={str(k): str(v) for k, v in (by_name or {}).items()},
            by_odds_id={str(k): str(v) for k, v in (by_odds_id or {}).items()},
            by_external_id={str(k): str(v) for k, v in (by_external_id or {}).items()},
        )
        self.injury_indexes[sport] = fresh
        logger.info(
            f"injury_cache sport={sport} players={len(fresh.players)} "
            f"by_odds_id={len(fresh.by_odds_id)} by_name={len(fresh.by_name)}"
        )
        return fresh

    def injury_for_row(self, row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        sport = str(row.get("sp") or "").lower()
        indexes = self.get_injury_indexes(sport)
        if not indexes or not indexes.players:
            return None

        candidates: List[Optional[str]] = []
        ent_id = row.get("ent_id")
        if ent_id:
            ent_id_text = str(ent_id)
            candidates.append(ent_id_text)
            candidates.append(indexes.by_odds_id.get(ent_id_text))
            candidates.append(indexes.by_external_id.get(f"odds:{ent_id_text}"))
            candidates.append(indexes.by_external_id.get(f"{sport}:{ent_id_text}"))
            candidates.append(indexes.by_external_id.get(f"db:{ent_id_text}"))

        ent_name = row.get("ent")
        if ent_name:
            candidates.append(indexes.by_name.get(normalize_injury_name(ent_name)))

        for candidate in candidates:
            if not candidate:
                continue
            record = indexes.players.get(str(candidate))
            if not record:
                continue
            injury = {
                "st": record.get("status"),
                "notes": record.get("notes"),
                "src": record.get("source"),
                "upd": record.get("updated_at"),
                "name": record.get("name"),
                "pid": record.get("id"),
                "odds_id": record.get("odds_player_id"),
                "team": record.get("team_abbr"),
                "pos": record.get("position"),
            }
            league_id = record.get(f"{sport}_player_id")
            if league_id is not None:
                injury[f"{sport}_id"] = league_id
            return {key: value for key, value in injury.items() if value not in (None, "")}
        return None

    def enrich_injury(self, row: Dict[str, Any]) -> None:
        injury = self.injury_for_row(row)
        if not injury:
            return

        row["inj"] = injury
        flags = set(row.get("risk_flags") or [])
        flags.add(f"injury_{str(injury.get('st') or 'unknown')}")

        over_leg = row.get("o") or {}
        over_book = canonical_book(str(over_leg.get("bk") or ""))
        if over_leg.get("bt") == "prediction":
            flags.add("prediction_over_injury_risk")
        if over_book.startswith("polymarket"):
            flags.add("polymarket_over_injury_risk")
        row["risk_flags"] = sorted(flags)

    def get_active_event_ids(self, sport: str) -> List[str]:
        try:
            return [str(event_id) for event_id in (self.redis.smembers(f"active_events:{sport}") or [])]
        except Exception as exc:
            logger.warning(f"Failed to read active_events:{sport}: {exc}")
            return []

    def get_scopes_for_sport(self, sport: str) -> Set[Scope]:
        event_ids = self.get_active_event_ids(sport)
        return self.get_scopes_for_events(sport, event_ids)

    def get_scopes_for_events(self, sport: str, event_ids: Sequence[str]) -> Set[Scope]:
        scopes: Set[Scope] = set()
        for i in range(0, len(event_ids), 50):
            batch = event_ids[i : i + 50]
            pipe = self.redis.pipeline(transaction=False)
            for event_id in batch:
                pipe.smembers(f"odds_idx:{sport}:{event_id}")
            results = pipe.execute()
            for event_id, members in zip(batch, results):
                for member in members or []:
                    text = str(member)
                    sep = text.rfind(":")
                    if sep <= 0:
                        continue
                    scopes.add(Scope(sport=sport, event_id=event_id, market=text[:sep]))
        return scopes

    def fetch_scope(self, scope: Scope) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
        members = self.redis.smembers(f"odds_idx:{scope.sport}:{scope.event_id}") or []
        books = sorted({
            str(member).rsplit(":", 1)[1]
            for member in members
            if str(member).startswith(f"{scope.market}:") and ":" in str(member)
        })
        event_raw = self.redis.get(f"events:{scope.sport}:{scope.event_id}")
        event = parse_json(event_raw) or {}

        keys = [f"odds:{scope.sport}:{scope.event_id}:{scope.market}:{book}" for book in books]
        raw_values = self.mget_chunked(keys)
        book_payloads: Dict[str, Dict[str, Any]] = {}
        for book, raw in zip(books, raw_values):
            parsed = parse_json(raw)
            if parsed:
                book_payloads[book] = parsed
        return event, book_payloads

    def group_offers(self, scope: Scope, event: Dict[str, Any], book_payloads: Dict[str, Dict[str, Any]]) -> Dict[str, Group]:
        now_ms = int(time.time() * 1000)
        groups: Dict[str, Group] = {}

        for book, selections in book_payloads.items():
            for selection_key, selection in selections.items():
                if not isinstance(selection, dict):
                    continue
                if selection.get("locked"):
                    continue

                entity_raw, key_side, key_line = parse_selection_key(str(selection_key))
                side = normalize_side(selection.get("side")) or key_side
                if side not in {"over", "under"}:
                    continue

                try:
                    line = float(selection.get("line") if selection.get("line") is not None else key_line)
                except (TypeError, ValueError):
                    continue

                offer_book = selection_book(book, selection)
                american = parse_american(selection.get("price"))
                if not is_valid_offer(offer_book, american, self.cfg):
                    continue
                if not is_selection_fresh(selection, event, self.cfg, now_ms):
                    continue

                decimal = selection.get("price_decimal")
                try:
                    decimal = float(decimal)
                except (TypeError, ValueError):
                    decimal = american_to_decimal(american)
                if decimal <= 1:
                    continue

                player_id = selection.get("player_id")
                team_id = selection.get("team_id")
                entity_id = player_id or team_id
                entity_type = "player" if player_id else "team" if team_id else None
                entity_label = selection.get("player") or selection.get("team") or selection.get("team_name") or entity_raw or "Game"
                entity_key = safe_id_part(entity_id or entity_label)
                group_key = f"{scope.sport}:{scope.event_id}:{scope.market}:{entity_key}"
                group = groups.get(group_key)
                if group is None:
                    group = Group(
                        sport=scope.sport,
                        event_id=scope.event_id,
                        market=scope.market,
                        entity_key=entity_key,
                        entity_label=str(entity_label),
                        entity_id=str(entity_id) if entity_id else None,
                        entity_type=entity_type,
                        event=event,
                        lines={},
                    )
                    groups[group_key] = group

                line_bucket = group.lines.setdefault(line, {"over": [], "under": []})
                line_bucket[side].append(
                    Offer(
                        book=offer_book,
                        book_canonical=offer_book,
                        side=side,
                        line=line,
                        american=american,
                        decimal=decimal,
                        selection=selection,
                        selection_key=str(selection_key),
                    )
                )

        return groups

    def limited_offers(self, offers: Sequence[Offer]) -> List[Offer]:
        ordered = sorted(offers, key=lambda offer: offer.decimal, reverse=True)
        if self.cfg.max_offers_per_side > 0:
            return ordered[: self.cfg.max_offers_per_side]
        return ordered

    def arb_pairs(self, overs: Sequence[Offer], unders: Sequence[Offer]) -> List[Tuple[Offer, Offer, float, int, int]]:
        pairs: List[Tuple[Offer, Offer, float, int, int]] = []
        for over in self.limited_offers(overs):
            for under in self.limited_offers(unders):
                if over.book_canonical == under.book_canonical:
                    continue
                implied = 1.0 / over.decimal + 1.0 / under.decimal
                if implied >= 1:
                    continue
                arb_pct_bps = round((1.0 - implied) * 10000)
                true_roi_bps = round((1.0 / implied - 1.0) * 10000)
                if arb_pct_bps < self.cfg.min_roi_bps or arb_pct_bps > self.cfg.max_roi_bps:
                    continue
                pairs.append((over, under, implied, arb_pct_bps, true_roi_bps))
        pairs.sort(key=lambda pair: pair[3], reverse=True)
        if self.cfg.max_pairs_per_line > 0:
            return pairs[: self.cfg.max_pairs_per_line]
        return pairs

    def compute_scope(self, scope: Scope) -> Dict[str, Dict[str, Any]]:
        event, book_payloads = self.fetch_scope(scope)
        groups = self.group_offers(scope, event, book_payloads)
        now_ms = int(time.time() * 1000)
        rows: Dict[str, Dict[str, Any]] = {}

        for group in groups.values():
            for line, sides in group.lines.items():
                if not sides["over"] or not sides["under"]:
                    continue

                for over, under, implied, roi_bps, true_roi_bps in self.arb_pairs(sides["over"], sides["under"]):
                    bet_first = build_bet_first_signal(over, under, sides["over"], sides["under"], now_ms)
                    row_id = "arb:" + sha1_hex(
                        "|".join(
                            [
                                group.sport,
                                group.event_id,
                                group.market,
                                group.entity_key,
                                str(format_line(line)),
                                over.book_canonical,
                                under.book_canonical,
                            ]
                        )
                    )
                    limits = [
                        limit
                        for limit in [
                            (over.selection.get("limits") or {}).get("max") if isinstance(over.selection.get("limits"), dict) else None,
                            (under.selection.get("limits") or {}).get("max") if isinstance(under.selection.get("limits"), dict) else None,
                        ]
                        if isinstance(limit, (int, float)) and limit > 0
                    ]
                    row = {
                        "eid": group.event_id,
                        "sp": group.sport,
                        "mkt": group.market,
                        **market_type_fields(group.market, group.entity_type == "player"),
                        "ln": format_line(line),
                        "ent": group.entity_label,
                        "ent_id": group.entity_id,
                        "pair": f"{over.book_canonical}|{under.book_canonical}",
                        "roi_bps": roi_bps,
                        "true_roi_bps": true_roi_bps,
                        "implied_bps": round(implied * 10000),
                        "ts": now_ms,
                        "max_bet": min(limits) if limits else None,
                        "lg": league_meta(group.sport),
                        "ev": event_meta(group.event, now_ms),
                        "book_types": sorted({book_type(over.book), book_type(under.book)}),
                        "has_regional": is_regional_book(over.book) or is_regional_book(under.book),
                        "bet_first_side": bet_first.get("side"),
                        "bet_first_leg": bet_first.get("leg"),
                        "bet_first": bet_first,
                        "o": leg_from_offer(over, group.entity_label, line),
                        "u": leg_from_offer(under, group.entity_label, line),
                    }
                    self.enrich_injury(row)
                    rows[row_id] = row

        return rows


# =============================================================================
# Store
# =============================================================================

class ArbStore:
    def __init__(self, redis_client: redis.Redis, cfg: Config):
        self.redis = redis_client
        self.cfg = cfg

    def scope_key(self, scope: Scope) -> str:
        return f"{self.cfg.scope_prefix}{scope.sport}:{scope.event_id}:{scope.market}"

    def write_scope(self, scope: Scope, rows: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        now_ms = int(time.time() * 1000)
        scope_key = self.scope_key(scope)
        old_ids = {str(row_id) for row_id in (self.redis.smembers(scope_key) or [])}
        new_ids = set(rows.keys())

        maybe_update = sorted(old_ids & new_ids)
        old_checksums: Dict[str, Optional[str]] = {}
        old_rows: Dict[str, Dict[str, Any]] = {}
        if maybe_update:
            values = self.redis.hmget(self.cfg.checksum_key, maybe_update)
            old_checksums = {row_id: checksum for row_id, checksum in zip(maybe_update, values)}
            raw_rows = self.redis.hmget(self.cfg.rows_key, maybe_update)
            for row_id, raw in zip(maybe_update, raw_rows or []):
                parsed = parse_json(raw)
                if parsed:
                    old_rows[row_id] = parsed

        checksums = {row_id: checksum_row(row) for row_id, row in rows.items()}
        to_add = new_ids - old_ids
        to_del = old_ids - new_ids
        to_upd = {row_id for row_id in maybe_update if old_checksums.get(row_id) != checksums[row_id]}
        to_touch = (new_ids & old_ids) - to_upd

        for row_id, row in rows.items():
            previous = old_rows.get(row_id) or {}
            if row_id in to_add:
                first_seen_ms = now_ms
                last_updated_ms = now_ms
            else:
                first_seen_ms = coerce_ms(previous.get("fs") or previous.get("first_seen_ms") or previous.get("ts"), now_ms)
                previous_updated_ms = coerce_ms(previous.get("lu") or previous.get("last_updated_ms") or previous.get("ts"), first_seen_ms)
                last_updated_ms = now_ms if row_id in to_upd else previous_updated_ms

            attach_freshness_fields(row, first_seen_ms, now_ms, last_updated_ms)

        if not (to_add or to_upd or to_del or to_touch):
            return {"add": [], "upd": [], "del": [], "v": None}

        if self.cfg.dry_run:
            return {
                "add": sorted(to_add),
                "upd": sorted(to_upd),
                "del": sorted(to_del),
                "v": None,
                "dry_run": True,
            }

        previous_eids: Dict[str, str] = {}
        if to_del:
            values = self.redis.hmget(self.cfg.idx_eid_key, sorted(to_del))
            previous_eids = {row_id: eid for row_id, eid in zip(sorted(to_del), values or []) if eid}

        pipe = self.redis.pipeline(transaction=False)
        version_result_index: Optional[int] = None

        for row_id in sorted(to_add | to_upd):
            row = rows[row_id]
            score = int(row.get("roi_bps") or 0)
            is_live = bool((row.get("ev") or {}).get("live"))
            pipe.hset(self.cfg.rows_key, row_id, json.dumps(row, separators=(",", ":")))
            pipe.hset(self.cfg.checksum_key, row_id, checksums[row_id])
            pipe.zadd(self.cfg.sort_all_key, {row_id: score})
            pipe.zrem(self.cfg.sort_live_key if not is_live else self.cfg.sort_pregame_key, row_id)
            pipe.zadd(self.cfg.sort_live_key if is_live else self.cfg.sort_pregame_key, {row_id: score})
            pipe.sadd(self.cfg.seen_key, row_id)
            pipe.sadd(f"{self.cfg.by_event_prefix}{row['eid']}", row_id)
            pipe.hset(self.cfg.idx_eid_key, row_id, row["eid"])
            if is_live:
                pipe.sadd(self.cfg.is_live_key, row_id)
            else:
                pipe.srem(self.cfg.is_live_key, row_id)

        for row_id in sorted(to_touch):
            pipe.hset(self.cfg.rows_key, row_id, json.dumps(rows[row_id], separators=(",", ":")))

        for row_id in sorted(to_del):
            pipe.hdel(self.cfg.rows_key, row_id)
            pipe.hdel(self.cfg.checksum_key, row_id)
            pipe.zrem(self.cfg.sort_all_key, row_id)
            pipe.zrem(self.cfg.sort_live_key, row_id)
            pipe.zrem(self.cfg.sort_pregame_key, row_id)
            pipe.srem(self.cfg.seen_key, row_id)
            pipe.srem(self.cfg.is_live_key, row_id)
            pipe.hdel(self.cfg.idx_eid_key, row_id)
            prev_eid = previous_eids.get(row_id) or scope.event_id
            pipe.srem(f"{self.cfg.by_event_prefix}{prev_eid}", row_id)

        if to_add or to_upd or to_del:
            pipe.delete(scope_key)
            if new_ids:
                pipe.sadd(scope_key, *sorted(new_ids))
            version_result_index = len(pipe.command_stack)
            pipe.incr(self.cfg.version_key)
        if new_ids:
            pipe.expire(scope_key, self.cfg.scope_ttl_sec)
        pipe.sadd(self.cfg.scopes_key, scope_key)
        pipe.expire(self.cfg.scopes_key, self.cfg.scope_ttl_sec)
        results = pipe.execute()

        version = None
        if version_result_index is not None:
            try:
                version = int(results[version_result_index])
            except Exception:
                pass

        changed_ids = sorted(to_add | to_upd)
        row_payload_ids = changed_ids[: min(self.cfg.diff_publish_limit, self.cfg.row_publish_limit)]
        diff = {
            "add": sorted(to_add)[: self.cfg.diff_publish_limit],
            "upd": sorted(to_upd)[: self.cfg.diff_publish_limit],
            "del": sorted(to_del)[: self.cfg.diff_publish_limit],
            "rows": [{"id": row_id, "row": rows[row_id]} for row_id in row_payload_ids if row_id in rows],
            "rows_truncated": len(changed_ids) > len(row_payload_ids),
            "v": version,
        }
        self.publish_diff(diff)
        return diff

    def publish_diff(self, diff: Dict[str, Any]) -> None:
        if not (diff.get("add") or diff.get("upd") or diff.get("del")):
            return
        self.redis.publish(self.cfg.publish_channel, json.dumps(diff, separators=(",", ":")))

    def scope_key_sport(self, scope_key: str) -> Optional[str]:
        if not scope_key.startswith(self.cfg.scope_prefix):
            return None
        rest = scope_key[len(self.cfg.scope_prefix):]
        return rest.split(":", 1)[0] if rest else None

    def cleanup_missing_scopes(self, current_scope_keys: Set[str], owned_sports: Set[str]) -> int:
        if self.cfg.dry_run:
            return 0

        existing = {str(key) for key in (self.redis.smembers(self.cfg.scopes_key) or [])}
        owned_existing = {
            scope_key
            for scope_key in existing
            if (self.scope_key_sport(scope_key) or "") in owned_sports
        }
        stale = owned_existing - current_scope_keys
        if not stale:
            return 0

        removed_rows: Set[str] = set()
        pipe = self.redis.pipeline(transaction=False)
        for scope_key in stale:
            row_ids = {str(row_id) for row_id in (self.redis.smembers(scope_key) or [])}
            removed_rows.update(row_ids)
            pipe.delete(scope_key)

        if removed_rows:
            previous_eids_values = self.redis.hmget(self.cfg.idx_eid_key, sorted(removed_rows))
            previous_eids = {row_id: eid for row_id, eid in zip(sorted(removed_rows), previous_eids_values or []) if eid}
            for row_id in sorted(removed_rows):
                pipe.hdel(self.cfg.rows_key, row_id)
                pipe.hdel(self.cfg.checksum_key, row_id)
                pipe.zrem(self.cfg.sort_all_key, row_id)
                pipe.zrem(self.cfg.sort_live_key, row_id)
                pipe.zrem(self.cfg.sort_pregame_key, row_id)
                pipe.srem(self.cfg.seen_key, row_id)
                pipe.srem(self.cfg.is_live_key, row_id)
                pipe.hdel(self.cfg.idx_eid_key, row_id)
                if previous_eids.get(row_id):
                    pipe.srem(f"{self.cfg.by_event_prefix}{previous_eids[row_id]}", row_id)
            pipe.incr(self.cfg.version_key)

        if stale:
            pipe.srem(self.cfg.scopes_key, *sorted(stale))
        pipe.execute()

        if removed_rows and not self.cfg.shadow:
            self.publish_diff({"v": None, "add": [], "upd": [], "del": sorted(removed_rows)[: self.cfg.diff_publish_limit]})
        return len(removed_rows)


# =============================================================================
# Worker loop
# =============================================================================

def scopes_from_update_message(
    message: Dict[str, Any],
    sports: Set[str],
    expand_capped_events: bool = DEFAULT_EXPAND_CAPPED_EVENTS,
) -> Tuple[Set[Scope], Set[Tuple[str, str]]]:
    scopes: Set[Scope] = set()
    expand_events: Set[Tuple[str, str]] = set()

    keys = message.get("keys") or []
    if not isinstance(keys, list):
        keys = []

    for key in keys:
        parsed = parse_odds_key(str(key))
        if not parsed:
            continue
        sport, event_id, market, _book = parsed
        if sport in sports:
            scopes.add(Scope(sport=sport, event_id=event_id, market=market))

    count = int(message.get("count") or len(keys) or 0)
    if expand_capped_events and count > len(keys):
        # Ingestors cap message keys. Expand touched events to all markets so
        # capped messages still produce complete near-realtime recomputes.
        for key in keys:
            parsed = parse_odds_key(str(key))
            if parsed and parsed[0] in sports:
                expand_events.add((parsed[0], parsed[1]))

    return scopes, expand_events


def recompute_scopes(computer: ArbComputer, store: ArbStore, scopes: Iterable[Scope]) -> Dict[str, int]:
    stats = {"scopes": 0, "rows": 0, "adds": 0, "updates": 0, "deletes": 0, "errors": 0}
    for scope in sorted(set(scopes), key=lambda s: (s.sport, s.event_id, s.market)):
        started = time.time()
        try:
            rows = computer.compute_scope(scope)
            diff = store.write_scope(scope, rows)
            stats["scopes"] += 1
            stats["rows"] += len(rows)
            stats["adds"] += len(diff.get("add") or [])
            stats["updates"] += len(diff.get("upd") or [])
            stats["deletes"] += len(diff.get("del") or [])
            logger.debug(
                f"scope={scope.sport}/{scope.event_id}/{scope.market} rows={len(rows)} "
                f"diff=+{len(diff.get('add') or [])}/~{len(diff.get('upd') or [])}/-{len(diff.get('del') or [])} "
                f"{(time.time() - started) * 1000:.0f}ms"
            )
        except Exception as exc:
            stats["errors"] += 1
            logger.exception(f"Failed to recompute scope {scope}: {exc}")
    return stats


def write_worker_stats(
    redis_client: redis.Redis,
    cfg: Config,
    kind: str,
    stats: Dict[str, int],
    duration_ms: int,
    sports: Sequence[str],
) -> None:
    payload = {
        "ts": int(time.time() * 1000),
        "iso": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "host": socket.gethostname(),
        "mode": "shadow" if cfg.shadow else "production",
        "dry_run": cfg.dry_run,
        "worker_id": cfg.worker_id,
        "kind": kind,
        "sports": list(sports),
        "scopes": int(stats.get("scopes") or 0),
        "rows": int(stats.get("rows") or 0),
        "adds": int(stats.get("adds") or 0),
        "updates": int(stats.get("updates") or 0),
        "deletes": int(stats.get("deletes") or 0),
        "stale_removed": int(stats.get("stale_removed") or 0),
        "errors": int(stats.get("errors") or 0),
        "duration_ms": int(duration_ms),
    }
    logger.info(
        f"stats kind={kind} mode={payload['mode']} rows={payload['rows']} scopes={payload['scopes']} "
        f"duration={duration_ms}ms key={cfg.stats_key}"
    )
    if cfg.dry_run:
        return
    try:
        redis_client.set(cfg.stats_key, json.dumps(payload, separators=(",", ":")), ex=cfg.scope_ttl_sec)
        if cfg.shard_stats_key:
            redis_client.set(cfg.shard_stats_key, json.dumps(payload, separators=(",", ":")), ex=cfg.scope_ttl_sec)
    except Exception as exc:
        logger.warning(f"Failed to write worker stats {cfg.stats_key}: {exc}")


def full_rebuild(computer: ArbComputer, store: ArbStore, sports: Sequence[str]) -> Dict[str, int]:
    started = time.time()
    all_scopes: Set[Scope] = set()
    for sport in sports:
        all_scopes.update(computer.get_scopes_for_sport(sport))
    stats = recompute_scopes(computer, store, all_scopes)
    current_scope_keys = {store.scope_key(scope) for scope in all_scopes}
    removed = store.cleanup_missing_scopes(current_scope_keys, set(sports))
    stats["stale_removed"] = removed
    duration_ms = int((time.time() - started) * 1000)
    logger.info(
        f"full_rebuild sports={','.join(sports)} scopes={stats['scopes']} rows={stats['rows']} "
        f"diff=+{stats['adds']}/~{stats['updates']}/-{stats['deletes']} stale_removed={removed} "
        f"errors={stats['errors']} duration={duration_ms / 1000:.2f}s"
    )
    write_worker_stats(store.redis, store.cfg, "full_rebuild", stats, duration_ms, sports)
    return stats


def signal_handler(_signum: int, _frame: Any) -> None:
    global RUNNING
    RUNNING = False
    logger.info("Shutdown requested")


def run_worker(redis_client: redis.Redis, cfg: Config, once: bool = False) -> None:
    computer = ArbComputer(redis_client, cfg)
    store = ArbStore(redis_client, cfg)
    sports_set = set(cfg.sports)

    logger.info(
        f"Starting realtime arb worker host={socket.gethostname()} sports={','.join(cfg.sports)} "
        f"mode={'shadow' if cfg.shadow else 'production'} dry_run={cfg.dry_run}"
    )
    logger.info(
        f"filters roi={cfg.min_roi_bps}..{cfg.max_roi_bps}bps odds={cfg.min_american_odds}..{cfg.max_american_odds} "
        f"live_age={cfg.live_selection_max_age_sec}s pregame_age={cfg.pregame_selection_max_age_sec}s"
    )

    full_rebuild(computer, store, cfg.sports)
    if once:
        return

    channels = [f"odds_updates:{sport}" for sport in cfg.sports]
    pubsub = redis_client.pubsub(ignore_subscribe_messages=True)
    pubsub.subscribe(*channels)
    logger.info(f"Subscribed to {', '.join(channels)}")

    pending_scopes: Set[Scope] = set()
    pending_expand_events: Set[Tuple[str, str]] = set()
    last_flush = time.time()
    last_rebuild = time.time()

    while RUNNING:
        try:
            message = pubsub.get_message(timeout=0.25)
            if message and message.get("type") == "message":
                payload = parse_json(message.get("data")) or {}
                scopes, expand_events = scopes_from_update_message(payload, sports_set, cfg.expand_capped_events)
                pending_scopes.update(scopes)
                pending_expand_events.update(expand_events)

            now = time.time()
            debounce_elapsed = (now - last_flush) * 1000 >= cfg.debounce_ms
            if pending_expand_events and debounce_elapsed:
                events = set(pending_expand_events)
                pending_expand_events.clear()
                expanded_scopes: Set[Scope] = set()
                by_sport: Dict[str, List[str]] = {}
                for sport, event_id in events:
                    by_sport.setdefault(sport, []).append(event_id)
                for sport, event_ids in by_sport.items():
                    expanded_scopes.update(computer.get_scopes_for_events(sport, event_ids))
                pending_scopes.update(expanded_scopes)

            if pending_scopes and debounce_elapsed:
                scopes = set(pending_scopes)
                pending_scopes.clear()
                batch_started = time.time()
                stats = recompute_scopes(computer, store, scopes)
                duration_ms = int((time.time() - batch_started) * 1000)
                logger.info(
                    f"incremental scopes={stats['scopes']} rows={stats['rows']} "
                    f"diff=+{stats['adds']}/~{stats['updates']}/-{stats['deletes']} errors={stats['errors']} "
                    f"duration={duration_ms}ms"
                )
                touched_sports = sorted({scope.sport for scope in scopes})
                write_worker_stats(redis_client, cfg, "incremental", stats, duration_ms, touched_sports)
                last_flush = now

            if cfg.full_rebuild_sec > 0 and now - last_rebuild >= cfg.full_rebuild_sec:
                full_rebuild(computer, store, cfg.sports)
                last_rebuild = time.time()

        except redis.exceptions.ConnectionError as exc:
            logger.error(f"Redis connection error: {exc}; reconnecting in 2s")
            time.sleep(2)
            pubsub = redis_client.pubsub(ignore_subscribe_messages=True)
            pubsub.subscribe(*channels)
        except Exception as exc:
            logger.exception(f"Worker loop error: {exc}")
            time.sleep(1)

    try:
        pubsub.close()
    except Exception:
        pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Realtime in-house arbitrage worker")
    parser.add_argument("--env-file", default=DEFAULT_ENV_FILE, help="Environment file to load")
    parser.add_argument("--log-file", default=DEFAULT_LOG_FILE, help="Log file path")
    parser.add_argument("--sports", default=None, help="Comma-separated sport keys")
    parser.add_argument("--production", action="store_true", help="Write production arbs:* keys instead of the v2 shadow prefix")
    parser.add_argument("--dry-run", action="store_true", help="Compute and diff without writing Redis")
    parser.add_argument("--once", action="store_true", help="Run one full rebuild and exit")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    load_dotenv(args.env_file, override=False)
    setup_logging(args.log_file)

    cfg = build_config(args)
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    redis_client = get_redis_client()
    redis_client.ping()
    logger.info("Redis connection successful")
    run_worker(redis_client, cfg, once=args.once)


if __name__ == "__main__":
    main()
