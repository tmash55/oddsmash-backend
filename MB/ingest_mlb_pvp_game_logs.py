#!/usr/bin/env python3
"""Ingest per-game batter vs pitcher logs from MLB play-by-play feed/live."""

from __future__ import annotations

import argparse
import json
import os
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

SCHEDULE_URL = "https://statsapi.mlb.com/api/v1/schedule"
FEED_URL = "https://statsapi.mlb.com/api/v1.1/game/{game_id}/feed/live"
TARGET_TABLE = "mlb_batter_vs_pitcher_game_logs"

NON_PA_PREFIXES = {
    "caught_stealing",
    "stolen_base",
    "pickoff",
    "pickoff_caught_stealing",
}

NON_PA_EVENTS = {
    "wild_pitch",
    "passed_ball",
    "balk",
    "defensive_indiff",
    "other_advance",
}

NO_AB_EVENTS = {
    "walk",
    "intent_walk",
    "hit_by_pitch",
    "sac_fly",
    "sac_bunt",
    "catcher_interf",
}

HIT_BASES = {
    "single": 1,
    "double": 2,
    "triple": 3,
    "home_run": 4,
}


@dataclass
class PairAgg:
    game_id: int
    game_date: str
    season_year: int
    game_type: str
    batter_id: int
    pitcher_id: int
    batting_team_id: int | None
    pitching_team_id: int | None
    is_home: bool | None
    plate_appearances: int = 0
    at_bats: int = 0
    hits: int = 0
    singles: int = 0
    doubles: int = 0
    triples: int = 0
    home_runs: int = 0
    strike_outs: int = 0
    walks: int = 0
    intentional_walks: int = 0
    hit_by_pitch: int = 0
    sac_flies: int = 0
    sac_bunts: int = 0
    rbi: int = 0
    total_bases: int = 0
    pitches_seen: int = 0
    first_pa_atbat_index: int | None = None
    last_pa_atbat_index: int | None = None
    source_events: list[dict[str, Any]] = field(default_factory=list)

    def add_event(
        self,
        event_type: str,
        event_name: str | None,
        description: str | None,
        at_bat_index: int | None,
        inning: int | None,
        half_inning: str | None,
        rbi: int,
        pitch_count: int,
    ) -> None:
        self.pitches_seen += pitch_count
        self.rbi += rbi

        self.source_events.append(
            {
                "atBatIndex": at_bat_index,
                "inning": inning,
                "halfInning": half_inning,
                "eventType": event_type,
                "event": event_name,
                "rbi": rbi,
                "pitches": pitch_count,
                "description": description,
            }
        )

        if is_plate_appearance(event_type):
            self.plate_appearances += 1
            if at_bat_index is not None:
                if self.first_pa_atbat_index is None or at_bat_index < self.first_pa_atbat_index:
                    self.first_pa_atbat_index = at_bat_index
                if self.last_pa_atbat_index is None or at_bat_index > self.last_pa_atbat_index:
                    self.last_pa_atbat_index = at_bat_index

            if is_at_bat(event_type):
                self.at_bats += 1

        if event_type in HIT_BASES:
            bases = HIT_BASES[event_type]
            self.hits += 1
            self.total_bases += bases
            if bases == 1:
                self.singles += 1
            elif bases == 2:
                self.doubles += 1
            elif bases == 3:
                self.triples += 1
            elif bases == 4:
                self.home_runs += 1

        if event_type.startswith("strikeout"):
            self.strike_outs += 1
        if event_type == "walk":
            self.walks += 1
        if event_type == "intent_walk":
            self.walks += 1
            self.intentional_walks += 1
        if event_type == "hit_by_pitch":
            self.hit_by_pitch += 1
        if event_type == "sac_fly":
            self.sac_flies += 1
        if event_type == "sac_bunt":
            self.sac_bunts += 1

    def as_row(self) -> dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        avg = (self.hits / self.at_bats) if self.at_bats > 0 else None
        obp_den = self.plate_appearances
        obp_num = self.hits + self.walks + self.hit_by_pitch
        obp = (obp_num / obp_den) if obp_den > 0 else None
        slg = (self.total_bases / self.at_bats) if self.at_bats > 0 else None
        ops = (obp + slg) if (obp is not None and slg is not None) else None

        return {
            "game_id": self.game_id,
            "game_date": self.game_date,
            "season_year": self.season_year,
            "game_type": self.game_type,
            "batter_id": self.batter_id,
            "pitcher_id": self.pitcher_id,
            "batting_team_id": self.batting_team_id,
            "pitching_team_id": self.pitching_team_id,
            "is_home": self.is_home,
            "plate_appearances": self.plate_appearances,
            "at_bats": self.at_bats,
            "hits": self.hits,
            "singles": self.singles,
            "doubles": self.doubles,
            "triples": self.triples,
            "home_runs": self.home_runs,
            "strike_outs": self.strike_outs,
            "walks": self.walks,
            "intentional_walks": self.intentional_walks,
            "hit_by_pitch": self.hit_by_pitch,
            "sac_flies": self.sac_flies,
            "sac_bunts": self.sac_bunts,
            "rbi": self.rbi,
            "total_bases": self.total_bases,
            "pitches_seen": self.pitches_seen,
            "first_pa_atbat_index": self.first_pa_atbat_index,
            "last_pa_atbat_index": self.last_pa_atbat_index,
            "avg": avg,
            "obp": obp,
            "slg": slg,
            "ops": ops,
            "source_events": self.source_events,
            "updated_at": now_iso,
            "last_refreshed_at": now_iso,
        }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ingest per-game MLB batter-vs-pitcher logs from play-by-play.")
    parser.add_argument("--mode", choices=["backfill", "daily"], default="daily")
    parser.add_argument("--start-season", type=int, default=2023)
    parser.add_argument("--end-season", type=int, default=date.today().year)
    parser.add_argument("--date", default="", help="Reference date for daily mode (YYYY-MM-DD). default=today")
    parser.add_argument("--lookback-days", type=int, default=1)
    parser.add_argument("--lookahead-days", type=int, default=0)
    parser.add_argument("--game-types", default="R,F,D,L,W")
    parser.add_argument("--batch-size", type=int, default=250)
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


