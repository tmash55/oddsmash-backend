#!/usr/bin/env python3
"""Backfill and daily ingest script for MLB games (canonical: public.mlb_games)."""

from __future__ import annotations

import argparse
import os
from collections.abc import Iterable
from datetime import date, datetime, timedelta, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

SCHEDULE_URL = "https://statsapi.mlb.com/api/v1/schedule"
DEFAULT_HYDRATE = "probablePitcher,decisions,venue"


def as_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def as_bool(value: Any) -> bool | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        upper = value.upper()
        if upper in {"Y", "YES", "TRUE", "T"}:
            return True
        if upper in {"N", "NO", "FALSE", "F"}:
            return False
    return bool(value)


def as_date(value: Any) -> str | None:
    if not value:
        return None
    text = str(value)
    if "T" in text:
        return text.split("T", 1)[0]
    return text


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ingest MLB games into Supabase.")
    parser.add_argument("--mode", choices=["backfill", "daily"], default="backfill")
    parser.add_argument("--start-season", type=int, default=2023)
    parser.add_argument("--end-season", type=int, default=date.today().year)
    parser.add_argument("--date", default="", help="Target date for daily mode (YYYY-MM-DD)")
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=2,
        help="Daily mode: days to look back from --date (default 2)",
    )
    parser.add_argument(
        "--lookahead-days",
        type=int,
        default=7,
        help="Daily mode: days to look ahead from --date (default 7)",
    )
    parser.add_argument("--sport-id", type=int, default=1)
    parser.add_argument("--hydrate", default=DEFAULT_HYDRATE)
    parser.add_argument(
        "--game-types",
        default="R",
        help="Comma-separated game types to ingest (default: R). Example: R,F,D,L,W",
    )
    parser.add_argument("--batch-size", type=int, default=250)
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
        raise RuntimeError(
            "Missing Supabase credentials. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY."
        )
    return url.rstrip("/"), key


def build_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=5,
        backoff_factor=0.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def month_windows(start_day: date, end_day: date) -> Iterable[tuple[date, date]]:
    cursor = date(start_day.year, start_day.month, 1)
    while cursor <= end_day:
        if cursor.month == 12:
            next_month = date(cursor.year + 1, 1, 1)
        else:
            next_month = date(cursor.year, cursor.month + 1, 1)
        window_start = max(start_day, cursor)
        window_end = min(end_day, next_month - timedelta(days=1))
        if window_start <= window_end:
            yield window_start, window_end
        cursor = next_month


def fetch_games_window(
    session: requests.Session,
    sport_id: int,
    hydrate: str,
    start_day: date,
    end_day: date,
    allowed_game_types: set[str],
) -> list[dict[str, Any]]:
    params = {
        "sportId": sport_id,
        "startDate": start_day.isoformat(),
        "endDate": end_day.isoformat(),
        "hydrate": hydrate,
    }
    response = session.get(SCHEDULE_URL, params=params, timeout=120)
    response.raise_for_status()
    payload = response.json()

    games: list[dict[str, Any]] = []
    for date_obj in payload.get("dates", []):
        schedule_date = date_obj.get("date")
        for game in date_obj.get("games", []):
            game_type = (game.get("gameType") or "").upper()
            if allowed_game_types and game_type not in allowed_game_types:
                continue
            row = flatten_game(game, schedule_date)
            if row.get("game_id") is not None:
                games.append(row)
    return games


