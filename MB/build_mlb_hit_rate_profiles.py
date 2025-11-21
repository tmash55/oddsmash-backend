#!/usr/bin/env python3
"""Build MLB hit rate profiles from batting/pitching game logs.

Key behavior:
- Uses MLB game schedule from `mlb_games` to build profile rows.
- L5/L10/L20 windows prefer current-season games and roll into prior season
  when current-season sample is short (e.g., early 2026 uses late-2025 games).
- Writes to `mlb_hit_rate_profiles` with upsert on (player_id, market, game_id).
"""

from __future__ import annotations

import argparse
import os
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import mean
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover
    load_dotenv = None

GAMES_TABLE = "mlb_games"
PLAYERS_TABLE = "mlb_players_hr"
TEAMS_TABLE = "mlb_teams"
HIT_RATE_TABLE = "mlb_hit_rate_profiles"
BATTING_LOGS_TABLE = "mlb_batting_game_logs"
PITCHING_LOGS_TABLE = "mlb_pitching_game_logs"

HITTER_MARKET_TO_COLUMN = {
    "player_hits": "hits",
    "player_total_bases": "total_bases",
    "player_home_runs": "home_runs",
    "player_runs_scored": "runs",
    "player_rbi": "rbi",
}

PITCHER_MARKET_TO_COLUMN = {
    "pitcher_strikeouts": "strike_outs",
}

DEFAULT_MARKETS = ",".join(
    [
        "player_hits",
        "player_total_bases",
        "player_home_runs",
        "player_runs_scored",
        "player_rbi",
        "pitcher_strikeouts",
    ]
)

NULL_STRINGS = {"", "-", "--", "---", ".---", "-.--", "-.---", "N/A", "NA", "null", "None"}


def load_environment() -> None:
    if load_dotenv is None:
        return

    script_path = Path(__file__).resolve()
    project_root = script_path.parents[1]
    candidates = [
        os.getenv("ODDSMASH_ENV_FILE"),
        "/opt/oddsmash/.env",
        str(project_root / ".env"),
        ".env",
    ]
    for env_file in candidates:
        if env_file and os.path.exists(env_file):
            load_dotenv(env_file, override=False)


# Match NBA script behavior: auto-load env vars from /opt/oddsmash/.env when present.
load_environment()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build MLB hit rate profiles for upcoming slate or date range.")
    parser.add_argument("--mode", choices=["daily", "backfill"], default="daily")
    parser.add_argument("--start-season", type=int, default=2023)
    parser.add_argument("--end-season", type=int, default=date.today().year)
    parser.add_argument("--date", default="", help="Daily mode anchor date YYYY-MM-DD (default today).")
    parser.add_argument("--lookback-days", type=int, default=0, help="Daily mode lookback from --date.")
    parser.add_argument("--lookahead-days", type=int, default=1, help="Daily mode lookahead from --date.")
    parser.add_argument(
        "--next-game-only",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Daily mode: keep only each team's next upcoming game in window.",
    )
    parser.add_argument(
        "--game-types",
        default="R",
        help="Comma-separated MLB game types to include from mlb_games (default R).",
    )
    parser.add_argument(
        "--markets",
        default=DEFAULT_MARKETS,
        help="Comma-separated markets. Supported hitter and pitcher markets.",
    )
    parser.add_argument(
        "--line-mode",
        choices=["none", "last_known", "season_avg", "last_known_or_season_avg"],
        default="last_known_or_season_avg",
        help="How to set line before odds ingestion is live.",
    )
    parser.add_argument(
        "--round-line-half",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Round estimated lines to nearest 0.5.",
    )
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument(
        "--games-per-upsert",
        type=int,
        default=50,
        help="Process this many games per chunk before upsert (memory safety).",
    )
    parser.add_argument(
        "--include-game-logs",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Include game_logs JSON payload in profiles (disabled by default for backfill memory usage).",
    )
    parser.add_argument(
        "--game-log-limit",
        type=int,
        default=20,
        help="Max historical logs stored per profile when --include-game-logs is enabled.",
    )
    parser.add_argument("--max-games", type=int, default=0, help="Optional cap for testing.")
    parser.add_argument("--max-profiles", type=int, default=0, help="Optional cap for testing.")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def supabase_creds() -> tuple[str, str]:
    url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
    key = (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        or os.getenv("SUPABASE_KEY")
        or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
    )
    if not url or not key:
        raise RuntimeError("Missing Supabase credentials. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.")
    return url.rstrip("/"), key


def build_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=5,
        backoff_factor=0.4,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text in NULL_STRINGS:
        return None
    return text


def as_float(value: Any) -> float | None:
    text = clean_text(value)
    if text is None:
        return None
    if text and set(text) <= {"-", "."}:
        return None
    if text.startswith("."):
        text = "0" + text
    if text.startswith("-."):
        text = text.replace("-.", "-0.", 1)
    try:
        return float(text)
    except ValueError:
        return None