def parse_game_types(raw: str) -> set[str]:
    return {item.strip().upper() for item in raw.split(",") if item.strip()}


def is_plate_appearance(event_type: str) -> bool:
    if not event_type:
        return False
    for prefix in NON_PA_PREFIXES:
        if event_type.startswith(prefix):
            return False
    if event_type in NON_PA_EVENTS:
        return False
    return True


def is_at_bat(event_type: str) -> bool:
    if not is_plate_appearance(event_type):
        return False
    return event_type not in NO_AB_EVENTS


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


def fetch_game_ids_window(
    session: requests.Session,
    start_day: date,
    end_day: date,
    allowed_game_types: set[str],
) -> list[int]:
    params = {
        "sportId": 1,
        "startDate": start_day.isoformat(),
        "endDate": end_day.isoformat(),
    }
    response = session.get(SCHEDULE_URL, params=params, timeout=120)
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
        season_start = date(season, 1, 1)
        season_end = date(season, 12, 31)
        print(f"Collecting schedule game IDs for season {season}...")
        for window_start, window_end in month_windows(season_start, season_end):
            window_ids = fetch_game_ids_window(
                session=session,
                start_day=window_start,
                end_day=window_end,
                allowed_game_types=allowed_game_types,
            )
            game_ids.update(window_ids)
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
    return fetch_game_ids_window(
        session=session,
        start_day=start_day,
        end_day=end_day,
        allowed_game_types=allowed_game_types,
    )


def fetch_feed_live(session: requests.Session, game_id: int) -> dict[str, Any]:
    response = session.get(FEED_URL.format(game_id=game_id), timeout=180)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError(f"Unexpected feed/live payload for game {game_id}")
    return payload


