#!/usr/bin/env python3
"""Backfill MLB hot/cold zone stats for hitters and pitchers."""

from __future__ import annotations

import argparse
import os
from collections.abc import Iterable
from datetime import date, datetime, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

PEOPLE_STATS_URL = "https://statsapi.mlb.com/api/v1/people/{player_id}/stats"
TARGET_TABLE = "mlb_player_hot_cold_zones"

GROUP_TABLE = {
    "hitting": "mlb_batting_season_stats",
    "pitching": "mlb_pitching_season_stats",
}

NULL_STRINGS = {"", "-", "--", "---", ".---", "-.--", "-.---", "N/A", "NA", "null", "None"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Backfill MLB hot/cold zones by season.")
    parser.add_argument("--start-season", type=int, default=2023)
    parser.add_argument("--end-season", type=int, default=date.today().year)
    parser.add_argument("--group", choices=["hitting", "pitching", "both"], default="both")
    parser.add_argument("--batch-size", type=int, default=1000)
    parser.add_argument("--progress-every", type=int, default=100)
    parser.add_argument("--max-player-seasons", type=int, default=0)
    parser.add_argument(
        "--player-ids",
        default="",
        help="Optional comma-separated MLB player IDs. If set, skips Supabase player discovery.",
    )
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
        if value is None:
            return None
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
    if text.startswith("."):
        text = "0" + text
    if text.startswith("-."):
        text = text.replace("-.", "-0.", 1)
    try:
        return float(text)
    except ValueError:
        return None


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


def fetch_player_ids_for_group_season(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    group: str,
    season_year: int,
) -> list[int]:
    table_name = GROUP_TABLE[group]
    endpoint = f"{supabase_url}/rest/v1/{table_name}"
    headers = {"apikey": supabase_key, "Authorization": f"Bearer {supabase_key}"}
    params = {
        "select": "person_id",
        "season": f"eq.{season_year}",
        "person_id": "not.is.null",
        "order": "person_id.asc",
    }
    rows = postgrest_get_paginated(session, endpoint, headers, params)
    ids = {as_int(row.get("person_id")) for row in rows}
    return sorted(pid for pid in ids if pid is not None)


def fetch_hot_cold_payload(
    session: requests.Session,
    player_id: int,
    season_year: int,
    group: str,
) -> dict[str, Any]:
    params = {"stats": "hotColdZones", "group": group, "season": str(season_year)}
    response = session.get(PEOPLE_STATS_URL.format(player_id=player_id), params=params, timeout=120)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError(f"Unexpected hotColdZones payload for player={player_id} season={season_year} group={group}")
    return payload


def map_rows(
    payload: dict[str, Any],
    player_id: int,
    season_year: int,
    stat_group: str,
) -> list[dict[str, Any]]:
    stats = payload.get("stats") or []
    if not isinstance(stats, list):
        return []

    now_iso = datetime.now(timezone.utc).isoformat()
    out: list[dict[str, Any]] = []
    for stat_block in stats:
        if not isinstance(stat_block, dict):
            continue
        splits = stat_block.get("splits") or []
        if not isinstance(splits, list):
            continue
        for split in splits:
            if not isinstance(split, dict):
                continue
            stat = split.get("stat") or {}
            if not isinstance(stat, dict):
                continue
            metric_name = clean_text(stat.get("name")) or "unknown"
            zones = stat.get("zones") or []
            if not isinstance(zones, list):
                continue
            for zone in zones:
                if not isinstance(zone, dict):
                    continue
                zone_code = clean_text(zone.get("zone"))
                if zone_code is None:
                    continue
                value_text = clean_text(zone.get("value"))
                out.append(
                    {
                        "player_id": player_id,
                        "season_year": season_year,
                        "stat_group": stat_group,
                        "metric_name": metric_name,
                        "zone_code": zone_code,
                        "zone_temp": clean_text(zone.get("temp")),
                        "zone_color": clean_text(zone.get("color")),
                        "zone_value_text": value_text,
                        "zone_value": as_float(value_text),
                        "source_payload": zone,
                        "updated_at": now_iso,
                        "last_updated": now_iso,
                    }
                )
    return out


def dedupe_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_key: dict[tuple[int, int, str, str, str], dict[str, Any]] = {}
    for row in rows:
        player_id = as_int(row.get("player_id"))
        season_year = as_int(row.get("season_year"))
        stat_group = str(row.get("stat_group") or "")
        metric_name = str(row.get("metric_name") or "")
        zone_code = str(row.get("zone_code") or "")
        if player_id is None or season_year is None or not stat_group or not metric_name or not zone_code:
            continue
        by_key[(player_id, season_year, stat_group, metric_name, zone_code)] = row
    return list(by_key.values())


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
    params = {"on_conflict": "player_id,season_year,stat_group,metric_name,zone_code"}

    total_batches = (len(rows) + batch_size - 1) // batch_size
    for batch_index, batch in enumerate(batched(rows, batch_size), start=1):
        response = session.post(endpoint, params=params, headers=headers, json=batch, timeout=120)
        if response.status_code >= 300:
            raise RuntimeError(
                f"Upsert failed for {TARGET_TABLE} batch {batch_index}/{total_batches} "
                f"({response.status_code}): {response.text[:800]}"
            )
        print(f"  {TARGET_TABLE} batch {batch_index}/{total_batches} upserted ({len(batch)} rows)")


def main() -> None:
    args = parse_args()
    if args.start_season > args.end_season:
        raise ValueError("--start-season cannot be greater than --end-season")

    groups = ["hitting", "pitching"] if args.group == "both" else [args.group]
    session = build_session()
    manual_player_ids = sorted(
        {int(token.strip()) for token in args.player_ids.split(",") if token.strip()}
    )

    supabase_url = ""
    supabase_key = ""
    if not manual_player_ids or not args.dry_run:
        supabase_url, supabase_key = supabase_creds()

    all_rows: list[dict[str, Any]] = []
    processed = 0
    failures = 0

    for season_year in range(args.start_season, args.end_season + 1):
        for stat_group in groups:
            if manual_player_ids:
                player_ids = manual_player_ids
            else:
                player_ids = fetch_player_ids_for_group_season(
                    session=session,
                    supabase_url=supabase_url,
                    supabase_key=supabase_key,
                    group=stat_group,
                    season_year=season_year,
                )
            print(f"Season {season_year} group={stat_group}: players={len(player_ids)}")

            for player_id in player_ids:
                if args.max_player_seasons > 0 and processed >= args.max_player_seasons:
                    break
                processed += 1
                try:
                    payload = fetch_hot_cold_payload(
                        session=session,
                        player_id=player_id,
                        season_year=season_year,
                        group=stat_group,
                    )
                    all_rows.extend(map_rows(payload, player_id, season_year, stat_group))
                except Exception as exc:  # noqa: BLE001
                    failures += 1
                    print(f"  failed player={player_id} season={season_year} group={stat_group}: {exc}")

                if args.progress_every > 0 and processed % args.progress_every == 0:
                    print(f"  progress player_seasons={processed} failures={failures} rows={len(all_rows)}")

                if args.sleep_ms > 0:
                    from time import sleep

                    sleep(args.sleep_ms / 1000.0)

            if args.max_player_seasons > 0 and processed >= args.max_player_seasons:
                break
        if args.max_player_seasons > 0 and processed >= args.max_player_seasons:
            break

    all_rows = dedupe_rows(all_rows)

    if args.dry_run:
        print(f"Dry run complete. player_seasons={processed} failures={failures} rows={len(all_rows)}")
        return

    upsert_rows(
        session=session,
        supabase_url=supabase_url,
        supabase_key=supabase_key,
        rows=all_rows,
        batch_size=max(1, args.batch_size),
    )
    print(f"Hot/cold zones ingest complete. player_seasons={processed} failures={failures} rows={len(all_rows)}")


if __name__ == "__main__":
    main()
