#!/usr/bin/env python3
"""Sync missing Sleeper MLB player IDs into mlb_players_hr."""

from __future__ import annotations

import argparse
import os
import re
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

SLEEPER_URL = "https://api.sleeper.app/v1/players/mlb"
PLAYERS_TABLE = "mlb_players_hr"
TEAMS_TABLE = "mlb_teams"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sync missing Sleeper IDs to mlb_players_hr.")
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument(
        "--fill-all",
        action="store_true",
        help="If set, evaluate all rows even if sleeper_player_id already exists.",
    )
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
    return text if text else None


def normalize_name(name: str | None) -> str:
    if not name:
        return ""
    normalized = re.sub(r"[^a-z0-9]", "", name.lower())
    return normalized


def batched(rows: list[dict[str, Any]], batch_size: int) -> Iterable[list[dict[str, Any]]]:
    for i in range(0, len(rows), batch_size):
        yield rows[i : i + batch_size]


def fetch_paginated_rows(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    table_name: str,
    select_cols: str,
) -> list[dict[str, Any]]:
    endpoint = f"{supabase_url}/rest/v1/{table_name}"
    headers = {"apikey": supabase_key, "Authorization": f"Bearer {supabase_key}"}
    rows: list[dict[str, Any]] = []
    offset = 0
    page_size = 1000

    while True:
        params = {
            "select": select_cols,
            "limit": str(page_size),
            "offset": str(offset),
        }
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


def fetch_team_abbr_map(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
) -> dict[int, str]:
    rows = fetch_paginated_rows(
        session=session,
        supabase_url=supabase_url,
        supabase_key=supabase_key,
        table_name=TEAMS_TABLE,
        select_cols="team_id,abbreviation",
    )
    team_map: dict[int, str] = {}
    for row in rows:
        team_id = as_int(row.get("team_id"))
        abbr = clean_text(row.get("abbreviation"))
        if team_id is not None and abbr:
            team_map[team_id] = abbr.upper()
    return team_map


def fetch_players_hr(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
) -> list[dict[str, Any]]:
    return fetch_paginated_rows(
        session=session,
        supabase_url=supabase_url,
        supabase_key=supabase_key,
        table_name=PLAYERS_TABLE,
        select_cols="id,mlb_player_id,name,team_id,sleeper_player_id",
    )


def fetch_sleeper_players(session: requests.Session) -> dict[str, Any]:
    response = session.get(SLEEPER_URL, timeout=120)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError("Unexpected Sleeper payload (expected object keyed by sleeper player id)")
    return payload


def build_sleeper_indexes(
    sleeper_players: dict[str, Any],
) -> tuple[dict[int, str], dict[tuple[str, str], str], int]:
    swish_map: dict[int, str] = {}
    name_team_map: dict[tuple[str, str], str] = {}
    conflict_count = 0

    for sleeper_id, player_blob in sleeper_players.items():
        if not isinstance(player_blob, dict):
            continue

        sleeper_pid = clean_text(player_blob.get("player_id")) or clean_text(sleeper_id)
        if not sleeper_pid:
            continue

        swish_id = as_int(player_blob.get("swish_id"))
        if swish_id is not None:
            existing = swish_map.get(swish_id)
            if existing and existing != sleeper_pid:
                conflict_count += 1
            else:
                swish_map[swish_id] = sleeper_pid

        full_name = (
            clean_text(player_blob.get("full_name"))
            or clean_text((player_blob.get("metadata") or {}).get("full_name"))
        )
        team_abbr = clean_text(player_blob.get("team")) or clean_text(player_blob.get("team_abbr"))
        name_key = normalize_name(full_name)
        team_key = team_abbr.upper() if team_abbr else ""
        if not name_key:
            continue

        key = (name_key, team_key)
        existing = name_team_map.get(key)
        if existing and existing != sleeper_pid:
            conflict_count += 1
        else:
            name_team_map[key] = sleeper_pid

    return swish_map, name_team_map, conflict_count