def parse_game_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    game_data = payload.get("gameData") or {}
    live_data = payload.get("liveData") or {}
    plays = (live_data.get("plays") or {}).get("allPlays") or []
    if not isinstance(plays, list):
        return []

    game = game_data.get("game") or {}
    dt = game_data.get("datetime") or {}
    teams = game_data.get("teams") or {}
    home_team = teams.get("home") or {}
    away_team = teams.get("away") or {}

    game_id = as_int(payload.get("gamePk") or game.get("pk"))
    game_date = dt.get("officialDate")
    season_year = as_int(game.get("season"))
    game_type = (game.get("type") or "").upper()
    home_id = as_int(home_team.get("id"))
    away_id = as_int(away_team.get("id"))

    if game_id is None or not game_date or season_year is None or not game_type:
        return []

    aggs: dict[tuple[int, int], PairAgg] = {}

    for play in plays:
        if not isinstance(play, dict):
            continue
        matchup = play.get("matchup") or {}
        result = play.get("result") or {}
        about = play.get("about") or {}

        batter_id = as_int((matchup.get("batter") or {}).get("id"))
        pitcher_id = as_int((matchup.get("pitcher") or {}).get("id"))
        event_type = (result.get("eventType") or "").strip()
        if batter_id is None or pitcher_id is None or not event_type:
            continue

        half_inning = (about.get("halfInning") or "").lower()
        batting_team_id = away_id if half_inning == "top" else home_id if half_inning == "bottom" else None
        pitching_team_id = home_id if half_inning == "top" else away_id if half_inning == "bottom" else None
        is_home = None if batting_team_id is None or home_id is None else (batting_team_id == home_id)

        key = (batter_id, pitcher_id)
        if key not in aggs:
            aggs[key] = PairAgg(
                game_id=game_id,
                game_date=game_date,
                season_year=season_year,
                game_type=game_type,
                batter_id=batter_id,
                pitcher_id=pitcher_id,
                batting_team_id=batting_team_id,
                pitching_team_id=pitching_team_id,
                is_home=is_home,
            )

        pitch_count = 0
        play_events = play.get("playEvents")
        if isinstance(play_events, list):
            pitch_count = sum(1 for ev in play_events if isinstance(ev, dict) and ev.get("isPitch"))

        aggs[key].add_event(
            event_type=event_type,
            event_name=result.get("event"),
            description=result.get("description"),
            at_bat_index=as_int(about.get("atBatIndex")),
            inning=as_int(about.get("inning")),
            half_inning=about.get("halfInning"),
            rbi=as_int(result.get("rbi")) or 0,
            pitch_count=pitch_count,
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
    params = {"on_conflict": "game_id,batter_id,pitcher_id"}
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
        game_ids = build_backfill_game_ids(
            session=session,
            start_season=args.start_season,
            end_season=args.end_season,
            allowed_game_types=allowed_game_types,
        )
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
            payload = fetch_feed_live(session=session, game_id=game_id)
            rows = parse_game_rows(payload)
            total_rows += len(rows)
            pending.extend(rows)
        except Exception as exc:  # noqa: BLE001
            failed_games += 1
            print(f"  failed game {game_id}: {exc}")

        if args.progress_every > 0 and i % args.progress_every == 0:
            print(f"  progress {i}/{len(game_ids)} games (failed={failed_games}, pending_rows={len(pending)})")

        if not args.dry_run and len(pending) >= max(1, args.batch_size):
            upsert_rows(
                session=session,
                supabase_url=supabase_url,
                supabase_key=supabase_key,
                rows=pending,
                batch_size=max(1, args.batch_size),
            )
            pending = []

    if args.dry_run:
        print(f"Dry run complete. games={len(game_ids)}, failed_games={failed_games}, rows={total_rows}")
        return

    if pending:
        upsert_rows(
            session=session,
            supabase_url=supabase_url,
            supabase_key=supabase_key,
            rows=pending,
            batch_size=max(1, args.batch_size),
        )

    print(f"PVP game log ingest complete. games={len(game_ids)}, failed_games={failed_games}, rows={total_rows}")


if __name__ == "__main__":
    main()