def flatten_game(game: dict[str, Any], schedule_date: str | None) -> dict[str, Any]:
    status = game.get("status") or {}
    teams = game.get("teams") or {}
    home = teams.get("home") or {}
    away = teams.get("away") or {}
    home_team = home.get("team") or {}
    away_team = away.get("team") or {}
    home_probable = home.get("probablePitcher") or {}
    away_probable = away.get("probablePitcher") or {}
    decisions = game.get("decisions") or {}
    winner = decisions.get("winner") or {}
    loser = decisions.get("loser") or {}
    save = decisions.get("save") or {}
    venue = game.get("venue") or {}

    home_is_winner = as_bool(home.get("isWinner"))
    away_is_winner = as_bool(away.get("isWinner"))

    return {
        "game_id": as_int(game.get("gamePk")),
        "game_guid": game.get("gameGuid"),
        "source_link": game.get("link"),
        "game_type": game.get("gameType"),
        "season": as_int(game.get("season")),
        "game_date": as_date(game.get("officialDate") or schedule_date),
        "official_date": as_date(game.get("officialDate")),
        "schedule_date": as_date(schedule_date),
        "game_datetime": game.get("gameDate"),
        "status": status.get("detailedState") or status.get("abstractGameState"),
        "status_abstract_game_state": status.get("abstractGameState"),
        "status_coded_game_state": status.get("codedGameState"),
        "status_detailed_state": status.get("detailedState"),
        "status_code": status.get("statusCode"),
        "status_start_time_tbd": as_bool(status.get("startTimeTBD")),
        "status_reason": status.get("reason"),
        "home_id": as_int(home_team.get("id")),
        "away_id": as_int(away_team.get("id")),
        "home_name": home_team.get("name"),
        "away_name": away_team.get("name"),
        "home_score": as_int(home.get("score")),
        "away_score": as_int(away.get("score")),
        "home_is_winner": home_is_winner,
        "away_is_winner": away_is_winner,
        "home_probable_pitcher_id": as_int(home_probable.get("id")),
        "away_probable_pitcher_id": as_int(away_probable.get("id")),
        "home_probable_pitcher": home_probable.get("fullName"),
        "away_probable_pitcher": away_probable.get("fullName"),
        "home_probable_pitcher_link": home_probable.get("link"),
        "away_probable_pitcher_link": away_probable.get("link"),
        "home_pitcher_note": home_probable.get("note"),
        "away_pitcher_note": away_probable.get("note"),
        "home_split_squad": as_bool(home.get("splitSquad")),
        "away_split_squad": as_bool(away.get("splitSquad")),
        "home_series_number": as_int(home.get("seriesNumber")),
        "away_series_number": as_int(away.get("seriesNumber")),
        "winning_team": (home_team.get("name") if home_is_winner else away_team.get("name") if away_is_winner else None),
        "losing_team": (away_team.get("name") if home_is_winner else home_team.get("name") if away_is_winner else None),
        "winning_pitcher_id": as_int(winner.get("id")),
        "losing_pitcher_id": as_int(loser.get("id")),
        "save_pitcher_id": as_int(save.get("id")),
        "winning_pitcher": winner.get("fullName"),
        "losing_pitcher": loser.get("fullName"),
        "save_pitcher": save.get("fullName"),
        "series_status": game.get("seriesDescription"),
        "series_description": game.get("seriesDescription"),
        "games_in_series": as_int(game.get("gamesInSeries")),
        "series_game_number": as_int(game.get("seriesGameNumber")),
        "doubleheader": game.get("doubleHeader"),
        "game_num": as_int(game.get("gameNumber")),
        "is_tie": as_bool(game.get("isTie")),
        "public_facing": as_bool(game.get("publicFacing")),
        "gameday_type": game.get("gamedayType"),
        "tiebreaker": game.get("tiebreaker"),
        "calendar_event_id": game.get("calendarEventID"),
        "season_display": game.get("seasonDisplay"),
        "day_night": game.get("dayNight"),
        "description": game.get("description"),
        "scheduled_innings": as_int(game.get("scheduledInnings")),
        "reverse_home_away_status": as_bool(game.get("reverseHomeAwayStatus")),
        "inning_break_length": as_int(game.get("inningBreakLength")),
        "record_source": game.get("recordSource"),
        "if_necessary": game.get("ifNecessary"),
        "if_necessary_description": game.get("ifNecessaryDescription"),
        "venue_id": as_int(venue.get("id")),
        "venue_name": venue.get("name"),
        "venue_link": venue.get("link"),
        "venue_active": as_bool(venue.get("active")),
        "venue_season": as_int(venue.get("season")),
        "reschedule_date": game.get("rescheduleDate"),
        "reschedule_game_date": as_date(game.get("rescheduleGameDate")),
        "rescheduled_from": game.get("rescheduledFrom"),
        "rescheduled_from_date": as_date(game.get("rescheduledFromDate")),
        "resume_date": game.get("resumeDate"),
        "resume_game_date": as_date(game.get("resumeGameDate")),
        "resumed_from": game.get("resumedFrom"),
        "resumed_from_date": as_date(game.get("resumedFromDate")),
    }