def as_date(value: Any) -> date | None:
    if not value:
        return None
    text = str(value)
    if "T" in text:
        text = text.split("T", 1)[0]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def batched(items: list[Any], size: int) -> Iterable[list[Any]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def in_filter(values: Iterable[Any]) -> str:
    return "(" + ",".join(str(v) for v in values) + ")"


def fetch_paginated_rows(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    table_name: str,
    base_params: dict[str, str],
    page_size: int = 1000,
) -> list[dict[str, Any]]:
    endpoint = f"{supabase_url}/rest/v1/{table_name}"
    headers = {"apikey": supabase_key, "Authorization": f"Bearer {supabase_key}"}

    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        params = dict(base_params)
        params["limit"] = str(page_size)
        params["offset"] = str(offset)
        response = session.get(endpoint, params=params, headers=headers, timeout=120)
        response.raise_for_status()
        batch = response.json()
        if not isinstance(batch, list):
            raise RuntimeError(f"Unexpected response from {table_name}")
        rows.extend(batch)
        if len(batch) < page_size:
            break
        offset += page_size
    return rows


def upsert_batches(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    table_name: str,
    rows: list[dict[str, Any]],
    on_conflict: str,
    batch_size: int,
) -> None:
    if not rows:
        return

    endpoint = f"{supabase_url}/rest/v1/{table_name}"
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    params = {"on_conflict": on_conflict}

    for chunk in batched(rows, batch_size):
        response = session.post(endpoint, params=params, json=chunk, headers=headers, timeout=120)
        if response.status_code >= 300:
            raise RuntimeError(
                f"Upsert failed for {table_name}: {response.status_code} {response.text[:400]}"
            )


def parse_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def round_half(value: float) -> float:
    return round(value * 2) / 2.0


def parse_anchor_date(value: str) -> date:
    if not value:
        return date.today()
    return date.fromisoformat(value)


def fetch_target_games(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    args: argparse.Namespace,
    allowed_game_types: set[str],
) -> list[dict[str, Any]]:
    base_params: dict[str, str] = {
        "select": (
            "game_id,game_date,season,game_type,status,status_code,"
            "home_id,away_id,home_name,away_name,home_probable_pitcher_id,away_probable_pitcher_id"
        ),
        "order": "game_date.asc,game_id.asc",
        "game_id": "not.is.null",
        "game_date": "not.is.null",
    }

    anchor = parse_anchor_date(args.date) if args.mode == "daily" else None
    start_day = None
    end_day = None

    if args.mode == "daily":
        start_day = anchor - timedelta(days=max(0, args.lookback_days))
        end_day = anchor + timedelta(days=max(0, args.lookahead_days))
        # We can safely apply lower bound in SQL and upper bound in Python filter.
        rows = fetch_paginated_rows(
            session,
            supabase_url,
            supabase_key,
            GAMES_TABLE,
            {
                **base_params,
                "game_date": f"gte.{start_day.isoformat()}",
            },
        )
    else:
        season_values = list(range(args.start_season, args.end_season + 1))
        rows = fetch_paginated_rows(
            session,
            supabase_url,
            supabase_key,
            GAMES_TABLE,
            {
                **base_params,
                "season": f"in.{in_filter(season_values)}",
            },
        )

    games: list[dict[str, Any]] = []
    for row in rows:
        game_type = (clean_text(row.get("game_type")) or "").upper()
        if allowed_game_types and game_type not in allowed_game_types:
            continue
        game_date = as_date(row.get("game_date"))
        if game_date is None:
            continue

        if args.mode == "daily":
            if start_day is None or end_day is None:
                continue
            if game_date < start_day or game_date > end_day:
                continue

        game = {
            "game_id": as_int(row.get("game_id")),
            "game_date": game_date,
            "season": as_int(row.get("season")),
            "game_type": game_type,
            "home_id": as_int(row.get("home_id")),
            "away_id": as_int(row.get("away_id")),
            "home_name": clean_text(row.get("home_name")),
            "away_name": clean_text(row.get("away_name")),
            "home_probable_pitcher_id": as_int(row.get("home_probable_pitcher_id")),
            "away_probable_pitcher_id": as_int(row.get("away_probable_pitcher_id")),
        }
        if game["game_id"] is None or game["home_id"] is None or game["away_id"] is None:
            continue
        games.append(game)

    if args.max_games > 0:
        games = games[: args.max_games]
    return games


def filter_next_game_per_team(games: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not games:
        return games
    ordered = sorted(games, key=lambda g: (g["game_date"], g["game_id"]))
    picked_team_ids: set[int] = set()
    picked_game_ids: set[int] = set()
    for game in ordered:
        home_id = game["home_id"]
        away_id = game["away_id"]
        if home_id not in picked_team_ids or away_id not in picked_team_ids:
            picked_game_ids.add(game["game_id"])
        picked_team_ids.add(home_id)
        picked_team_ids.add(away_id)
    return [g for g in ordered if g["game_id"] in picked_game_ids]


def fetch_team_map(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
) -> dict[int, dict[str, Any]]:
    rows = fetch_paginated_rows(
        session,
        supabase_url,
        supabase_key,
        TEAMS_TABLE,
        {"select": "team_id,name,abbreviation,primary_color,secondary_color,accent_color"},
    )
    out: dict[int, dict[str, Any]] = {}
    for row in rows:
        team_id = as_int(row.get("team_id"))
        if team_id is None:
            continue
        out[team_id] = {
            "name": clean_text(row.get("name")),
            "abbreviation": clean_text(row.get("abbreviation")),
            "primary_color": clean_text(row.get("primary_color")),
            "secondary_color": clean_text(row.get("secondary_color")),
            "accent_color": clean_text(row.get("accent_color")),
        }
    return out


def fetch_player_map(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
) -> dict[int, dict[str, Any]]:
    rows = fetch_paginated_rows(
        session,
        supabase_url,
        supabase_key,
        PLAYERS_TABLE,
        {"select": "mlb_player_id,name,team_id,position,pos_abbr,status,status_code"},
    )
    out: dict[int, dict[str, Any]] = {}
    for row in rows:
        pid = as_int(row.get("mlb_player_id"))
        if pid is None:
            continue
        out[pid] = {
            "name": clean_text(row.get("name")),
            "team_id": as_int(row.get("team_id")),
            "position": clean_text(row.get("position")),
            "pos_abbr": clean_text(row.get("pos_abbr")),
            "status": clean_text(row.get("status")),
            "status_code": clean_text(row.get("status_code")),
        }
    return out


def build_hitter_pool_by_team(player_map: dict[int, dict[str, Any]]) -> dict[int, set[int]]:
    pool: dict[int, set[int]] = defaultdict(set)
    pitcher_tags = {"P", "SP", "RP", "CP", "TP"}
    active_tags = {"A"}
    for player_id, info in player_map.items():
        team_id = as_int(info.get("team_id"))
        if team_id is None:
            continue
        status_code = (clean_text(info.get("status_code")) or "").upper()
        if status_code and status_code not in active_tags:
            continue
        pos_abbr = (clean_text(info.get("pos_abbr")) or "").upper()
        if pos_abbr in pitcher_tags:
            continue
        pool[team_id].add(player_id)
    return pool


def fetch_batting_logs(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    team_ids: list[int],
    seasons: list[int],
    game_types: list[str],
    max_game_date: date,
) -> list[dict[str, Any]]:
    if not team_ids or not seasons:
        return []
    rows = fetch_paginated_rows(
        session,
        supabase_url,
        supabase_key,
        BATTING_LOGS_TABLE,
        {
            "select": (
                "player_id,team_id,opponent_team_id,game_id,official_date,season,game_type,"
                "hits,total_bases,home_runs,runs,rbi"
            ),
            "team_id": f"in.{in_filter(sorted(set(team_ids)))}",
            "season": f"in.{in_filter(sorted(set(seasons)))}",
            "game_type": f"in.{in_filter(game_types)}",
            "official_date": f"lte.{max_game_date.isoformat()}",
            "order": "official_date.desc,game_id.desc",
        },
    )
    out: list[dict[str, Any]] = []
    for row in rows:
        official_date = as_date(row.get("official_date"))
        player_id = as_int(row.get("player_id"))
        if official_date is None or player_id is None:
            continue
        out.append(
            {
                "player_id": player_id,
                "team_id": as_int(row.get("team_id")),
                "opponent_team_id": as_int(row.get("opponent_team_id")),
                "game_id": as_int(row.get("game_id")),
                "official_date": official_date,
                "season": as_int(row.get("season")),
                "game_type": clean_text(row.get("game_type")),
                "hits": as_float(row.get("hits")),
                "total_bases": as_float(row.get("total_bases")),
                "home_runs": as_float(row.get("home_runs")),
                "runs": as_float(row.get("runs")),
                "rbi": as_float(row.get("rbi")),
            }
        )
    return out


def fetch_pitching_logs(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    pitcher_ids: list[int],
    team_ids: list[int],
    seasons: list[int],
    game_types: list[str],
    max_game_date: date,
) -> list[dict[str, Any]]:
    if not seasons:
        return []
    filters = {
        "select": (
            "player_id,team_id,opponent_team_id,game_id,official_date,season,game_type,"
            "strike_outs,games_started"
        ),
        "season": f"in.{in_filter(sorted(set(seasons)))}",
        "game_type": f"in.{in_filter(game_types)}",
        "official_date": f"lte.{max_game_date.isoformat()}",
        "order": "official_date.desc,game_id.desc",
    }
    if pitcher_ids:
        filters["player_id"] = f"in.{in_filter(sorted(set(pitcher_ids)))}"
    elif team_ids:
        filters["team_id"] = f"in.{in_filter(sorted(set(team_ids)))}"
    else:
        return []
    rows = fetch_paginated_rows(
        session,
        supabase_url,
        supabase_key,
        PITCHING_LOGS_TABLE,
        filters,
    )
    out: list[dict[str, Any]] = []
    for row in rows:
        official_date = as_date(row.get("official_date"))
        player_id = as_int(row.get("player_id"))
        if official_date is None or player_id is None:
            continue
        out.append(
            {
                "player_id": player_id,
                "team_id": as_int(row.get("team_id")),
                "opponent_team_id": as_int(row.get("opponent_team_id")),
                "game_id": as_int(row.get("game_id")),
                "official_date": official_date,
                "season": as_int(row.get("season")),
                "game_type": clean_text(row.get("game_type")),
                "strike_outs": as_float(row.get("strike_outs")),
                "games_started": as_int(row.get("games_started")),
            }
        )
    return out


def build_logs_indexes(
    rows: list[dict[str, Any]],
) -> tuple[dict[int, dict[int, list[dict[str, Any]]]], dict[int, set[int]]]:
    by_player_season: dict[int, dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    by_team_players: dict[int, set[int]] = defaultdict(set)
    for row in rows:
        player_id = as_int(row.get("player_id"))
        season = as_int(row.get("season"))
        team_id = as_int(row.get("team_id"))
        if player_id is None or season is None:
            continue
        by_player_season[player_id][season].append(row)
        if team_id is not None:
            by_team_players[team_id].add(player_id)

    for player_seasons in by_player_season.values():
        for season_rows in player_seasons.values():
            season_rows.sort(key=lambda r: (r["official_date"], r.get("game_id") or 0), reverse=True)
    return by_player_season, by_team_players


def fetch_recent_lines_map(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    max_days: int = 14,
) -> dict[tuple[int, str], float]:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=max_days)).isoformat()
    rows = fetch_paginated_rows(
        session,
        supabase_url,
        supabase_key,
        HIT_RATE_TABLE,
        {
            "select": "player_id,market,line,updated_at",
            "line": "not.is.null",
            "updated_at": f"gte.{cutoff}",
            "order": "updated_at.desc",
        },
    )
    out: dict[tuple[int, str], float] = {}
    for row in rows:
        player_id = as_int(row.get("player_id"))
        market = clean_text(row.get("market"))
        line = as_float(row.get("line"))
        if player_id is None or market is None or line is None:
            continue
        key = (player_id, market)
        if key not in out:
            out[key] = line
    return out


def get_combined_logs(
    logs_by_player_season: dict[int, dict[int, list[dict[str, Any]]]],
    player_id: int,
    game_season: int,
    game_date: date,
) -> list[dict[str, Any]]:
    current_logs = [
        row
        for row in logs_by_player_season.get(player_id, {}).get(game_season, [])
        if row["official_date"] < game_date
    ]
    prev_logs = [
        row
        for row in logs_by_player_season.get(player_id, {}).get(game_season - 1, [])
        if row["official_date"] < game_date
    ]
    combined = current_logs + prev_logs
    combined.sort(key=lambda r: (r["official_date"], r.get("game_id") or 0), reverse=True)
    return combined


def compute_window(values: list[float], line: float | None, size: int) -> tuple[float | None, float | None, int]:
    if not values:
        return None, None, 0
    window = values[:size]
    if not window:
        return None, None, 0
    avg = round(mean(window), 3)
    pct = None
    if line is not None:
        pct = round((sum(1 for v in window if v >= line) / len(window)) * 100, 1)
    return pct, avg, len(window)


def compute_season(values: list[float], line: float | None) -> tuple[float | None, float | None, int]:
    if not values:
        return None, None, 0
    avg = round(mean(values), 3)
    pct = None
    if line is not None:
        pct = round((sum(1 for v in values if v >= line) / len(values)) * 100, 1)
    return pct, avg, len(values)


def compute_hit_streak(values: list[float], line: float | None) -> int | None:
    if line is None:
        return None
    streak = 0
    for value in values:
        if value >= line:
            streak += 1
        else:
            break
    return streak


def choose_line(
    player_id: int,
    market: str,
    game_season: int,
    season_values: dict[int, list[float]],
    existing_lines: dict[tuple[int, str], float],
    line_mode: str,
    round_line_half: bool,
) -> tuple[float | None, str | None]:
    def normalize_prop_line(raw_line: float | None) -> float | None:
        if raw_line is None:
            return None
        # For current MLB prop markets, a 0.0 line is not useful for betting.
        # Clamp to 0.5 minimum so profiles align to real sportsbook-style lines.
        if raw_line < 0.5:
            raw_line = 0.5
        return round(float(raw_line), 3)

    if line_mode in {"last_known", "last_known_or_season_avg"}:
        existing = existing_lines.get((player_id, market))
        if existing is not None:
            return normalize_prop_line(existing), "last_known"

    if line_mode in {"season_avg", "last_known_or_season_avg"}:
        est_values = season_values.get(game_season - 1) or season_values.get(game_season) or []
        if est_values:
            est_line = mean(est_values)
            if round_line_half:
                est_line = round_half(est_line)
            return normalize_prop_line(est_line), f"season_avg_{game_season - 1}"

    return None, None


def build_game_logs_payload(logs: list[dict[str, Any]], stat_col: str, limit: int = 20) -> list[dict[str, Any]]:
    payload: list[dict[str, Any]] = []
    for row in logs[:limit]:
        stat_value = as_float(row.get(stat_col))
        payload.append(
            {
                "game_id": row.get("game_id"),
                "date": row["official_date"].isoformat(),
                "opponent_team_id": row.get("opponent_team_id"),
                "market_stat": stat_value,
                "is_home": row.get("is_home"),
            }
        )
    return payload


def select_fallback_pitcher(
    team_id: int,
    game_season: int,
    game_date: date,
    pitching_players_by_team: dict[int, set[int]],
    pitching_logs_by_player_season: dict[int, dict[int, list[dict[str, Any]]]],
) -> int | None:
    best_pid: int | None = None
    best_started_date: date | None = None
    best_any_date: date | None = None

    for pid in sorted(pitching_players_by_team.get(team_id, set())):
        logs = get_combined_logs(pitching_logs_by_player_season, pid, game_season, game_date)
        if not logs:
            continue

        last_start_date = None
        for row in logs:
            if (as_int(row.get("games_started")) or 0) > 0:
                last_start_date = row["official_date"]
                break

        if last_start_date is not None:
            if best_started_date is None or last_start_date > best_started_date:
                best_started_date = last_start_date
                best_pid = pid
            continue

        last_any_date = logs[0]["official_date"]
        if best_started_date is None and (best_any_date is None or last_any_date > best_any_date):
            best_any_date = last_any_date
            best_pid = pid

    return best_pid


def build_profiles(
    games: list[dict[str, Any]],
    player_map: dict[int, dict[str, Any]],
    team_map: dict[int, dict[str, Any]],
    batting_logs_by_player_season: dict[int, dict[int, list[dict[str, Any]]]],
    hitter_pool_by_team: dict[int, set[int]],
    batting_players_by_team: dict[int, set[int]],
    pitching_logs_by_player_season: dict[int, dict[int, list[dict[str, Any]]]],
    pitching_players_by_team: dict[int, set[int]],
    hitter_markets: dict[str, str],
    pitcher_markets: dict[str, str],
    existing_lines: dict[tuple[int, str], float],
    line_mode: str,
    round_line_half: bool,
    include_game_logs: bool,
    game_log_limit: int,
    max_profiles: int,
) -> list[dict[str, Any]]:
    profiles: list[dict[str, Any]] = []
    now_iso = datetime.now(timezone.utc).isoformat()
    fallback_pitcher_cache: dict[tuple[int, int, str], int | None] = {}

    for game in games:
        game_id = game["game_id"]
        game_date = game["game_date"]
        game_season = game.get("season") or game_date.year

        sides = [
            ("H", game["home_id"], game["away_id"], game.get("home_probable_pitcher_id")),
            ("A", game["away_id"], game["home_id"], game.get("away_probable_pitcher_id")),
        ]

        for home_away, team_id, opponent_team_id, probable_pitcher_id in sides:
            team_info = team_map.get(team_id, {})
            opponent_info = team_map.get(opponent_team_id, {})
            # Prefer active hitter roster pool; fallback to historical team player set.
            team_players = sorted(hitter_pool_by_team.get(team_id) or batting_players_by_team.get(team_id, set()))

            for player_id in team_players:
                combined_logs = get_combined_logs(
                    batting_logs_by_player_season,
                    player_id,
                    game_season,
                    game_date,
                )
                if not combined_logs:
                    continue

                season_values_by_year: dict[int, list[float]] = {}
                for season_year in (2024, 2025, game_season):
                    season_values_by_year[season_year] = []

                for market, stat_col in hitter_markets.items():
                    values = [as_float(row.get(stat_col)) for row in combined_logs]
                    values = [v for v in values if v is not None]
                    if not values:
                        continue

                    season_values_by_year[game_season] = [
                        as_float(row.get(stat_col))
                        for row in batting_logs_by_player_season.get(player_id, {}).get(game_season, [])
                        if row["official_date"] < game_date and as_float(row.get(stat_col)) is not None
                    ]
                    season_values_by_year[2024] = [
                        as_float(row.get(stat_col))
                        for row in batting_logs_by_player_season.get(player_id, {}).get(2024, [])
                        if row["official_date"] < game_date and as_float(row.get(stat_col)) is not None
                    ]
                    season_values_by_year[2025] = [
                        as_float(row.get(stat_col))
                        for row in batting_logs_by_player_season.get(player_id, {}).get(2025, [])
                        if row["official_date"] < game_date and as_float(row.get(stat_col)) is not None
                    ]

                    line, line_source = choose_line(
                        player_id=player_id,
                        market=market,
                        game_season=game_season,
                        season_values=season_values_by_year,
                        existing_lines=existing_lines,
                        line_mode=line_mode,
                        round_line_half=round_line_half,
                    )

                    l5_pct, l5_avg, s5 = compute_window(values, line, 5)
                    l10_pct, l10_avg, s10 = compute_window(values, line, 10)
                    l20_pct, l20_avg, s20 = compute_window(values, line, 20)
                    season_pct, season_avg, s_season = compute_season(season_values_by_year.get(game_season, []), line)
                    s24_pct, s24_avg, s24_n = compute_season(season_values_by_year.get(2024, []), line)
                    s25_pct, s25_avg, s25_n = compute_season(season_values_by_year.get(2025, []), line)

                    h2h_values = [
                        as_float(row.get(stat_col))
                        for row in combined_logs
                        if as_int(row.get("opponent_team_id")) == opponent_team_id
                        and as_float(row.get(stat_col)) is not None
                    ]
                    h2h_pct, h2h_avg, h2h_n = compute_season(h2h_values, line)

                    player_info = player_map.get(player_id, {})

                    profiles.append(
                        {
                            "player_id": player_id,
                            "team_id": team_id,
                            "market": market,
                            "line": line,
                            "opponent_team_id": opponent_team_id,
                            "game_id": game_id,
                            "game_date": game_date.isoformat(),
                            "last_5_pct": l5_pct,
                            "last_10_pct": l10_pct,
                            "last_20_pct": l20_pct,
                            "season_pct": season_pct,
                            "season_2024_pct": s24_pct,
                            "season_2025_pct": s25_pct,
                            "h2h_pct": h2h_pct,
                            "hit_streak": compute_hit_streak(values, line),
                            "last_5_avg": l5_avg,
                            "last_10_avg": l10_avg,
                            "last_20_avg": l20_avg,
                            "season_avg": season_avg,
                            "season_2024_avg": s24_avg,
                            "season_2025_avg": s25_avg,
                            "h2h_avg": h2h_avg,
                            "h2h_games": h2h_n,
                            "sample_size_l5": s5,
                            "sample_size_l10": s10,
                            "sample_size_l20": s20,
                            "sample_size_season": s_season,
                            "sample_size_2024": s24_n,
                            "sample_size_2025": s25_n,
                            "rolling_window_mode": "cross_season_regular",
                            "injury_status": player_info.get("status"),
                            "team_name": team_info.get("name"),
                            "team_abbr": team_info.get("abbreviation"),
                            "opponent_team_name": opponent_info.get("name"),
                            "opponent_team_abbr": opponent_info.get("abbreviation"),
                            "position": player_info.get("pos_abbr") or player_info.get("position"),
                            "home_away": home_away,
                            "game_logs": (
                                build_game_logs_payload(combined_logs, stat_col, limit=game_log_limit)
                                if include_game_logs
                                else None
                            ),
                            "player_name": player_info.get("name"),
                            "player_depth_chart_pos": player_info.get("pos_abbr"),
                            "primary_color": team_info.get("primary_color"),
                            "secondary_color": team_info.get("secondary_color"),
                            "accent_color": team_info.get("accent_color"),
                            "home_team_name": game.get("home_name"),
                            "away_team_name": game.get("away_name"),
                            "source_book": line_source,
                            "has_live_odds": False,
                            "updated_at": now_iso,
                        }
                    )

                    if max_profiles > 0 and len(profiles) >= max_profiles:
                        return profiles

            if pitcher_markets:
                selected_pitcher_id = probable_pitcher_id
                if selected_pitcher_id is None:
                    cache_key = (team_id, game_season, game_date.isoformat())
                    if cache_key not in fallback_pitcher_cache:
                        fallback_pitcher_cache[cache_key] = select_fallback_pitcher(
                            team_id=team_id,
                            game_season=game_season,
                            game_date=game_date,
                            pitching_players_by_team=pitching_players_by_team,
                            pitching_logs_by_player_season=pitching_logs_by_player_season,
                        )
                    selected_pitcher_id = fallback_pitcher_cache[cache_key]

                if selected_pitcher_id is None:
                    continue

                pitch_logs = get_combined_logs(
                    pitching_logs_by_player_season,
                    selected_pitcher_id,
                    game_season,
                    game_date,
                )
                if not pitch_logs:
                    continue

                for market, stat_col in pitcher_markets.items():
                        values = [as_float(row.get(stat_col)) for row in pitch_logs]
                        values = [v for v in values if v is not None]
                        if not values:
                            continue

                        season_values_by_year = {
                            game_season: [
                                as_float(row.get(stat_col))
                                for row in pitching_logs_by_player_season.get(selected_pitcher_id, {}).get(
                                    game_season, []
                                )
                                if row["official_date"] < game_date and as_float(row.get(stat_col)) is not None
                            ],
                            2024: [
                                as_float(row.get(stat_col))
                                for row in pitching_logs_by_player_season.get(selected_pitcher_id, {}).get(2024, [])
                                if row["official_date"] < game_date and as_float(row.get(stat_col)) is not None
                            ],
                            2025: [
                                as_float(row.get(stat_col))
                                for row in pitching_logs_by_player_season.get(selected_pitcher_id, {}).get(2025, [])
                                if row["official_date"] < game_date and as_float(row.get(stat_col)) is not None
                            ],
                        }

                        line, line_source = choose_line(
                            player_id=selected_pitcher_id,
                            market=market,
                            game_season=game_season,
                            season_values=season_values_by_year,
                            existing_lines=existing_lines,
                            line_mode=line_mode,
                            round_line_half=round_line_half,
                        )

                        l5_pct, l5_avg, s5 = compute_window(values, line, 5)
                        l10_pct, l10_avg, s10 = compute_window(values, line, 10)
                        l20_pct, l20_avg, s20 = compute_window(values, line, 20)
                        season_pct, season_avg, s_season = compute_season(
                            season_values_by_year.get(game_season, []), line
                        )
                        s24_pct, s24_avg, s24_n = compute_season(season_values_by_year.get(2024, []), line)
                        s25_pct, s25_avg, s25_n = compute_season(season_values_by_year.get(2025, []), line)

                        h2h_values = [
                            as_float(row.get(stat_col))
                            for row in pitch_logs
                            if as_int(row.get("opponent_team_id")) == opponent_team_id
                            and as_float(row.get(stat_col)) is not None
                        ]
                        h2h_pct, h2h_avg, h2h_n = compute_season(h2h_values, line)

                        pitcher_info = player_map.get(selected_pitcher_id, {})

                        profiles.append(
                            {
                                "player_id": selected_pitcher_id,
                                "team_id": team_id,
                                "market": market,
                                "line": line,
                                "opponent_team_id": opponent_team_id,
                                "game_id": game_id,
                                "game_date": game_date.isoformat(),
                                "last_5_pct": l5_pct,
                                "last_10_pct": l10_pct,
                                "last_20_pct": l20_pct,
                                "season_pct": season_pct,
                                "season_2024_pct": s24_pct,
                                "season_2025_pct": s25_pct,
                                "h2h_pct": h2h_pct,
                                "hit_streak": compute_hit_streak(values, line),
                                "last_5_avg": l5_avg,
                                "last_10_avg": l10_avg,
                                "last_20_avg": l20_avg,
                                "season_avg": season_avg,
                                "season_2024_avg": s24_avg,
                                "season_2025_avg": s25_avg,
                                "h2h_avg": h2h_avg,
                                "h2h_games": h2h_n,
                                "sample_size_l5": s5,
                                "sample_size_l10": s10,
                                "sample_size_l20": s20,
                                "sample_size_season": s_season,
                                "sample_size_2024": s24_n,
                                "sample_size_2025": s25_n,
                                "rolling_window_mode": "cross_season_regular",
                                "injury_status": pitcher_info.get("status"),
                                "team_name": team_info.get("name"),
                                "team_abbr": team_info.get("abbreviation"),
                                "opponent_team_name": opponent_info.get("name"),
                                "opponent_team_abbr": opponent_info.get("abbreviation"),
                                "position": pitcher_info.get("pos_abbr") or pitcher_info.get("position"),
                                "home_away": home_away,
                                "game_logs": (
                                    build_game_logs_payload(pitch_logs, stat_col, limit=game_log_limit)
                                    if include_game_logs
                                    else None
                                ),
                                "player_name": pitcher_info.get("name"),
                                "player_depth_chart_pos": pitcher_info.get("pos_abbr"),
                                "primary_color": team_info.get("primary_color"),
                                "secondary_color": team_info.get("secondary_color"),
                                "accent_color": team_info.get("accent_color"),
                                "home_team_name": game.get("home_name"),
                                "away_team_name": game.get("away_name"),
                                "source_book": line_source,
                                "has_live_odds": False,
                                "updated_at": now_iso,
                            }
                        )

                        if max_profiles > 0 and len(profiles) >= max_profiles:
                            return profiles

    return profiles


def dedupe_profiles(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    unique: dict[tuple[int | None, str | None, int | None], dict[str, Any]] = {}
    for row in rows:
        key = (as_int(row.get("player_id")), clean_text(row.get("market")), as_int(row.get("game_id")))
        unique[key] = row
    return list(unique.values())


def split_markets(markets: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    hitter: dict[str, str] = {}
    pitcher: dict[str, str] = {}
    for market in markets:
        if market in HITTER_MARKET_TO_COLUMN:
            hitter[market] = HITTER_MARKET_TO_COLUMN[market]
        elif market in PITCHER_MARKET_TO_COLUMN:
            pitcher[market] = PITCHER_MARKET_TO_COLUMN[market]
        else:
            raise ValueError(f"Unsupported market: {market}")
    return hitter, pitcher


def main() -> None:
    args = parse_args()
    markets = parse_csv(args.markets)
    allowed_game_types = {gt.upper() for gt in parse_csv(args.game_types)}
    hitter_markets, pitcher_markets = split_markets(markets)

    supabase_url, supabase_key = supabase_creds()
    session = build_session()

    print("Loading target games...")
    games = fetch_target_games(session, supabase_url, supabase_key, args, allowed_game_types)
    if args.mode == "daily" and args.next_game_only:
        pre_filter = len(games)
        games = filter_next_game_per_team(games)
        print(f"Filtered to next game per team: {pre_filter} -> {len(games)}")
    print(f"Target games: {len(games)}")
    if not games:
        print("No games found. Exiting.")
        return

    team_ids = sorted({g["home_id"] for g in games} | {g["away_id"] for g in games})
    seasons = sorted({(g.get("season") or g["game_date"].year) for g in games})
    seasons = sorted(set(seasons + [s - 1 for s in seasons if s is not None]))
    max_game_date = max(g["game_date"] for g in games)
    probable_pitcher_ids = sorted(
        {
            pid
            for g in games
            for pid in (g.get("home_probable_pitcher_id"), g.get("away_probable_pitcher_id"))
            if pid is not None
        }
    )

    print("Loading team and player maps...")
    team_map = fetch_team_map(session, supabase_url, supabase_key)
    player_map = fetch_player_map(session, supabase_url, supabase_key)
    print(f"Team map rows: {len(team_map)} | Player map rows: {len(player_map)}")
    hitter_pool_by_team = build_hitter_pool_by_team(player_map)
    print(f"Active hitter pool teams: {len(hitter_pool_by_team)}")

    print("Loading batting logs...")
    batting_rows = fetch_batting_logs(
        session=session,
        supabase_url=supabase_url,
        supabase_key=supabase_key,
        team_ids=team_ids,
        seasons=seasons,
        game_types=sorted(allowed_game_types),
        max_game_date=max_game_date,
    )
    batting_logs_by_player_season, batting_players_by_team = build_logs_indexes(batting_rows)
    print(
        f"Batting logs: {len(batting_rows)} | players indexed: {len(batting_logs_by_player_season)} | "
        f"teams indexed: {len(batting_players_by_team)}"
    )

    print("Loading pitching logs...")
    pitching_rows = fetch_pitching_logs(
        session=session,
        supabase_url=supabase_url,
        supabase_key=supabase_key,
        pitcher_ids=probable_pitcher_ids,
        team_ids=team_ids,
        seasons=seasons,
        game_types=sorted(allowed_game_types),
        max_game_date=max_game_date,
    )
    pitching_logs_by_player_season, pitching_players_by_team = build_logs_indexes(pitching_rows)
    print(
        f"Pitching logs: {len(pitching_rows)} | pitchers indexed: {len(pitching_logs_by_player_season)} | "
        f"teams indexed: {len(pitching_players_by_team)}"
    )

    existing_lines: dict[tuple[int, str], float] = {}
    if args.line_mode in {"last_known", "last_known_or_season_avg"}:
        print("Loading recent known lines from mlb_hit_rate_profiles...")
        existing_lines = fetch_recent_lines_map(session, supabase_url, supabase_key)
        print(f"Recent lines loaded: {len(existing_lines)}")

    include_game_logs = bool(args.include_game_logs)
    print(
        f"Building profile rows in chunks... games_per_upsert={args.games_per_upsert}, "
        f"include_game_logs={include_game_logs}"
    )

    total_built = 0
    total_deduped = 0
    total_upserted = 0
    max_profiles = max(0, args.max_profiles)

    for chunk_idx, game_chunk in enumerate(batched(games, max(1, args.games_per_upsert)), start=1):
        remaining = 0
        if max_profiles > 0:
            remaining = max_profiles - total_built
            if remaining <= 0:
                print("Reached --max-profiles cap, stopping.")
                break

        rows = build_profiles(
            games=game_chunk,
            player_map=player_map,
            team_map=team_map,
            batting_logs_by_player_season=batting_logs_by_player_season,
            hitter_pool_by_team=hitter_pool_by_team,
            batting_players_by_team=batting_players_by_team,
            pitching_logs_by_player_season=pitching_logs_by_player_season,
            pitching_players_by_team=pitching_players_by_team,
            hitter_markets=hitter_markets,
            pitcher_markets=pitcher_markets,
            existing_lines=existing_lines,
            line_mode=args.line_mode,
            round_line_half=args.round_line_half,
            include_game_logs=include_game_logs,
            game_log_limit=max(1, args.game_log_limit),
            max_profiles=remaining if max_profiles > 0 else 0,
        )
        deduped = dedupe_profiles(rows)
        total_built += len(rows)
        total_deduped += len(deduped)

        print(
            f"Chunk {chunk_idx}: games={len(game_chunk)} built={len(rows)} deduped={len(deduped)} "
            f"(totals built={total_built}, deduped={total_deduped})"
        )

        if args.dry_run:
            continue

        if deduped:
            upsert_batches(
                session=session,
                supabase_url=supabase_url,
                supabase_key=supabase_key,
                table_name=HIT_RATE_TABLE,
                rows=deduped,
                on_conflict="player_id,market,game_id",
                batch_size=args.batch_size,
            )
            total_upserted += len(deduped)
            print(f"Chunk {chunk_idx}: upserted={len(deduped)} (total upserted={total_upserted})")

    if args.dry_run:
        print(f"[DRY RUN] Complete. built={total_built}, deduped={total_deduped}")
        return

    print(f"Upsert complete: total_upserted={total_upserted}")


if __name__ == "__main__":
    main()