def build_updates(
    players_hr_rows: list[dict[str, Any]],
    team_abbr_map: dict[int, str],
    swish_map: dict[int, str],
    name_team_map: dict[tuple[str, str], str],
    fill_all: bool,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    updates: list[dict[str, Any]] = []
    stats = {
        "total_rows": len(players_hr_rows),
        "already_had_sleeper": 0,
        "matched_by_swish": 0,
        "matched_by_name_team": 0,
        "matched_conflict_existing_sleeper": 0,
        "unmatched": 0,
        "evaluated": 0,
    }
    now_iso = datetime.now(timezone.utc).isoformat()

    existing_owner_by_sleeper: dict[str, str] = {}
    for row in players_hr_rows:
        sleeper_id = clean_text(row.get("sleeper_player_id"))
        db_id = clean_text(row.get("id"))
        if sleeper_id and db_id:
            existing_owner_by_sleeper[sleeper_id] = db_id

    for row in players_hr_rows:
        db_id = clean_text(row.get("id"))
        mlb_player_id = as_int(row.get("mlb_player_id"))
        current_sleeper = clean_text(row.get("sleeper_player_id"))

        if not fill_all and current_sleeper:
            stats["already_had_sleeper"] += 1
            continue

        stats["evaluated"] += 1
        if db_id is None or mlb_player_id is None:
            stats["unmatched"] += 1
            continue

        matched_sleeper = swish_map.get(mlb_player_id)
        if matched_sleeper:
            stats["matched_by_swish"] += 1
        else:
            name_key = normalize_name(clean_text(row.get("name")))
            team_id = as_int(row.get("team_id"))
            team_abbr = team_abbr_map.get(team_id, "") if team_id is not None else ""
            if name_key:
                matched_sleeper = name_team_map.get((name_key, team_abbr))
                if matched_sleeper:
                    stats["matched_by_name_team"] += 1

        if not matched_sleeper:
            stats["unmatched"] += 1
            continue

        existing_owner = existing_owner_by_sleeper.get(matched_sleeper)
        if existing_owner and existing_owner != db_id:
            stats["matched_conflict_existing_sleeper"] += 1
            continue

        if current_sleeper and current_sleeper == matched_sleeper:
            continue

        updates.append(
            {
                "id": db_id,
                "sleeper_player_id": matched_sleeper,
                "updated_at": now_iso,
            }
        )
        existing_owner_by_sleeper[matched_sleeper] = db_id

    return updates, stats


def upsert_players_hr(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    rows: list[dict[str, Any]],
    batch_size: int,
) -> None:
    if not rows:
        return
    endpoint = f"{supabase_url}/rest/v1/{PLAYERS_TABLE}"
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
        "Content-Type": "application/json",
        "Prefer": "return=minimal",
    }
    total = len(rows)
    for i, row in enumerate(rows, start=1):
        db_id = clean_text(row.get("id"))
        if not db_id:
            continue
        payload = {
            "sleeper_player_id": clean_text(row.get("sleeper_player_id")),
            "updated_at": row.get("updated_at"),
        }
        response = session.patch(
            endpoint,
            params={"id": f"eq.{db_id}"},
            headers=headers,
            json=payload,
            timeout=120,
        )
        if response.status_code >= 300:
            raise RuntimeError(
                f"Patch failed {PLAYERS_TABLE} row {i}/{total} "
                f"({response.status_code}): {response.text[:800]}"
            )
        if i % max(1, batch_size) == 0 or i == total:
            print(f"  {PLAYERS_TABLE} patched {i}/{total} rows")


def main() -> None:
    args = parse_args()
    session = build_session()
    supabase_url, supabase_key = supabase_creds()

    print("Loading team map and mlb_players_hr rows...")
    team_abbr_map = fetch_team_abbr_map(session, supabase_url, supabase_key)
    players_hr_rows = fetch_players_hr(session, supabase_url, supabase_key)
    print(f"Loaded team abbreviations: {len(team_abbr_map)}")
    print(f"Loaded mlb_players_hr rows: {len(players_hr_rows)}")

    print("Fetching Sleeper MLB players...")
    sleeper_players = fetch_sleeper_players(session)
    print(f"Loaded Sleeper players: {len(sleeper_players)}")

    swish_map, name_team_map, conflict_count = build_sleeper_indexes(sleeper_players)
    print(f"Sleeper swish_id index size: {len(swish_map)}")
    print(f"Sleeper name+team index size: {len(name_team_map)}")
    print(f"Sleeper index conflicts detected: {conflict_count}")

    updates, stats = build_updates(
        players_hr_rows=players_hr_rows,
        team_abbr_map=team_abbr_map,
        swish_map=swish_map,
        name_team_map=name_team_map,
        fill_all=args.fill_all,
    )

    print("Match summary:")
    print(f"  evaluated: {stats['evaluated']}")
    print(f"  already had sleeper id: {stats['already_had_sleeper']}")
    print(f"  matched by swish_id: {stats['matched_by_swish']}")
    print(f"  matched by name+team: {stats['matched_by_name_team']}")
    print(f"  matched but skipped (existing sleeper id conflict): {stats['matched_conflict_existing_sleeper']}")
    print(f"  unmatched: {stats['unmatched']}")
    print(f"  updates prepared: {len(updates)}")

    if args.dry_run:
        print("Dry run complete. No database writes performed.")
        return

    upsert_players_hr(
        session=session,
        supabase_url=supabase_url,
        supabase_key=supabase_key,
        rows=updates,
        batch_size=max(1, args.batch_size),
    )
    print("Sleeper ID sync complete.")


if __name__ == "__main__":
    main()
