#!/usr/bin/env python3
"""Backfill MLB batter/pitcher pitch-type summary tables from MLB Stats API pitchArsenal."""

from __future__ import annotations

import argparse
import os
import time
from collections.abc import Iterable
from datetime import date, datetime, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

STATS_URL = "https://statsapi.mlb.com/api/v1/stats"
PEOPLE_STATS_URL = "https://statsapi.mlb.com/api/v1/people/{person_id}/stats"
PEOPLE_URL = "https://statsapi.mlb.com/api/v1/people"

BATTING_TABLE = "mlb_batter_pitchtype_summary"
PITCHING_TABLE = "mlb_pitcher_pitchtype_summary"
LEGACY_PLAYERS_TABLE = "mlb_players"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Backfill mlb_batter_pitchtype_summary and mlb_pitcher_pitchtype_summary from MLB API."
    )
    parser.add_argument("--start-season", type=int, default=2023)
    parser.add_argument("--end-season", type=int, default=date.today().year)
    parser.add_argument(
        "--game-types",
        default="R",
        help="Comma-separated game types for season player pool discovery (default: R).",
    )
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--progress-every", type=int, default=100)
    parser.add_argument(
        "--max-players-per-group",
        type=int,
        default=0,
        help="Optional cap for testing per season/group (0 = no cap).",
    )
    parser.add_argument(
        "--sleep-ms",
        type=int,
        default=0,
        help="Optional delay between player requests (milliseconds).",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--sync-legacy-players",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Auto-upsert missing player IDs into legacy mlb_players table for FK compatibility.",
    )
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


def as_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def fetch_team_abbr_map(session: requests.Session, supabase_url: str, supabase_key: str) -> dict[int, str]:
    endpoint = f"{supabase_url}/rest/v1/mlb_teams"
    headers = {"apikey": supabase_key, "Authorization": f"Bearer {supabase_key}"}
    response = session.get(endpoint, params={"select": "team_id,abbreviation"}, headers=headers, timeout=90)
    response.raise_for_status()
    rows = response.json()
    if not isinstance(rows, list):
        raise RuntimeError("Unexpected mlb_teams response from Supabase")

    out: dict[int, str] = {}
    for row in rows:
        team_id = as_int(row.get("team_id"))
        abbr = row.get("abbreviation")
        if team_id is None or not isinstance(abbr, str) or not abbr.strip():
            continue
        out[team_id] = abbr.strip()
    return out


def fetch_legacy_player_ids(session: requests.Session, supabase_url: str, supabase_key: str) -> set[int]:
    endpoint = f"{supabase_url}/rest/v1/{LEGACY_PLAYERS_TABLE}"
    headers = {"apikey": supabase_key, "Authorization": f"Bearer {supabase_key}"}
    ids: set[int] = set()
    offset = 0
    limit = 1000
    while True:
        params = {
            "select": "player_id",
            "limit": str(limit),
            "offset": str(offset),
        }
        response = session.get(endpoint, params=params, headers=headers, timeout=90)
        response.raise_for_status()
        rows = response.json()
        if not isinstance(rows, list):
            raise RuntimeError("Unexpected mlb_players response from Supabase")
        for row in rows:
            player_id = as_int(row.get("player_id"))
            if player_id is not None:
                ids.add(player_id)
        if len(rows) < limit:
            break
        offset += limit
    return ids


def fetch_season_group_splits(
    session: requests.Session,
    season: int,
    group: str,
    game_types: str,
) -> list[dict[str, Any]]:
    params = {
        "stats": "season",
        "group": group,
        "season": season,
        "sportIds": 1,
        "gameType": game_types,
        "playerPool": "ALL",
        "limit": 20000,
    }
    response = session.get(STATS_URL, params=params, timeout=120)
    response.raise_for_status()
    payload = response.json()
    stats = payload.get("stats", [])
    if not stats:
        return []
    splits = stats[0].get("splits", [])
    return splits if isinstance(splits, list) else []


