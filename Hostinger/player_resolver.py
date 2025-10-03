from __future__ import annotations

import os
import json
import time
import unicodedata
import re
from typing import Dict, Optional, Tuple, Any, List

from loguru import logger
import redis

# =============================================================================
# Redis client (Upstash via redis-py)
# =============================================================================

_redis: Optional[redis.Redis] = None

def redis_client() -> redis.Redis:
    """
    Returns a singleton redis-py client configured for Upstash.
    Prefers UPSTASH_REDIS_URL (rediss://:password@host:port) if present.
    Otherwise derives host/port from UPSTASH_REDIS_REST_URL and uses the REST token as password.
    """
    global _redis
    if _redis is not None:
        return _redis

    url = os.getenv("UPSTASH_REDIS_URL")
    if url:
        _redis = redis.from_url(url, ssl=True, decode_responses=True)
        return _redis

    rest_url = os.environ["UPSTASH_REDIS_REST_URL"]          # e.g. https://xxxxx.upstash.io
    token    = os.environ["UPSTASH_REDIS_REST_TOKEN"]
    host     = rest_url.replace("https://", "").split("/")[0]
    _redis   = redis.Redis(host=host, port=6379, password=token, ssl=True, decode_responses=True)
    return _redis

def kv_get(key: str) -> Optional[str]:
    return redis_client().get(key)

def kv_set(key: str, value: str, ex: Optional[int] = None) -> None:
    redis_client().set(key, value, ex=ex)

def hget(key: str, field: str) -> Optional[str]:
    return redis_client().hget(key, field)

def hset(key: str, field: str, value: str) -> None:
    redis_client().hset(key, field, value)

def sadd(key: str, member: str) -> None:
    redis_client().sadd(key, member)

def zadd(key: str, score: int, member: str) -> None:
    redis_client().zadd(key, {member: score})

# =============================================================================
# Supabase client (lazy + env-agnostic)
# =============================================================================

_sb = None

def _supabase_creds() -> Tuple[str, str]:
    """
    Accept multiple env var names so it works with your current .env.
    Recommended: SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY
    Fallbacks:   NEXT_PUBLIC_SUPABASE_URL + SUPABASE_KEY or NEXT_PUBLIC_SUPABASE_ANON_KEY
    """
    url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
    key = (os.getenv("SUPABASE_SERVICE_ROLE_KEY")
           or os.getenv("SUPABASE_KEY")
           or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY"))

    if not url or not key:
        raise RuntimeError(
            "Supabase creds missing. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY "
            "in /opt/oddsmash/.env (we can fall back to NEXT_PUBLIC_* for development)."
        )
    if key == os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY") and not (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY")
    ):
        logger.warning("Using ANON key in player_resolver; prefer SUPABASE_SERVICE_ROLE_KEY for server reads.")
    return url, key

def supabase_client():
    global _sb
    if _sb is None:
        from supabase import create_client
        url, key = _supabase_creds()
        _sb = create_client(url, key)
    return _sb

# =============================================================================
# Name normalization
# =============================================================================