def upsert_batches(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    rows: list[dict[str, Any]],
    batch_size: int,
) -> None:
    endpoint = f"{supabase_url}/rest/v1/mlb_games"
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    params = {"on_conflict": "game_id"}

    total_batches = (len(rows) + batch_size - 1) // batch_size
    for idx in range(0, len(rows), batch_size):
        batch = rows[idx : idx + batch_size]
        response = session.post(endpoint, params=params, headers=headers, json=batch, timeout=120)
        if response.status_code >= 300:
            raise RuntimeError(f"Upsert failed ({response.status_code}): {response.text[:800]}")
        print(
            f"Upserted batch {idx // batch_size + 1}/{total_batches} "
            f"({len(batch)} rows)"
        )


def build_backfill_rows(
    session: requests.Session,
    start_season: int,
    end_season: int,
    sport_id: int,
    hydrate: str,
    allowed_game_types: set[str],
) -> list[dict[str, Any]]:
    if start_season > end_season:
        raise ValueError("--start-season cannot be greater than --end-season")

    rows_by_game: dict[int, dict[str, Any]] = {}

    for season in range(start_season, end_season + 1):
        season_start = date(season, 3, 1)
        season_end = date(season, 11, 30)
        print(f"Fetching season {season}: {season_start} -> {season_end}")
        for window_start, window_end in month_windows(season_start, season_end):
            rows = fetch_games_window(
                session=session,
                sport_id=sport_id,
                hydrate=hydrate,
                start_day=window_start,
                end_day=window_end,
                allowed_game_types=allowed_game_types,
            )
            for row in rows:
                game_id = row.get("game_id")
                if game_id is not None:
                    rows_by_game[game_id] = row
            print(
                f"  Window {window_start} -> {window_end}: "
                f"fetched={len(rows)} unique_so_far={len(rows_by_game)}"
            )

    return list(rows_by_game.values())


def build_daily_rows(
    session: requests.Session,
    base_day: date,
    lookback_days: int,
    lookahead_days: int,
    sport_id: int,
    hydrate: str,
    allowed_game_types: set[str],
) -> list[dict[str, Any]]:
    start_day = base_day - timedelta(days=max(0, lookback_days))
    end_day = base_day + timedelta(days=max(0, lookahead_days))
    rows = fetch_games_window(
        session=session,
        sport_id=sport_id,
        hydrate=hydrate,
        start_day=start_day,
        end_day=end_day,
        allowed_game_types=allowed_game_types,
    )
    rows_by_game = {row["game_id"]: row for row in rows if row.get("game_id") is not None}
    print(
        f"Daily window {start_day} -> {end_day}: "
        f"fetched={len(rows)} unique={len(rows_by_game)}"
    )
    return list(rows_by_game.values())


def main() -> None:
    args = parse_args()
    session = build_session()
    allowed_game_types = {
        token.strip().upper()
        for token in args.game_types.split(",")
        if token.strip()
    }
    if not allowed_game_types:
        raise ValueError("--game-types must include at least one game type")

    if args.mode == "daily":
        if args.date:
            base_day = datetime.strptime(args.date, "%Y-%m-%d").date()
        else:
            base_day = date.today() - timedelta(days=1)
        rows = build_daily_rows(
            session=session,
            base_day=base_day,
            lookback_days=args.lookback_days,
            lookahead_days=args.lookahead_days,
            sport_id=args.sport_id,
            hydrate=args.hydrate,
            allowed_game_types=allowed_game_types,
        )
    else:
        rows = build_backfill_rows(
            session=session,
            start_season=args.start_season,
            end_season=args.end_season,
            sport_id=args.sport_id,
            hydrate=args.hydrate,
            allowed_game_types=allowed_game_types,
        )

    now_utc = datetime.now(timezone.utc).isoformat()
    for row in rows:
        row["updated_at"] = now_utc

    print(f"Prepared rows for upsert: {len(rows)}")
    if args.dry_run:
        print("Dry run complete. No database writes performed.")
        return

    supabase_url, supabase_key = supabase_creds()
    upsert_batches(
        session=session,
        supabase_url=supabase_url,
        supabase_key=supabase_key,
        rows=rows,
        batch_size=max(1, args.batch_size),
    )
    print("MLB games ingest completed successfully.")


if __name__ == "__main__":
    main()
