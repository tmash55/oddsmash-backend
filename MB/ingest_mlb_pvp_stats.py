#!/usr/bin/env python3
"""Ingest MLB career PVP (batter vs pitcher) totals and season splits."""

from __future__ import annotations

import argparse
import csv
import json
import os
import time
from collections.abc import Iterable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

PEOPLE_STATS_URL = "https://statsapi.mlb.com/api/v1/people/{person_id}/stats"
TOTALS_TABLE = "mlb_batter_vs_pitcher_totals"
SEASONS_TABLE = "mlb_batter_vs_pitcher_season_stats"
PLAYERS_TABLE = "mlb_players_hr"
GAMES_TABLE = "mlb_games"

PITCHER_POSITION_CODES = {"P", "SP", "RP", "CP"}
PITCHER_POSITION_TYPES = {"pitcher"}

NULL_STRINGS = {
    "",
    "-",
    "--",
    "---",
    ".---",
    "-.--",
    "-.---",
    "N/A",
    "NA",
    "null",
    "None",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ingest MLB batter-vs-pitcher PVP stats from MLB StatsAPI.")
    parser.add_argument(
        "--mode",
        choices=["daily", "pairs"],
        default="daily",
        help="daily=use probable pitchers + opposing hitters, pairs=use explicit IDs",
    )
    parser.add_argument("--date", default="", help="Reference date for daily mode (YYYY-MM-DD). default=today")
    parser.add_argument("--lookahead-days", type=int, default=1, help="Daily mode lookahead window")
    parser.add_argument("--lookback-days", type=int, default=0, help="Daily mode lookback window")
    parser.add_argument(
        "--game-types",
        default="R,F,D,L,W",
        help="Comma-separated game types included for daily candidate games",
    )
    parser.add_argument("--active-only", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--batter-id", type=int, default=0, help="pairs mode single batter ID")
    parser.add_argument("--pitcher-id", type=int, default=0, help="pairs mode single pitcher ID")
    parser.add_argument(
        "--pairs-file",
        default="",
        help="pairs mode optional CSV/JSON file of batter_id,pitcher_id pairs",
    )
    parser.add_argument("--max-pairs", type=int, default=0, help="Optional processing cap")
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--progress-every", type=int, default=100)
    parser.add_argument("--sleep-ms", type=int, default=0)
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
        if value is None:
            return None
        text = str(value).strip()
        if text in NULL_STRINGS:
            return None
        return int(float(text))
    except (TypeError, ValueError):
        return None


def as_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        text = str(value).strip()
        if text in NULL_STRINGS:
            return None
        if text and set(text) <= {"-", "."}:
            return None
        return float(text)
    except (TypeError, ValueError):
        return None


def parse_ref_date(raw: str) -> date:
    if not raw:
        return datetime.now(timezone.utc).date()
    return datetime.strptime(raw, "%Y-%m-%d").date()


def parse_game_types(raw: str) -> set[str]:
    out = {item.strip().upper() for item in raw.split(",") if item.strip()}
    return out


def batched(rows: list[dict[str, Any]], batch_size: int) -> Iterable[list[dict[str, Any]]]:
    for i in range(0, len(rows), batch_size):
        yield rows[i : i + batch_size]


def postgrest_get_paginated(
    session: requests.Session,
    endpoint: str,
    headers: dict[str, str],
    base_params: dict[str, str],
    limit: int = 1000,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    offset = 0
    while True:
        params = dict(base_params)
        params["limit"] = str(limit)
        params["offset"] = str(offset)
        response = session.get(endpoint, params=params, headers=headers, timeout=120)
        response.raise_for_status()
        rows = response.json()
        if not isinstance(rows, list):
            raise RuntimeError(f"Unexpected response from {endpoint}")
        out.extend(rows)
        if len(rows) < limit:
            break
        offset += limit
    return out


def fetch_candidate_games_daily(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    start_day: date,
    end_day: date,
    allowed_game_types: set[str],
) -> list[dict[str, Any]]:
    endpoint = f"{supabase_url}/rest/v1/{GAMES_TABLE}"
    headers = {"apikey": supabase_key, "Authorization": f"Bearer {supabase_key}"}
    game_type_filter = ",".join(sorted(allowed_game_types))
    params = {
        "select": "game_id,game_date,game_type,home_id,away_id,home_probable_pitcher_id,away_probable_pitcher_id",
        "game_date": f"gte.{start_day.isoformat()}",
        "and": f"(game_date.lte.{end_day.isoformat()},game_type.in.({game_type_filter}))",
        "order": "game_date.asc,game_id.asc",
    }
    rows = postgrest_get_paginated(session, endpoint, headers, params)
    out: list[dict[str, Any]] = []
    for row in rows:
        home_pitcher = as_int(row.get("home_probable_pitcher_id"))
        away_pitcher = as_int(row.get("away_probable_pitcher_id"))
        if home_pitcher is None and away_pitcher is None:
            continue
        out.append(row)
    return out


def is_hitter_row(row: dict[str, Any], active_only: bool) -> bool:
    if as_int(row.get("mlb_player_id")) is None:
        return False

    if active_only:
        status_code = (row.get("status_code") or "").strip().upper()
        status = (row.get("status") or "").strip().lower()
        if status_code and status_code != "A":
            return False
        if not status_code and status and status not in {"active", "a"}:
            return False

    pos_type = (row.get("pos_type") or "").strip().lower()
    pos_abbr = (row.get("pos_abbr") or "").strip().upper()
    position = (row.get("position") or "").strip().upper()

    if pos_type in PITCHER_POSITION_TYPES:
        return False
    if pos_abbr in PITCHER_POSITION_CODES:
        return False
    if position in PITCHER_POSITION_CODES:
        return False
    return True


def fetch_team_hitters(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    team_ids: set[int],
    active_only: bool,
) -> dict[int, list[int]]:
    if not team_ids:
        return {}

    endpoint = f"{supabase_url}/rest/v1/{PLAYERS_TABLE}"
    headers = {"apikey": supabase_key, "Authorization": f"Bearer {supabase_key}"}
    team_list = ",".join(str(tid) for tid in sorted(team_ids))
    params = {
        "select": "mlb_player_id,team_id,pos_type,pos_abbr,position,status,status_code",
        "team_id": f"in.({team_list})",
        "mlb_player_id": "not.is.null",
        "order": "team_id.asc,mlb_player_id.asc",
    }
    rows = postgrest_get_paginated(session, endpoint, headers, params)

    out: dict[int, list[int]] = {tid: [] for tid in team_ids}
    for row in rows:
        team_id = as_int(row.get("team_id"))
        player_id = as_int(row.get("mlb_player_id"))
        if team_id is None or player_id is None:
            continue
        if not is_hitter_row(row, active_only=active_only):
            continue
        out.setdefault(team_id, []).append(player_id)

    for tid in list(out.keys()):
        out[tid] = sorted(set(out[tid]))
    return out


def build_daily_pairs(
    games: list[dict[str, Any]],
    team_hitters: dict[int, list[int]],
) -> list[tuple[int, int]]:
    pairs: set[tuple[int, int]] = set()
    for game in games:
        home_id = as_int(game.get("home_id"))
        away_id = as_int(game.get("away_id"))
        home_pitcher = as_int(game.get("home_probable_pitcher_id"))
        away_pitcher = as_int(game.get("away_probable_pitcher_id"))

        if away_id is not None and home_pitcher is not None:
            for batter_id in team_hitters.get(away_id, []):
                pairs.add((batter_id, home_pitcher))

        if home_id is not None and away_pitcher is not None:
            for batter_id in team_hitters.get(home_id, []):
                pairs.add((batter_id, away_pitcher))

    return sorted(pairs, key=lambda p: (p[1], p[0]))


def load_pairs_file(path: str) -> list[tuple[int, int]]:
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"pairs file not found: {path}")

    if file_path.suffix.lower() == ".json":
        data = json.loads(file_path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise RuntimeError("JSON pairs file must be a list")
        out: list[tuple[int, int]] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            batter_id = as_int(item.get("batter_id"))
            pitcher_id = as_int(item.get("pitcher_id"))
            if batter_id is None or pitcher_id is None:
                continue
            out.append((batter_id, pitcher_id))
        return out

    out: list[tuple[int, int]] = []
    with file_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            batter_id = as_int(row.get("batter_id"))
            pitcher_id = as_int(row.get("pitcher_id"))
            if batter_id is None or pitcher_id is None:
                continue
            out.append((batter_id, pitcher_id))
    return out


def build_pairs(args: argparse.Namespace, session: requests.Session, supabase_url: str, supabase_key: str) -> list[tuple[int, int]]:
    if args.mode == "pairs":
        pairs: list[tuple[int, int]] = []
        if args.batter_id and args.pitcher_id:
            pairs.append((args.batter_id, args.pitcher_id))
        if args.pairs_file:
            pairs.extend(load_pairs_file(args.pairs_file))
        pairs = sorted(set(pairs))
        if not pairs:
            raise RuntimeError("pairs mode requires --batter-id/--pitcher-id or --pairs-file")
        return pairs

    ref_day = parse_ref_date(args.date)
    start_day = ref_day - timedelta(days=max(0, args.lookback_days))
    end_day = ref_day + timedelta(days=max(0, args.lookahead_days))
    allowed_game_types = parse_game_types(args.game_types)
    games = fetch_candidate_games_daily(
        session=session,
        supabase_url=supabase_url,
        supabase_key=supabase_key,
        start_day=start_day,
        end_day=end_day,
        allowed_game_types=allowed_game_types,
    )
    team_ids: set[int] = set()
    for row in games:
        home_id = as_int(row.get("home_id"))
        away_id = as_int(row.get("away_id"))
        if home_id is not None:
            team_ids.add(home_id)
        if away_id is not None:
            team_ids.add(away_id)

    team_hitters = fetch_team_hitters(
        session=session,
        supabase_url=supabase_url,
        supabase_key=supabase_key,
        team_ids=team_ids,
        active_only=args.active_only,
    )
    return build_daily_pairs(games=games, team_hitters=team_hitters)


def fetch_vs_player(
    session: requests.Session,
    batter_id: int,
    pitcher_id: int,
) -> dict[str, Any]:
    response = session.get(
        PEOPLE_STATS_URL.format(person_id=batter_id),
        params={
            "stats": "vsPlayer",
            "group": "hitting",
            "opposingPlayerId": str(pitcher_id),
        },
        timeout=120,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError("Unexpected vsPlayer response payload")
    return payload


def extract_stats_nodes(payload: dict[str, Any]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    stats = payload.get("stats")
    if not isinstance(stats, list):
        return None, []

    total_node: dict[str, Any] | None = None
    season_nodes: list[dict[str, Any]] = []
    for node in stats:
        if not isinstance(node, dict):
            continue
        display_name = ((node.get("type") or {}).get("displayName") or "").strip()
        splits = node.get("splits")
        if not isinstance(splits, list):
            continue
        if display_name == "vsPlayerTotal":
            total_node = splits[0] if splits else None
        elif display_name == "vsPlayer":
            season_nodes = [split for split in splits if isinstance(split, dict)]
    return total_node, season_nodes


def map_stat_fields(stat: dict[str, Any]) -> dict[str, Any]:
    return {
        "games_played": as_int(stat.get("gamesPlayed")),
        "at_bats": as_int(stat.get("atBats")),
        "plate_appearances": as_int(stat.get("plateAppearances")),
        "hits": as_int(stat.get("hits")),
        "doubles": as_int(stat.get("doubles")),
        "triples": as_int(stat.get("triples")),
        "home_runs": as_int(stat.get("homeRuns")),
        "strike_outs": as_int(stat.get("strikeOuts")),
        "base_on_balls": as_int(stat.get("baseOnBalls")),
        "intentional_walks": as_int(stat.get("intentionalWalks")),
        "hit_by_pitch": as_int(stat.get("hitByPitch")),
        "rbi": as_int(stat.get("rbi")),
        "runs": as_int(stat.get("runs")),
        "total_bases": as_int(stat.get("totalBases")),
        "number_of_pitches": as_int(stat.get("numberOfPitches")),
        "left_on_base": as_int(stat.get("leftOnBase")),
        "sac_bunts": as_int(stat.get("sacBunts")),
        "sac_flies": as_int(stat.get("sacFlies")),
        "ground_outs": as_int(stat.get("groundOuts")),
        "air_outs": as_int(stat.get("airOuts")),
        "ground_into_double_play": as_int(stat.get("groundIntoDoublePlay")),
        "ground_into_triple_play": as_int(stat.get("groundIntoTriplePlay")),
        "avg": as_float(stat.get("avg")),
        "obp": as_float(stat.get("obp")),
        "slg": as_float(stat.get("slg")),
        "ops": as_float(stat.get("ops")),
        "babip": as_float(stat.get("babip")),
        "ground_outs_to_airouts": as_float(stat.get("groundOutsToAirouts")),
        "at_bats_per_home_run": as_float(stat.get("atBatsPerHomeRun")),
    }


def build_total_row(
    batter_id: int,
    pitcher_id: int,
    payload: dict[str, Any],
    total_node: dict[str, Any] | None,
) -> dict[str, Any]:
    now_iso = datetime.now(timezone.utc).isoformat()
    base = {
        "batter_id": batter_id,
        "pitcher_id": pitcher_id,
        "updated_at": now_iso,
        "last_refreshed_at": now_iso,
    }

    if not total_node:
        base["has_matchup_data"] = False
        base["source_payload"] = payload
        return base

    stat = total_node.get("stat") or {}
    row = {
        **base,
        "has_matchup_data": True,
        "game_type": total_node.get("gameType"),
        "source_payload": total_node,
        **map_stat_fields(stat if isinstance(stat, dict) else {}),
    }
    return row


def build_season_rows(
    batter_id: int,
    pitcher_id: int,
    season_nodes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    now_iso = datetime.now(timezone.utc).isoformat()
    rows: list[dict[str, Any]] = []
    for split in season_nodes:
        season_year = as_int(split.get("season"))
        if season_year is None:
            continue
        stat = split.get("stat") or {}
        rows.append(
            {
                "batter_id": batter_id,
                "pitcher_id": pitcher_id,
                "season_year": season_year,
                "game_type": split.get("gameType"),
                "source_payload": split,
                "last_refreshed_at": now_iso,
                "updated_at": now_iso,
                **map_stat_fields(stat if isinstance(stat, dict) else {}),
            }
        )
    return rows


def upsert_rows(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    table_name: str,
    conflict_cols: str,
    rows: list[dict[str, Any]],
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
    params = {"on_conflict": conflict_cols}

    total = (len(rows) + batch_size - 1) // batch_size
    for i, batch in enumerate(batched(rows, batch_size), start=1):
        response = session.post(endpoint, params=params, headers=headers, json=batch, timeout=120)
        if response.status_code >= 300:
            raise RuntimeError(
                f"Upsert failed {table_name} batch {i}/{total} ({response.status_code}): {response.text[:800]}"
            )
        print(f"  {table_name} batch {i}/{total} upserted ({len(batch)} rows)")


def main() -> None:
    args = parse_args()
    session = build_session()
    supabase_url, supabase_key = supabase_creds()

    pairs = build_pairs(args=args, session=session, supabase_url=supabase_url, supabase_key=supabase_key)
    if args.max_pairs > 0:
        pairs = pairs[: args.max_pairs]

    print(f"Pairs to process: {len(pairs)}")
    pending_totals: list[dict[str, Any]] = []
    pending_seasons: list[dict[str, Any]] = []

    processed = 0
    failed = 0
    total_season_rows = 0

    for batter_id, pitcher_id in pairs:
        try:
            payload = fetch_vs_player(session=session, batter_id=batter_id, pitcher_id=pitcher_id)
            total_node, season_nodes = extract_stats_nodes(payload)
            pending_totals.append(build_total_row(batter_id=batter_id, pitcher_id=pitcher_id, payload=payload, total_node=total_node))
            season_rows = build_season_rows(batter_id=batter_id, pitcher_id=pitcher_id, season_nodes=season_nodes)
            pending_seasons.extend(season_rows)
            total_season_rows += len(season_rows)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"  failed pair batter={batter_id} pitcher={pitcher_id}: {exc}")

        processed += 1

        if args.progress_every > 0 and processed % args.progress_every == 0:
            print(
                f"  progress {processed}/{len(pairs)} pairs "
                f"(failed={failed}, pending_totals={len(pending_totals)}, pending_seasons={len(pending_seasons)})"
            )

        if not args.dry_run:
            if len(pending_totals) >= max(1, args.batch_size):
                upsert_rows(
                    session=session,
                    supabase_url=supabase_url,
                    supabase_key=supabase_key,
                    table_name=TOTALS_TABLE,
                    conflict_cols="batter_id,pitcher_id",
                    rows=pending_totals,
                    batch_size=max(1, args.batch_size),
                )
                pending_totals = []
            if len(pending_seasons) >= max(1, args.batch_size):
                upsert_rows(
                    session=session,
                    supabase_url=supabase_url,
                    supabase_key=supabase_key,
                    table_name=SEASONS_TABLE,
                    conflict_cols="batter_id,pitcher_id,season_year",
                    rows=pending_seasons,
                    batch_size=max(1, args.batch_size),
                )
                pending_seasons = []

        if args.sleep_ms > 0:
            time.sleep(args.sleep_ms / 1000.0)

    if args.dry_run:
        print(
            f"Dry run complete. processed={processed}, failed={failed}, "
            f"totals_rows={len(pairs)}, season_rows={total_season_rows}"
        )
        return

    if pending_totals:
        upsert_rows(
            session=session,
            supabase_url=supabase_url,
            supabase_key=supabase_key,
            table_name=TOTALS_TABLE,
            conflict_cols="batter_id,pitcher_id",
            rows=pending_totals,
            batch_size=max(1, args.batch_size),
        )
    if pending_seasons:
        upsert_rows(
            session=session,
            supabase_url=supabase_url,
            supabase_key=supabase_key,
            table_name=SEASONS_TABLE,
            conflict_cols="batter_id,pitcher_id,season_year",
            rows=pending_seasons,
            batch_size=max(1, args.batch_size),
        )

    print(
        "PVP ingest complete. "
        f"processed={processed}, failed={failed}, totals_rows={len(pairs)}, season_rows={total_season_rows}"
    )


if __name__ == "__main__":
    main()