def normalize_name(name: str) -> str:
    """
    Lowercase ASCII, remove punctuation-like marks and common suffixes, collapse whitespace.
    """
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.encode("ascii", "ignore").decode("ascii")
    s = s.lower()
    s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", "", s)
    # Remove dots entirely so initials like "A.J." → "aj" (helps match books that drop dots)
    # Keep hyphens/slashes as spaces to split compounds consistently
    # Also remove straight apostrophes so "De'Von" → "devon"
    s = s.replace(".", "").replace("'", "").replace("-", " ").replace("/", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s

def _cache_key(sport: str) -> str:
    return f"playercache:{sport}:v1"

# =============================================================================
# Sport → table/column config
# =============================================================================

SPORT_CONFIG: Dict[str, Dict] = {
    "mlb": {
        "table": "mlb_players",
        "id_col": "player_id",
        "name_col": "full_name",
        "position_col": "position_abbreviation",
        "team_join": "mlb_teams",
        "team_abbr_col": "abbreviation",
        # default id_type = int
    },
    "wnba": {
        "table": "wnba_players",
        "id_col": "player_id",
        "name_col": "player_name",
        "team_abbr_on_row": "team_abbreviation",
        "team_id_col": "team_id",
        "team_name_join": "wnba_teams",
        "team_name_col": "name",
        "team_name_join_inner": True,   # matches your Pipedream inner join
        # default id_type = int
    },
    "nfl": {
        "table": "nfl_players",
        "id_col": "player_id",
        "name_col": "full_name",
        "position_col": "position", 
        "sleeper_id_col": "sleeper_id",             # NEW
        "espn_id_col": "espn_id",                   # optional
        "yahoo_id_col": "yahoo_id",                 # optional
        "headshot_url_col": "headshot_url",         # optional
        "team_abbr_on_row": "team_abbreviation",
        "team_id_col": "team_id",
        "team_name_table": "nfl_teams",
        "team_name_table_id_col": "team_id",
        "team_name_table_name_col": "team_name",
        "id_type": "str",               # NFL player_id like "00-0040541"
    },
    # add nba/ncaaf/ncaab similarly when needed
}

# =============================================================================
# Helpers: ID coercion and Supabase pagination
# =============================================================================

def _coerce_pid_for_sport(sport: str, raw):
    """Return the right type for player_id based on SPORT_CONFIG."""
    if SPORT_CONFIG.get(sport, {}).get("id_type") == "str":
        return str(raw)
    try:
        return int(raw)
    except Exception:
        # If conversion fails, keep as string rather than crashing
        return str(raw)

def _sb_fetch_all(table: str, select: str, order_by: Optional[str] = None, page_size: int = 1000) -> List[Dict[str, Any]]:
    """
    Fetch ALL rows with paging; avoids PostgREST default limits (often ~1k).
    """
    sb = supabase_client()
    rows: List[Dict[str, Any]] = []
    start = 0
    while True:
        q = sb.table(table).select(select)
        if order_by:
            q = q.order(order_by)
        batch = q.range(start, start + page_size - 1).execute().data
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < page_size:
            break
        start += page_size
    return rows

# =============================================================================
# Generic loaders / warmer
# =============================================================================

def load_players_from_supabase_generic(sport: str, teams_filter: Optional[list[str]] = None) -> Dict[str, Dict]:
    """
    Generic loader using SPORT_CONFIG.
    Returns:
      { norm_name: {player_id, team_abbr, team_id, team_name, full_name, position?, sleeper_id?} }
    """
    cfg = SPORT_CONFIG.get(sport)
    if not cfg:
        raise NotImplementedError(f"No SPORT_CONFIG for sport={sport}")

    # Build select clause for players
    base_cols = [cfg["id_col"], cfg["name_col"]]

    if "position_col" in cfg:
        base_cols.append(cfg["position_col"])

    if "sleeper_id_col" in cfg:
        base_cols.append(cfg["sleeper_id_col"])

    if "espn_id_col" in cfg:
        base_cols.append(cfg["espn_id_col"])

    if "yahoo_id_col" in cfg:
        base_cols.append(cfg["yahoo_id_col"])

    if "headshot_url_col" in cfg:
        base_cols.append(cfg["headshot_url_col"])

    if "team_abbr_on_row" in cfg:
        base_cols.append(cfg["team_abbr_on_row"])

    if "team_id_col" in cfg:
        base_cols.append(cfg["team_id_col"])

    select_parts = [",".join(base_cols)]

    # Team abbreviation via join (MLB)
    team_join = cfg.get("team_join")
    team_abbr_col = cfg.get("team_abbr_col")
    if team_join and team_abbr_col:
        select_parts.append(f"{team_join}({team_abbr_col})")

    # Team name via join (WNBA)
    team_name_join = cfg.get("team_name_join")
    team_name_col  = cfg.get("team_name_col")
    team_name_join_inner = cfg.get("team_name_join_inner", False)
    if team_name_join and team_name_col:
        join_expr = f"{team_name_join}!inner ({team_name_col})" if team_name_join_inner else f"{team_name_join}({team_name_col})"
        select_parts.append(join_expr)

    select_str = ",".join(select_parts)

    # Fetch players
    players = _sb_fetch_all(cfg["table"], select_str, order_by=cfg["id_col"], page_size=1000)
    logger.info(f"{sport.upper()}: fetched {len(players)} players from Supabase")

    # Separate team-name table (NFL)
    team_name_map: Dict[str, str] = {}
    if cfg.get("team_name_table"):
        ttable = cfg["team_name_table"]
        tidcol = cfg.get("team_name_table_id_col", "team_id")
        tname  = cfg.get("team_name_table_name_col", "team_name")
        trows  = _sb_fetch_all(ttable, f"{tidcol},{tname}", order_by=tidcol, page_size=200)
        team_name_map = {str(r[tidcol]): r[tname] for r in trows}
        logger.info(f"{sport.upper()}: fetched {len(team_name_map)} teams from {ttable}")

    out: Dict[str, Dict] = {}
    tset = set([t.upper() for t in teams_filter]) if teams_filter else None

    for r in players:
        pid_raw   = r[cfg["id_col"]]
        pid       = _coerce_pid_for_sport(sport, pid_raw)
        full_name = r[cfg["name_col"]]
        nm        = normalize_name(full_name)

        # Optional fields
        position   = r.get(cfg["position_col"]) if cfg.get("position_col") else None
        sleeper_id = r.get(cfg["sleeper_id_col"]) if cfg.get("sleeper_id_col") else None
        espn_id    = r.get(cfg["espn_id_col"]) if cfg.get("espn_id_col") else None
        yahoo_id   = r.get(cfg["yahoo_id_col"]) if cfg.get("yahoo_id_col") else None
        headshot   = r.get(cfg["headshot_url_col"]) if cfg.get("headshot_url_col") else None

        # team abbrev
        team_abbr = None
        if cfg.get("team_abbr_on_row"):
            team_abbr = r.get(cfg["team_abbr_on_row"])
        elif team_join and team_abbr_col:
            team_abbr = (r.get(team_join) or {}).get(team_abbr_col)

        # team id
        team_id = r.get(cfg["team_id_col"]) if cfg.get("team_id_col") else None

        # team name
        tn = None
        if team_name_join and team_name_col:
            tn = (r.get(team_name_join) or {}).get(team_name_col)
        elif team_name_map and team_id is not None:
            tn = team_name_map.get(str(team_id))

        if tset and (team_abbr or "").upper() not in tset:
            continue

        out[nm] = {
            "player_id":  pid,
            "team_abbr":  team_abbr,
            "team_id":    team_id,
            "team_name":  tn,
            "full_name":  full_name,
            "position":   position,
            "sleeper_id": sleeper_id,
            "espn_id":    espn_id,
            "yahoo_id":   yahoo_id,
            "headshot_url": headshot,
        }

    return out

def warm_player_cache(sport: str, teams_filter: Optional[list[str]] = None, ttl_sec: int = 24*3600) -> Dict[str, Dict]:
    data = load_players_from_supabase_generic(sport, teams_filter)
    key = _cache_key(sport)
    kv_set(key, json.dumps(data, separators=(",",":")), ex=ttl_sec)
    logger.info(f"Warmed {key} with {len(data)} players (ttl={ttl_sec}s)")
    # also record a simple health/key count
    zadd("updated:players", int(time.time()), f"{sport}:{len(data)}")
    return data

def _load_cache_or_warm(sport: str) -> Dict[str, Dict]:
    raw = kv_get(_cache_key(sport))
    if raw:
        try:
            return json.loads(raw)
        except Exception:
            logger.warning("Corrupt player cache; rebuilding...")
    return warm_player_cache(sport)

# =============================================================================
# Overrides / Vendor mappings
# =============================================================================

def set_override(sport: str, full_name: str, player_id) -> None:
    """Manually map a name to a player_id (kept as string in Redis)."""
    nm = normalize_name(full_name)
    hset(f"playeroverrides:{sport}", nm, str(player_id))

def remember_vendor_mapping(sport: str, vendor: str, vendor_player_id: str, player_id, ttl_days: int = 7) -> None:
    """Cache vendor->internal mapping for faster future resolution."""
    kv_set(f"playerx:{sport}:{vendor}:{vendor_player_id}", str(player_id), ex=ttl_days * 86400)

# =============================================================================
# Resolver (uses in-process cache backed by Redis)
# =============================================================================

_PLAYER_CACHE_MAP: Dict[str, Dict[str, Any]] = {}

def resolve_player(
    sport: str,
    full_name: Optional[str] = None,
    team_abbr: Optional[str] = None,
    vendor: Optional[str] = None,
    vendor_player_id: Optional[str] = None,
) -> Optional[Dict]:
    global _PLAYER_CACHE_MAP

    # 1) vendor mapping
    if vendor and vendor_player_id:
        pid = kv_get(f"playerx:{sport}:{vendor}:{vendor_player_id}")
        if pid:
            return {
                "player_id": _coerce_pid_for_sport(sport, pid),
                "team_abbr": team_abbr,
                "full_name": full_name or "",
                "source": "vendor_map",
            }

    if not full_name:
        return None

    nm = normalize_name(full_name)

    # 2) manual overrides
    ov = hget(f"playeroverrides:{sport}", nm)
    if ov:
        return {
            "player_id": _coerce_pid_for_sport(sport, ov),
            "team_abbr": team_abbr,
            "full_name": full_name,
            "source": "override",
        }

    # 3) in-process + Redis cache
    cache = _PLAYER_CACHE_MAP.get(sport)
    if cache is None:
        cache = _load_cache_or_warm(sport)  # One Redis call
        _PLAYER_CACHE_MAP[sport] = cache

    hit = cache.get(nm)
    if hit:
        if team_abbr and hit.get("team_abbr") and team_abbr != hit["team_abbr"]:
            return {
                "player_id": hit["player_id"],
                "team_abbr": hit.get("team_abbr"),
                "team_id":   hit.get("team_id"),
                "team_name": hit.get("team_name"),
                "full_name": hit.get("full_name") or full_name,
                "source": "cache_name_mismatch",
            }
        return {
            "player_id": hit["player_id"],
            "team_abbr": hit.get("team_abbr"),
            "team_id":   hit.get("team_id"),
            "team_name": hit.get("team_name"),
            "full_name": hit.get("full_name") or full_name,
            "source": "cache_name",
        }

    # 4) miss → record for review
    sadd(f"unresolved:{sport}", json.dumps({
        "name": full_name, "team": team_abbr, "sport": sport, "ts": int(time.time())
    }))
    return None