def season_player_team_map(
    season_splits: list[dict[str, Any]],
    team_abbr_map: dict[int, str],
) -> dict[int, str | None]:
    out: dict[int, str | None] = {}
    for split in season_splits:
        player = split.get("player") or {}
        team = split.get("team") or {}
        player_id = as_int(player.get("id"))
        team_id = as_int(team.get("id"))
        if player_id is None:
            continue
        out[player_id] = team_abbr_map.get(team_id) if team_id is not None else None
    return out


def fetch_pitch_arsenal_splits(
    session: requests.Session,
    person_id: int,
    season: int,
    group: str,
) -> list[dict[str, Any]]:
    params = {"stats": "pitchArsenal", "group": group, "season": season}
    response = session.get(PEOPLE_STATS_URL.format(person_id=person_id), params=params, timeout=90)
    response.raise_for_status()
    payload = response.json()
    stats = payload.get("stats", [])
    if not stats:
        return []
    splits = stats[0].get("splits", [])
    return splits if isinstance(splits, list) else []


def fetch_people_by_ids(session: requests.Session, player_ids: list[int]) -> list[dict[str, Any]]:
    if not player_ids:
        return []
    response = session.get(
        PEOPLE_URL,
        params={"personIds": ",".join(str(pid) for pid in player_ids)},
        timeout=120,
    )
    response.raise_for_status()
    payload = response.json()
    people = payload.get("people", [])
    return people if isinstance(people, list) else []


