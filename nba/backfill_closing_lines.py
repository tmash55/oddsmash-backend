#!/usr/bin/env python3
"""
Backfill closing player prop lines into nba_player_box_scores using OddsBlaze rewind snapshots.

This script:
  1. Iterates over a date range (regular season by default)
  2. Finds the earliest game start per day and requests a single rewind snapshot slightly before tip
  3. Maps OddsBlaze player odds to our nba_player_box_scores rows (via odds_player_id)
  4. Updates the new closing line / price columns for every supported market

Example:
    python nba/backfill_closing_lines.py \\
        --start-date 2025-10-24 \\
        --end-date 2025-10-31 \\
        --sportsbook draftkings \\
        --buffer-minutes 5 \\
        --markets player_points,player_rebounds,player_assists \\
        --dry-run
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv
from loguru import logger
from postgrest.exceptions import APIError
from supabase import Client, create_client

# Load environment (works on local and VPS)
load_dotenv("/opt/oddsmash/.env", override=False)

REWIND_API_URL = os.getenv("ODDSBLAZE_REWIND_URL", "https://rewind.odds.oddsblaze.com/")
ODDSBLAZE_API_KEY = os.getenv("ODDSBLAZE_API_KEY")

REQUEST_TIMEOUT = float(os.getenv("ODDSBLAZE_TIMEOUT", "30"))
DEFAULT_BUFFER_MINUTES = int(os.getenv("CLOSING_LINE_BUFFER_MINUTES", "5"))
EASTERN_TZ = ZoneInfo("America/New_York")
TIMESTAMP_STEP_SECONDS = int(os.getenv("REWIND_TIMESTAMP_STEP_SECONDS", "60"))
TIMESTAMP_STEP_ATTEMPTS = int(os.getenv("REWIND_TIMESTAMP_STEP_ATTEMPTS", "4"))
SNAPSHOT_PROBE_STEP_SECONDS = int(os.getenv("SNAPSHOT_PROBE_STEP_SECONDS", "20"))
SNAPSHOT_PROBE_MAX_MINUTES = int(os.getenv("SNAPSHOT_PROBE_MAX_MINUTES", "120"))

# ---------------------------------------------------------------------------
# Market metadata (internal key -> column names + query slug)
# ---------------------------------------------------------------------------

MARKET_CONFIG: Dict[str, Dict[str, str]] = {
    "player_points": {
        "query": "player-points",
        "line": "closing_ln_player_points",
        "over": "closing_price_over_player_points",
        "under": "closing_price_under_player_points",
    },
    "player_rebounds": {
        "query": "player-rebounds",
        "line": "closing_ln_player_rebounds",
        "over": "closing_price_over_player_rebounds",
        "under": "closing_price_under_player_rebounds",
    },
    "player_assists": {
        "query": "player-assists",
        "line": "closing_ln_player_assists",
        "over": "closing_price_over_player_assists",
        "under": "closing_price_under_player_assists",
    },
    "player_threes_made": {
        "query": "player-threes-made",
        "line": "closing_ln_player_threes_made",
        "over": "closing_price_over_player_threes_made",
        "under": "closing_price_under_player_threes_made",
    },
    "player_blocks": {
        "query": "player-blocks",
        "line": "closing_ln_player_blocks",
        "over": "closing_price_over_player_blocks",
        "under": "closing_price_under_player_blocks",
    },
    "player_steals": {
        "query": "player-steals",
        "line": "closing_ln_player_steals",
        "over": "closing_price_over_player_steals",
        "under": "closing_price_under_player_steals",
    },
    "player_turnovers": {
        "query": "player-turnovers",
        "line": "closing_ln_player_turnovers",
        "over": "closing_price_over_player_turnovers",
        "under": "closing_price_under_player_turnovers",
    },
    "player_points_rebounds_assists": {
        "query": "player-points-rebounds-assists",
        "line": "closing_ln_player_points_rebounds_assists",
        "over": "closing_price_over_player_points_rebounds_assists",
        "under": "closing_price_under_player_points_rebounds_assists",
    },
    "player_points_rebounds": {
        "query": "player-points-rebounds",
        "line": "closing_ln_player_points_rebounds",
        "over": "closing_price_over_player_points_rebounds",
        "under": "closing_price_under_player_points_rebounds",
    },
    "player_points_assists": {
        "query": "player-points-assists",
        "line": "closing_ln_player_points_assists",
        "over": "closing_price_over_player_points_assists",
        "under": "closing_price_under_player_points_assists",
    },
    "player_rebounds_assists": {
        "query": "player-rebounds-assists",
        "line": "closing_ln_player_rebounds_assists",
        "over": "closing_price_over_player_rebounds_assists",
        "under": "closing_price_under_player_rebounds_assists",
    },
    "player_blocks_steals": {
        "query": "player-blocks-steals",
        "line": "closing_ln_player_blocks_steals",
        "over": "closing_price_over_player_blocks_steals",
        "under": "closing_price_under_player_blocks_steals",
    },
}

DEFAULT_MARKETS = list(MARKET_CONFIG.keys())

# Mapping of OddsBlaze market labels -> internal market keys
MARKET_NAME_MAP = {
    # Base stats
    "Player Points": "player_points",
    "player points": "player_points",
    "player-points": "player_points",
    "Player Rebounds": "player_rebounds",
    "player rebounds": "player_rebounds",
    "player-rebounds": "player_rebounds",
    "Player Assists": "player_assists",
    "player assists": "player_assists",
    "player-assists": "player_assists",
    "Player Threes": "player_threes_made",
    "Player Three Pointers": "player_threes_made",
    "Player 3-Point Field Goals": "player_threes_made",
    "Player Threes Made": "player_threes_made",
    "player threes": "player_threes_made",
    "player three pointers": "player_threes_made",
    "player threes made": "player_threes_made",
    "player-threes-made": "player_threes_made",
    "Player Blocks": "player_blocks",
    "player blocks": "player_blocks",
    "player-blocks": "player_blocks",
    "Player Steals": "player_steals",
    "player steals": "player_steals",
    "player-steals": "player_steals",
    "Player Turnovers": "player_turnovers",
    "player turnovers": "player_turnovers",
    "player-turnovers": "player_turnovers",
    # Combos
    "Player Points + Rebounds + Assists": "player_points_rebounds_assists",
    "player points + rebounds + assists": "player_points_rebounds_assists",
    "player-points-rebounds-assists": "player_points_rebounds_assists",
    "Player Points + Rebounds": "player_points_rebounds",
    "player points + rebounds": "player_points_rebounds",
    "player-points-rebounds": "player_points_rebounds",
    "Player Points + Assists": "player_points_assists",
    "player points + assists": "player_points_assists",
    "player-points-assists": "player_points_assists",
    "Player Rebounds + Assists": "player_rebounds_assists",
    "player rebounds + assists": "player_rebounds_assists",
    "player-rebounds-assists": "player_rebounds_assists",
    "Player Blocks + Steals": "player_blocks_steals",
    "player blocks + steals": "player_blocks_steals",
    "player-blocks-steals": "player_blocks_steals",
}


def normalize_market_name(market_name: Optional[str]) -> Optional[str]:
    """Map OddsBlaze market label to our internal key."""
    if not market_name:
        return None

    direct = MARKET_NAME_MAP.get(market_name)
    if direct:
        return direct

    lower = market_name.lower()
    direct_lower = MARKET_NAME_MAP.get(lower)
    if direct_lower:
        return direct_lower

    slug = re.sub(r"[^a-z0-9]+", "_", lower.replace("+", " and ")).strip("_")
    return MARKET_NAME_MAP.get(slug)


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Backfill closing player prop lines using OddsBlaze rewind snapshots."
    )
    parser.add_argument("--start-date", required=True, help="YYYY-MM-DD start date (UTC).")
    parser.add_argument("--end-date", help="YYYY-MM-DD end date (defaults to start date).")
    parser.add_argument("--sportsbook", default="draftkings", help="Sportsbook ID (e.g., draftkings).")
    parser.add_argument("--league", default="nba", help="League ID (default: nba).")
    parser.add_argument(
        "--markets",
        help="Comma-separated list of internal markets (e.g., player_points,player_assists). Defaults to all supported markets.",
    )
    parser.add_argument(
        "--buffer-minutes",
        type=int,
        default=DEFAULT_BUFFER_MINUTES,
        help="Minutes before earliest tip to request snapshot (default: 5).",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=0.5,
        help="Seconds to sleep between dates (prevents hammering the API).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Log updates without writing to Supabase.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        help="Log level (DEBUG, INFO, WARNING, ERROR).",
    )
    return parser.parse_args()


def daterange(start_date: date, end_date: date) -> Iterable[date]:
    cur = start_date
    while cur <= end_date:
        yield cur
        cur += timedelta(days=1)


def parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def parse_iso_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        if value.endswith("Z"):
            value = value.replace("Z", "+00:00")
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def isoformat_utc(dt: datetime) -> str:
    """Ensure millisecond precision with Z suffix."""
    dt_utc = dt.astimezone(timezone.utc)
    return dt_utc.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_line_value(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_price(value: Any) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip()
    if not text:
        return None
    if text.lower() == "even":
        return 100
    try:
        return int(float(text))
    except ValueError:
        return None


def to_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, int):
        return value
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Supabase helpers
# ---------------------------------------------------------------------------

def get_supabase_client() -> Client:
    url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
    key = (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        or os.getenv("SUPABASE_KEY")
        or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
    )
    if not url or not key:
        raise RuntimeError("Supabase credentials missing (check /opt/oddsmash/.env).")
    return create_client(url, key)


def load_player_and_team_maps(client: Client) -> Tuple[Dict[str, int], Dict[str, int], Dict[str, int]]:
    """Return (odds_player_id -> nba_player_id, odds_team_id -> team_id, team_abbr -> team_id)."""
    logger.info("Loading nba_players_hr for odds mapping...")
    resp = (
        client.table("nba_players_hr")
        .select("nba_player_id, odds_player_id, team_id, odds_team_id, odds_team_abbr")
        .limit(10000)
        .execute()
    )

    players = resp.data or []
    player_lookup: Dict[str, int] = {}
    team_lookup: Dict[str, int] = {}
    abbr_lookup: Dict[str, int] = {}

    for row in players:
        nba_player_id = to_int(row.get("nba_player_id"))
        if not nba_player_id:
            continue
        odds_player_id = row.get("odds_player_id")
        if odds_player_id:
            player_lookup[odds_player_id] = nba_player_id
        odds_team_id = row.get("odds_team_id")
        team_id = to_int(row.get("team_id"))
        if odds_team_id and team_id and odds_team_id not in team_lookup:
            team_lookup[odds_team_id] = team_id
        odds_abbr = (row.get("odds_team_abbr") or "").upper()
        if odds_abbr and team_id and odds_abbr not in abbr_lookup:
            abbr_lookup[odds_abbr] = team_id

    logger.info(f"Loaded {len(player_lookup)} odds_player_id mappings.")

    # Enrich abbreviation lookup with official team table (if available)
    try:
        team_resp = client.table("nba_teams").select("team_id, abbreviation").limit(100).execute()
        for team in team_resp.data or []:
            team_id = to_int(team.get("team_id"))
            abbr = (team.get("abbreviation") or "").upper()
            if team_id and abbr and abbr not in abbr_lookup:
                abbr_lookup[abbr] = team_id
    except APIError:
        logger.warning("nba_teams table not accessible; relying only on player-derived abbreviations.")

    return player_lookup, team_lookup, abbr_lookup


def fetch_games_for_date(client: Client, target_date: date) -> List[Dict[str, Any]]:
    date_str = target_date.strftime("%Y-%m-%d")
    resp = (
        client.table("nba_games_hr")
        .select("game_id, game_date, day, home_team_id, away_team_id")
        .eq("game_date", date_str)
        .execute()
    )
    return resp.data or []


def determine_snapshot_timestamp(
    target_date: date,
    games: List[Dict[str, Any]],
    buffer_minutes: int,
) -> datetime:
    """
    Use a fixed "closing" snapshot time per day:
      - Weekdays (Mon-Fri): 5:00 PM Eastern
      - Weekends (Sat-Sun): 12:00 PM Eastern
    Then subtract buffer_minutes (default 5) and convert to UTC.
    """
    day_label = None
    for game in games:
        raw_day = (game.get("day") or "").strip()
        if raw_day:
            day_label = raw_day[:3].lower()
            break

    if day_label:
        is_weekend = day_label in {"sat", "sun"}
    else:
        is_weekend = target_date.weekday() >= 5  # 5=Saturday,6=Sunday

    base_hour = 12 if is_weekend else 17
    local_dt = datetime(
        year=target_date.year,
        month=target_date.month,
        day=target_date.day,
        hour=base_hour,
        minute=0,
        tzinfo=EASTERN_TZ,
    )
    snapshot_local = local_dt - timedelta(minutes=buffer_minutes)
    return snapshot_local.astimezone(timezone.utc)


def build_rewind_url(
    timestamp: datetime,
    sportsbook: str,
    league: str,
    market: Optional[str] = None,
    market_contains: Optional[str] = None,
) -> str:
    base = (
        f"{REWIND_API_URL}?key={ODDSBLAZE_API_KEY}"
        f"&sportsbook={sportsbook}"
        f"&league={league}"
        f"&timestamp={isoformat_utc(timestamp)}"
        "&main=true&live=false"
    )
    if market:
        base += f"&market={market}"
    if market_contains:
        base += f"&market_contains={market_contains}"
    return base


def request_rewind(url: str) -> Dict[str, Any]:
    response = requests.get(url, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    return response.json()


def probe_for_snapshot(
    timestamp: datetime,
    sportsbook: str,
    league: str,
) -> Dict[str, Any]:
    """Search around timestamp (± up to SNAPSHOT_PROBE_MAX_MINUTES) for an available snapshot."""
    max_steps = int((SNAPSHOT_PROBE_MAX_MINUTES * 60) / SNAPSHOT_PROBE_STEP_SECONDS)
    offsets = [0]
    for step in range(1, max_steps + 1):
        delta = step * SNAPSHOT_PROBE_STEP_SECONDS
        offsets.extend([delta, -delta])

    for delta_seconds in offsets:
        probe_ts = timestamp + timedelta(seconds=delta_seconds)
        url = build_rewind_url(
            probe_ts,
            sportsbook,
            league,
            market_contains="Player",
        )
        try:
            logger.debug(f"Probe rewind URL: {url}")
            return request_rewind(url)
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response else None
            if status == 404:
                continue
            raise

    raise RuntimeError(
        f"Unable to find a valid snapshot within ±{SNAPSHOT_PROBE_MAX_MINUTES} minutes of {timestamp}."
    )


def fetch_rewind_snapshot(
    timestamp: datetime,
    sportsbook: str,
    league: str,
    market_slugs: List[str],
) -> Dict[str, Any]:
    market_param = ",".join(market_slugs) if market_slugs else None
    url = build_rewind_url(timestamp, sportsbook, league, market=market_param)

    try:
        logger.debug(f"Rewind request URL: {url}")
        return request_rewind(url)
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response else None
        if status != 404:
            raise
        logger.warning(
            "Snapshot not found exactly at %s. Probing for nearest snapshot...",
            isoformat_utc(timestamp),
        )

    probe_response = probe_for_snapshot(timestamp, sportsbook, league)
    snapshot_ts = parse_iso_datetime(probe_response.get("updated"))

    if not market_param or not snapshot_ts:
        return probe_response

    final_url = build_rewind_url(snapshot_ts, sportsbook, league, market=market_param)
    try:
        logger.debug(f"Rewind request URL (after probe): {final_url}")
        return request_rewind(final_url)
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response else None
        logger.warning(
            "Failed to fetch filtered markets at snapshot %s (status=%s). "
            "Using probe response instead.",
            snapshot_ts,
            status,
        )
        return probe_response


# ---------------------------------------------------------------------------
# Odds parsing & DB updates
# ---------------------------------------------------------------------------

def resolve_team_id(
    team_obj: Dict[str, Any],
    odds_team_lookup: Dict[str, int],
    abbr_lookup: Dict[str, int],
) -> Optional[int]:
    if not team_obj:
        return None
    team_id = odds_team_lookup.get(team_obj.get("id"))
    if team_id:
        return team_id
    abbr = (team_obj.get("abbreviation") or "").upper()
    if abbr and abbr in abbr_lookup:
        return abbr_lookup[abbr]
    return None


def build_event_payloads(
    events: List[Dict[str, Any]],
    selected_markets: set[str],
    odds_player_lookup: Dict[str, int],
) -> List[Dict[str, Any]]:
    processed: List[Dict[str, Any]] = []
    for event in events:
        odds_items = event.get("odds") or []
        players: Dict[int, Dict[str, Dict[str, Optional[float]]]] = defaultdict(dict)

        for odds_item in odds_items:
            if odds_item.get("main") is False:
                continue
            market_code = normalize_market_name(odds_item.get("market"))
            if not market_code or market_code not in selected_markets:
                continue

            player_obj = odds_item.get("player") or {}
            odds_player_id = player_obj.get("id")
            nba_player_id = odds_player_lookup.get(odds_player_id)
            if not nba_player_id:
                continue

            selection = odds_item.get("selection") or {}
            side = (selection.get("side") or "").lower()
            if side not in {"over", "under"}:
                continue

            price = parse_price(odds_item.get("price"))
            line_value = parse_line_value(selection.get("line"))

            market_entry = players[nba_player_id].setdefault(
                market_code,
                {"line": None, "over_price": None, "under_price": None},
            )
            if market_entry["line"] is None and line_value is not None:
                market_entry["line"] = round(line_value, 2)
            if side == "over":
                market_entry["over_price"] = price
            else:
                market_entry["under_price"] = price

        if players:
            processed.append(
                {
                    "event_id": event.get("id"),
                    "date": event.get("date"),
                    "home_team": (event.get("teams") or {}).get("home") or {},
                    "away_team": (event.get("teams") or {}).get("away") or {},
                    "players": players,
                }
            )

    return processed


def build_game_lookup(games: List[Dict[str, Any]]) -> Dict[Tuple[int, int], Dict[str, Any]]:
    lookup: Dict[Tuple[int, int], Dict[str, Any]] = {}
    for game in games:
        home_id = to_int(game.get("home_team_id"))
        away_id = to_int(game.get("away_team_id"))
        if home_id and away_id:
            lookup[(home_id, away_id)] = game
    return lookup


def apply_updates_for_event(
    client: Client,
    game: Dict[str, Any],
    players: Dict[int, Dict[str, Dict[str, Optional[float]]]],
    dry_run: bool,
) -> Tuple[int, int]:
    game_id = game.get("game_id")
    total_rows = 0
    total_markets = 0

    for nba_player_id, market_payloads in players.items():
        update_data: Dict[str, Any] = {}

        for market_key, values in market_payloads.items():
            config = MARKET_CONFIG.get(market_key)
            if not config:
                continue
            line_value = values.get("line")
            if line_value is None:
                continue
            update_data[config["line"]] = line_value
            if values.get("over_price") is not None:
                update_data[config["over"]] = values["over_price"]
            if values.get("under_price") is not None:
                update_data[config["under"]] = values["under_price"]
            total_markets += 1

        if not update_data:
            continue

        total_rows += 1
        if dry_run:
            logger.info(
                f"[DRY RUN] Would update game {game_id}, player {nba_player_id} with {len(update_data)} fields."
            )
            continue

        try:
            (
                client.table("nba_player_box_scores")
                .update(update_data)
                .eq("game_id", game_id)
                .eq("player_id", nba_player_id)
                .execute()
            )
        except APIError as exc:
            logger.error(
                f"Failed to update game_id={game_id}, player_id={nba_player_id}: {exc}"
            )

    return total_rows, total_markets


def process_single_date(
    client: Client,
    current_date: date,
    sportsbook: str,
    league: str,
    market_slugs: List[str],
    selected_markets: set[str],
    odds_player_lookup: Dict[str, int],
    odds_team_lookup: Dict[str, int],
    team_abbr_lookup: Dict[str, int],
    buffer_minutes: int,
    dry_run: bool,
) -> None:
    games = fetch_games_for_date(client, current_date)
    if not games:
        logger.info(f"No games found for {current_date}; skipping.")
        return

    snapshot_time = determine_snapshot_timestamp(current_date, games, buffer_minutes)
    logger.info(
        f"{current_date}: {len(games)} games, requesting snapshot at {isoformat_utc(snapshot_time)}"
    )

    try:
        snapshot = fetch_rewind_snapshot(snapshot_time, sportsbook, league, market_slugs)
    except requests.RequestException as exc:
        logger.error(f"Rewind API request failed for {current_date}: {exc}")
        return

    events = snapshot.get("events") or []
    if not events:
        logger.warning(f"No events returned for {current_date} (timestamp {snapshot_time}).")
        return

    event_payloads = build_event_payloads(events, selected_markets, odds_player_lookup)
    if not event_payloads:
        logger.warning(f"No player markets matched for {current_date}.")
        return

    games_lookup = build_game_lookup(games)

    matched_events = 0
    rows_updated = 0
    markets_written = 0

    for payload in event_payloads:
        home_team_id = resolve_team_id(payload["home_team"], odds_team_lookup, team_abbr_lookup)
        away_team_id = resolve_team_id(payload["away_team"], odds_team_lookup, team_abbr_lookup)
        if not home_team_id or not away_team_id:
            logger.warning(
                f"Skipping event {payload.get('event_id')} (missing team mapping: home={home_team_id}, away={away_team_id})"
            )
            continue

        game = games_lookup.get((home_team_id, away_team_id))
        if not game:
            logger.warning(
                f"No nba_games_hr match for event {payload.get('event_id')} ({home_team_id} vs {away_team_id})."
            )
            continue

        matched_events += 1
        updated_rows, updated_markets = apply_updates_for_event(
            client, game, payload["players"], dry_run
        )
        rows_updated += updated_rows
        markets_written += updated_markets

    logger.info(
        f"{current_date}: matched {matched_events}/{len(event_payloads)} events. "
        f"Updated {rows_updated} player rows ({markets_written} market fields)."
    )


def main() -> None:
    args = parse_args()
    logger.remove()
    logger.add(sys.stderr, level=args.log_level.upper())

    if not ODDSBLAZE_API_KEY:
        raise RuntimeError("ODDSBLAZE_API_KEY not set. Add it to /opt/oddsmash/.env")

    start_date = parse_date(args.start_date)
    end_date = parse_date(args.end_date) if args.end_date else start_date
    if end_date < start_date:
        raise ValueError("end-date must be >= start-date")

    if args.markets:
        requested = [m.strip() for m in args.markets.split(",") if m.strip()]
    else:
        requested = DEFAULT_MARKETS

    invalid = [m for m in requested if m not in MARKET_CONFIG]
    if invalid:
        raise ValueError(f"Unsupported markets requested: {invalid}")

    selected_markets = set(requested)
    market_slugs = [MARKET_CONFIG[m]["query"] for m in requested]

    client = get_supabase_client()
    odds_player_lookup, odds_team_lookup, team_abbr_lookup = load_player_and_team_maps(client)

    logger.info(
        f"Backfilling closing lines from {start_date} to {end_date} "
        f"for markets {requested} (sportsbook={args.sportsbook})."
    )

    for current_date in daterange(start_date, end_date):
        process_single_date(
            client=client,
            current_date=current_date,
            sportsbook=args.sportsbook,
            league=args.league,
            market_slugs=market_slugs,
            selected_markets=selected_markets,
            odds_player_lookup=odds_player_lookup,
            odds_team_lookup=odds_team_lookup,
            team_abbr_lookup=team_abbr_lookup,
            buffer_minutes=args.buffer_minutes,
            dry_run=args.dry_run,
        )
        if args.sleep > 0:
            time.sleep(args.sleep)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.warning("Interrupted by user.")

