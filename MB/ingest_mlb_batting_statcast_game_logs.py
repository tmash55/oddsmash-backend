#!/usr/bin/env python3
"""Ingest per-game batter Statcast-style metrics from MLB feed/live."""

from __future__ import annotations

import argparse
import os
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

SCHEDULE_URL = "https://statsapi.mlb.com/api/v1/schedule"
FEED_URL = "https://statsapi.mlb.com/api/v1.1/game/{game_id}/feed/live"
TARGET_TABLE = "mlb_batting_game_logs_statcast"

MLB_GAME_TYPES_DEFAULT = "R,F,D,L,W"


@dataclass
class BatterGameAgg:
    game_id: int
    official_date: str
    season_year: int
    game_type: str
    player_id: int
    team_id: int
    opponent_team_id: int
    is_home: bool
    plate_appearances: int = 0
    batted_ball_events: int = 0
    tracked_batted_ball_events: int = 0
    barrels: int = 0
    hard_hit_bbe: int = 0
    sweet_spot_bbe: int = 0
    ev_sum: float = 0.0
    ev_count: int = 0
    max_ev: float | None = None
    la_sum: float = 0.0
    la_count: int = 0
    dist_sum: float = 0.0
    dist_count: int = 0
    source_payload: list[dict[str, Any]] = field(default_factory=list)

    def add_plate_appearance(self) -> None:
        self.plate_appearances += 1

    def add_batted_ball(
        self,
        launch_speed: float | None,
        launch_angle: float | None,
        total_distance: float | None,
        trajectory: str | None,
        hardness: str | None,
    ) -> None:
        self.batted_ball_events += 1
        if launch_speed is not None:
            self.tracked_batted_ball_events += 1
            self.ev_sum += launch_speed
            self.ev_count += 1
            if self.max_ev is None or launch_speed > self.max_ev:
                self.max_ev = launch_speed
            if launch_speed >= 95.0:
                self.hard_hit_bbe += 1
            if launch_angle is not None and is_barrel(launch_speed, launch_angle):
                self.barrels += 1
        if launch_angle is not None:
            self.la_sum += launch_angle
            self.la_count += 1
            if 8.0 <= launch_angle <= 32.0:
                self.sweet_spot_bbe += 1
        if total_distance is not None:
            self.dist_sum += total_distance
            self.dist_count += 1

        if len(self.source_payload) < 50:
            self.source_payload.append(
                {
                    "launchSpeed": launch_speed,
                    "launchAngle": launch_angle,
                    "totalDistance": total_distance,
                    "trajectory": trajectory,
                    "hardness": hardness,
                }
            )

    def as_row(self) -> dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        tracked = self.tracked_batted_ball_events
        la_denom = self.la_count if self.la_count > 0 else tracked

        return {
            "game_id": self.game_id,
            "player_id": self.player_id,
            "team_id": self.team_id,
            "opponent_team_id": self.opponent_team_id,
            "season_year": self.season_year,
            "game_type": self.game_type,
            "official_date": self.official_date,
            "is_home": self.is_home,
            "plate_appearances": self.plate_appearances,
            "batted_ball_events": self.batted_ball_events,
            "tracked_batted_ball_events": tracked,
            "barrels": self.barrels,
            "hard_hit_bbe": self.hard_hit_bbe,
            "sweet_spot_bbe": self.sweet_spot_bbe,
            "avg_exit_velocity": (self.ev_sum / self.ev_count) if self.ev_count > 0 else None,
            "max_exit_velocity": self.max_ev,
            "avg_launch_angle": (self.la_sum / self.la_count) if self.la_count > 0 else None,
            "avg_hit_distance": (self.dist_sum / self.dist_count) if self.dist_count > 0 else None,
            "barrel_percent": (self.barrels / tracked * 100.0) if tracked > 0 else None,
            "hard_hit_percent": (self.hard_hit_bbe / tracked * 100.0) if tracked > 0 else None,
            "sweet_spot_percent": (self.sweet_spot_bbe / la_denom * 100.0) if la_denom > 0 else None,
            "source": "mlb_feed_live",
            "source_payload": self.source_payload,
            "updated_at": now_iso,
        }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ingest MLB batter Statcast metrics from feed/live.")
    parser.add_argument("--mode", choices=["backfill", "daily"], default="daily")
    parser.add_argument("--start-season", type=int, default=2023)
    parser.add_argument("--end-season", type=int, default=date.today().year)
    parser.add_argument("--date", default="", help="Daily mode reference date YYYY-MM-DD (default=today UTC).")
    parser.add_argument("--lookback-days", type=int, default=1)
    parser.add_argument("--lookahead-days", type=int, default=0)
    parser.add_argument("--game-types", default=MLB_GAME_TYPES_DEFAULT)
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--progress-every", type=int, default=50)
    parser.add_argument("--max-games", type=int, default=0)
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
        backoff_factor=0.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def as_int(value: Any) -> int | None:
    try:
        if value is None or value == "":
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def as_float(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_game_types(raw: str) -> set[str]:
    return {item.strip().upper() for item in raw.split(",") if item.strip()}


def month_windows(start_day: date, end_day: date) -> Iterable[tuple[date, date]]:
    cursor = date(start_day.year, start_day.month, 1)
    while cursor <= end_day:
        next_month = date(cursor.year + 1, 1, 1) if cursor.month == 12 else date(cursor.year, cursor.month + 1, 1)
        yield max(start_day, cursor), min(end_day, next_month - timedelta(days=1))
        cursor = next_month


def fetch_game_ids_window(
    session: requests.Session,
    start_day: date,
    end_day: date,
    allowed_game_types: set[str],
) -> list[int]:
    response = session.get(
        SCHEDULE_URL,
        params={"sportId": 1, "startDate": start_day.isoformat(), "endDate": end_day.isoformat()},
        timeout=120,
    )
    response.raise_for_status()
    payload = response.json()

    out: set[int] = set()
    for date_obj in payload.get("dates", []):
        for game in date_obj.get("games", []):
            game_type = (game.get("gameType") or "").upper()
            if allowed_game_types and game_type not in allowed_game_types:
                continue
            coded = ((game.get("status") or {}).get("codedGameState") or "").upper()
            detailed = ((game.get("status") or {}).get("detailedState") or "").lower()
            if coded not in {"F", "O"} and "final" not in detailed:
                continue
            game_id = as_int(game.get("gamePk"))
            if game_id is not None:
                out.add(game_id)
    return sorted(out)


def build_backfill_game_ids(
    session: requests.Session,
    start_season: int,
    end_season: int,
    allowed_game_types: set[str],
) -> list[int]:
    if start_season > end_season:
        raise ValueError("--start-season cannot be greater than --end-season")
    game_ids: set[int] = set()
    for season in range(start_season, end_season + 1):
        print(f"Collecting schedule game IDs for season {season}...")
        for window_start, window_end in month_windows(date(season, 1, 1), date(season, 12, 31)):
            game_ids.update(fetch_game_ids_window(session, window_start, window_end, allowed_game_types))
    return sorted(game_ids)


def build_daily_game_ids(
    session: requests.Session,
    ref_day: date,
    lookback_days: int,
    lookahead_days: int,
    allowed_game_types: set[str],
) -> list[int]:
    start_day = ref_day - timedelta(days=max(0, lookback_days))
    end_day = ref_day + timedelta(days=max(0, lookahead_days))
    return fetch_game_ids_window(session, start_day, end_day, allowed_game_types)


def fetch_feed_live(session: requests.Session, game_id: int) -> dict[str, Any]:
    response = session.get(FEED_URL.format(game_id=game_id), timeout=180)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError(f"Unexpected feed/live payload for game {game_id}")
    return payload


def barrel_bounds(exit_velocity: float) -> tuple[float, float]:
    if exit_velocity < 98.0:
        return 999.0, -999.0
    if exit_velocity >= 116.0:
        return 8.0, 50.0
    delta = int(exit_velocity) - 98
    low = max(8.0, 26.0 - float(delta))
    high = min(50.0, 30.0 + float(delta))
    return low, high


def is_barrel(exit_velocity: float, launch_angle: float) -> bool:
    low, high = barrel_bounds(exit_velocity)
    return low <= launch_angle <= high


def parse_game_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    game_data = payload.get("gameData") or {}
    live_data = payload.get("liveData") or {}
    plays = (live_data.get("plays") or {}).get("allPlays") or []
    if not isinstance(plays, list):
        return []

    game = game_data.get("game") or {}
    dt = game_data.get("datetime") or {}
    teams = game_data.get("teams") or {}
    home_id = as_int((teams.get("home") or {}).get("id"))
    away_id = as_int((teams.get("away") or {}).get("id"))
    game_id = as_int(payload.get("gamePk") or game.get("pk"))
    official_date = dt.get("officialDate")
    season_year = as_int(game.get("season"))
    game_type = (game.get("type") or "").upper()

    if game_id is None or official_date is None or season_year is None or not game_type:
        return []
    if home_id is None or away_id is None:
        return []

    aggs: dict[int, BatterGameAgg] = {}

    for play in plays:
        if not isinstance(play, dict):
            continue
        matchup = play.get("matchup") or {}
        about = play.get("about") or {}
        batter_id = as_int((matchup.get("batter") or {}).get("id"))
        if batter_id is None:
            continue

        half_inning = (about.get("halfInning") or "").lower()
        if half_inning == "top":
            team_id = away_id
            opp_id = home_id
            is_home = False
        elif half_inning == "bottom":
            team_id = home_id
            opp_id = away_id
            is_home = True
        else:
            continue

        agg = aggs.get(batter_id)
        if agg is None:
            agg = BatterGameAgg(
                game_id=game_id,
                official_date=official_date,
                season_year=season_year,
                game_type=game_type,
                player_id=batter_id,
                team_id=team_id,
                opponent_team_id=opp_id,
                is_home=is_home,
            )
            aggs[batter_id] = agg

        agg.add_plate_appearance()
        play_events = play.get("playEvents")
        if not isinstance(play_events, list):
            continue

        for ev in play_events:
            if not isinstance(ev, dict):
                continue
            hit_data = ev.get("hitData")
            if not isinstance(hit_data, dict) or not hit_data:
                continue
            agg.add_batted_ball(
                launch_speed=as_float(hit_data.get("launchSpeed")),
                launch_angle=as_float(hit_data.get("launchAngle")),
                total_distance=as_float(hit_data.get("totalDistance")),
                trajectory=(hit_data.get("trajectory") or None),
                hardness=(hit_data.get("hardness") or None),
            )

    return [agg.as_row() for agg in aggs.values()]


def batched(rows: list[dict[str, Any]], batch_size: int) -> Iterable[list[dict[str, Any]]]:
    for i in range(0, len(rows), batch_size):
        yield rows[i : i + batch_size]


def upsert_rows(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    rows: list[dict[str, Any]],
    batch_size: int,
) -> None:
    if not rows:
        return
    endpoint = f"{supabase_url}/rest/v1/{TARGET_TABLE}"
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    params = {"on_conflict": "game_id,player_id"}
    total = (len(rows) + batch_size - 1) // batch_size
    for i, batch in enumerate(batched(rows, batch_size), start=1):
        response = session.post(endpoint, params=params, headers=headers, json=batch, timeout=120)
        if response.status_code >= 300:
            raise RuntimeError(
                f"Upsert failed {TARGET_TABLE} batch {i}/{total} ({response.status_code}): {response.text[:800]}"
            )
        print(f"  {TARGET_TABLE} batch {i}/{total} upserted ({len(batch)} rows)")


def main() -> None:
    args = parse_args()
    session = build_session()
    supabase_url, supabase_key = supabase_creds()
    allowed_game_types = parse_game_types(args.game_types)

    if args.mode == "backfill":
        game_ids = build_backfill_game_ids(session, args.start_season, args.end_season, allowed_game_types)
    else:
        ref_day = datetime.strptime(args.date, "%Y-%m-%d").date() if args.date else datetime.now(timezone.utc).date()
        game_ids = build_daily_game_ids(
            session=session,
            ref_day=ref_day,
            lookback_days=args.lookback_days,
            lookahead_days=args.lookahead_days,
            allowed_game_types=allowed_game_types,
        )

    if args.max_games > 0:
        game_ids = game_ids[: args.max_games]

    print(f"Games to process: {len(game_ids)}")
    pending: list[dict[str, Any]] = []
    total_rows = 0
    failed_games = 0

    for i, game_id in enumerate(game_ids, start=1):
        try:
            rows = parse_game_rows(fetch_feed_live(session, game_id))
            total_rows += len(rows)
            pending.extend(rows)
        except Exception as exc:  # noqa: BLE001
            failed_games += 1
            print(f"  failed game {game_id}: {exc}")

        if args.progress_every > 0 and i % args.progress_every == 0:
            print(f"  progress {i}/{len(game_ids)} games (failed={failed_games}, pending_rows={len(pending)})")

        if not args.dry_run and len(pending) >= max(1, args.batch_size):
            upsert_rows(session, supabase_url, supabase_key, pending, max(1, args.batch_size))
            pending = []

    if args.dry_run:
        print(f"Dry run complete. games={len(game_ids)}, failed_games={failed_games}, rows={total_rows}")
        return

    if pending:
        upsert_rows(session, supabase_url, supabase_key, pending, max(1, args.batch_size))

    print(f"Statcast batting game log ingest complete. games={len(game_ids)}, failed_games={failed_games}, rows={total_rows}")


if __name__ == "__main__":
    main()