def build_legacy_player_rows(people: list[dict[str, Any]], valid_team_ids: set[int]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for person in people:
        player_id = as_int(person.get("id"))
        if player_id is None:
            continue
        primary_position = person.get("primaryPosition") or {}
        status = person.get("status") or {}
        team = person.get("currentTeam") or {}
        team_id = as_int(team.get("id"))
        if team_id not in valid_team_ids:
            team_id = None

        rows.append(
            {
                "player_id": player_id,
                "full_name": person.get("fullName"),
                "jersey_number": as_int(person.get("primaryNumber")),
                "position_abbreviation": primary_position.get("abbreviation"),
                "position_name": primary_position.get("name"),
                "position_type": primary_position.get("type"),
                "status_code": status.get("code"),
                "status_description": status.get("description"),
                "team_id": team_id,
            }
        )
    deduped: dict[int, dict[str, Any]] = {}
    for row in rows:
        pid = as_int(row.get("player_id"))
        if pid is not None:
            deduped[pid] = row
    return list(deduped.values())


def upsert_legacy_players(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    rows: list[dict[str, Any]],
    batch_size: int,
) -> None:
    endpoint = f"{supabase_url}/rest/v1/{LEGACY_PLAYERS_TABLE}"
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    params = {"on_conflict": "player_id"}
    total = (len(rows) + batch_size - 1) // batch_size
    for i, batch in enumerate(batched(rows, batch_size), start=1):
        response = session.post(endpoint, params=params, headers=headers, json=batch, timeout=120)
        if response.status_code >= 300:
            raise RuntimeError(
                f"Upsert failed {LEGACY_PLAYERS_TABLE} batch {i}/{total} "
                f"({response.status_code}): {response.text[:800]}"
            )
        print(f"  {LEGACY_PLAYERS_TABLE} batch {i}/{total} upserted ({len(batch)} rows)")


def pitch_arsenal_to_rows(
    person_id: int,
    season: int,
    team_name_alt: str | None,
    splits: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    now_iso = datetime.now(timezone.utc).isoformat()
    rows: list[dict[str, Any]] = []

    for split in splits:
        stat = split.get("stat") or {}
        pitch = stat.get("type") or {}

        pitch_type = pitch.get("code")
        pitch_name = pitch.get("description")
        pitches = as_int(stat.get("count"))
        percentage = as_float(stat.get("percentage"))
        pitch_usage = (percentage * 100.0) if percentage is not None else None

        if not isinstance(pitch_type, str) or not pitch_type.strip():
            continue

        row = {
            "player_id": person_id,
            "season_year": season,
            "team_name_alt": team_name_alt,
            "pitch_type": pitch_type.strip(),
            "pitch_name": pitch_name.strip() if isinstance(pitch_name, str) else None,
            "pitches": pitches,
            "pitch_usage": pitch_usage,
            "last_updated": now_iso,
        }
        rows.append(row)

    # Keep one row per (player_id, season_year, pitch_type)
    deduped: dict[tuple[int, int, str], dict[str, Any]] = {}
    for row in rows:
        key = (
            as_int(row.get("player_id")) or -1,
            as_int(row.get("season_year")) or -1,
            str(row.get("pitch_type") or ""),
        )
        deduped[key] = row
    return list(deduped.values())


def batched(rows: list[dict[str, Any]], batch_size: int) -> Iterable[list[dict[str, Any]]]:
    for idx in range(0, len(rows), batch_size):
        yield rows[idx : idx + batch_size]


def upsert_rows(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    table_name: str,
    rows: list[dict[str, Any]],
    batch_size: int,
) -> None:
    endpoint = f"{supabase_url}/rest/v1/{table_name}"
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    params = {"on_conflict": "player_id,season_year,pitch_type"}

    total = (len(rows) + batch_size - 1) // batch_size
    for i, batch in enumerate(batched(rows, batch_size), start=1):
        response = session.post(endpoint, params=params, headers=headers, json=batch, timeout=120)
        if response.status_code >= 300:
            raise RuntimeError(
                f"Upsert failed {table_name} batch {i}/{total} ({response.status_code}): {response.text[:800]}"
            )
        print(f"  {table_name} batch {i}/{total} upserted ({len(batch)} rows)")


def ingest_group_for_season(
    session: requests.Session,
    season: int,
    group: str,
    game_types: str,
    team_abbr_map: dict[int, str],
    progress_every: int,
    sleep_ms: int,
    max_players_per_group: int,
) -> list[dict[str, Any]]:
    season_splits = fetch_season_group_splits(session, season, group, game_types)
    player_team = season_player_team_map(season_splits, team_abbr_map)
    player_ids = sorted(player_team.keys())
    if max_players_per_group > 0:
        player_ids = player_ids[:max_players_per_group]
    print(f"  {group}: season player pool={len(player_ids)}")

    out_rows: list[dict[str, Any]] = []
    for idx, player_id in enumerate(player_ids, start=1):
        splits = fetch_pitch_arsenal_splits(session, player_id, season, group)
        rows = pitch_arsenal_to_rows(player_id, season, player_team.get(player_id), splits)
        out_rows.extend(rows)

        if progress_every > 0 and (idx % progress_every == 0 or idx == len(player_ids)):
            print(
                f"    {group} player {idx}/{len(player_ids)} | "
                f"rows_accumulated={len(out_rows)}"
            )
        if sleep_ms > 0:
            time.sleep(sleep_ms / 1000.0)

    # Final dedupe at season-group level.
    deduped: dict[tuple[int, int, str], dict[str, Any]] = {}
    for row in out_rows:
        key = (
            as_int(row.get("player_id")) or -1,
            as_int(row.get("season_year")) or -1,
            str(row.get("pitch_type") or ""),
        )
        deduped[key] = row
    return list(deduped.values())


def main() -> None:
    args = parse_args()
    if args.start_season > args.end_season:
        raise ValueError("--start-season cannot be greater than --end-season")

    game_types = ",".join([t.strip().upper() for t in args.game_types.split(",") if t.strip()])
    if not game_types:
        raise ValueError("--game-types must include at least one value")

    session = build_session()
    supabase_url, supabase_key = supabase_creds()
    team_abbr_map = fetch_team_abbr_map(session, supabase_url, supabase_key)
    legacy_player_ids = fetch_legacy_player_ids(session, supabase_url, supabase_key)
    print(f"Loaded mlb_teams abbreviations: {len(team_abbr_map)}")
    print(f"Loaded legacy mlb_players IDs: {len(legacy_player_ids)}")

    total_batter_rows = 0
    total_pitcher_rows = 0

    for season in range(args.start_season, args.end_season + 1):
        print(f"\nSeason {season} ({game_types})")

        batter_rows = ingest_group_for_season(
            session=session,
            season=season,
            group="hitting",
            game_types=game_types,
            team_abbr_map=team_abbr_map,
            progress_every=max(1, args.progress_every),
            sleep_ms=max(0, args.sleep_ms),
            max_players_per_group=max(0, args.max_players_per_group),
        )
        pitcher_rows = ingest_group_for_season(
            session=session,
            season=season,
            group="pitching",
            game_types=game_types,
            team_abbr_map=team_abbr_map,
            progress_every=max(1, args.progress_every),
            sleep_ms=max(0, args.sleep_ms),
            max_players_per_group=max(0, args.max_players_per_group),
        )

        print(f"  batter rows ready: {len(batter_rows)}")
        print(f"  pitcher rows ready: {len(pitcher_rows)}")

        season_player_ids = {as_int(r.get('player_id')) for r in batter_rows + pitcher_rows}
        season_player_ids = {pid for pid in season_player_ids if pid is not None}
        missing_legacy = sorted(pid for pid in season_player_ids if pid not in legacy_player_ids)
        if missing_legacy and args.sync_legacy_players:
            print(f"  syncing missing legacy mlb_players IDs: {len(missing_legacy)}")
            sync_rows: list[dict[str, Any]] = []
            team_ids = set(team_abbr_map.keys())
            for idx in range(0, len(missing_legacy), 100):
                people = fetch_people_by_ids(session, missing_legacy[idx : idx + 100])
                sync_rows.extend(build_legacy_player_rows(people, team_ids))
            if sync_rows:
                if args.dry_run:
                    print(f"  dry-run: would upsert {len(sync_rows)} rows into {LEGACY_PLAYERS_TABLE}")
                else:
                    upsert_legacy_players(
                        session=session,
                        supabase_url=supabase_url,
                        supabase_key=supabase_key,
                        rows=sync_rows,
                        batch_size=max(1, args.batch_size),
                    )
                legacy_player_ids.update(
                    {as_int(r.get("player_id")) for r in sync_rows if as_int(r.get("player_id")) is not None}
                )

        # FK-safe final filter.
        batter_rows = [r for r in batter_rows if as_int(r.get("player_id")) in legacy_player_ids]
        pitcher_rows = [r for r in pitcher_rows if as_int(r.get("player_id")) in legacy_player_ids]
        print(f"  batter rows FK-safe: {len(batter_rows)}")
        print(f"  pitcher rows FK-safe: {len(pitcher_rows)}")

        total_batter_rows += len(batter_rows)
        total_pitcher_rows += len(pitcher_rows)

        if args.dry_run:
            continue

        if batter_rows:
            upsert_rows(
                session=session,
                supabase_url=supabase_url,
                supabase_key=supabase_key,
                table_name=BATTING_TABLE,
                rows=batter_rows,
                batch_size=max(1, args.batch_size),
            )
        if pitcher_rows:
            upsert_rows(
                session=session,
                supabase_url=supabase_url,
                supabase_key=supabase_key,
                table_name=PITCHING_TABLE,
                rows=pitcher_rows,
                batch_size=max(1, args.batch_size),
            )

    print("\nPitch-type summary ingest complete.")
    print(f"Total batter rows processed: {total_batter_rows}")
    print(f"Total pitcher rows processed: {total_pitcher_rows}")
    if args.dry_run:
        print("Dry run complete. No database writes performed.")


if __name__ == "__main__":
    main()
