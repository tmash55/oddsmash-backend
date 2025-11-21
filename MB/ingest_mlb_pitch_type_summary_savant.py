#!/usr/bin/env python3
"""Backfill MLB pitch-type summary tables from Baseball Savant pitch-arsenal data."""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
from collections.abc import Iterable
from datetime import date, datetime, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

SAVANT_URL = "https://baseballsavant.mlb.com/leaderboard/pitch-arsenal-stats"
BATTING_TABLE = "mlb_batter_pitchtype_summary"
PITCHING_TABLE = "mlb_pitcher_pitchtype_summary"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Backfill MLB pitch-type summary from Savant leaderboard data.")
    parser.add_argument("--start-season", type=int, default=2023)
    parser.add_argument("--end-season", type=int, default=date.today().year)
    parser.add_argument(
        "--entity",
        choices=["pitcher", "batter", "both"],
        default="pitcher",
        help="Which summary table(s) to load.",
    )
    parser.add_argument("--min-pa", type=int, default=1, help="Savant minimum PA filter (default: 1).")
    parser.add_argument("--batch-size", type=int, default=500)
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
        text = str(value).strip()
        if text == "":
            return None
        return int(float(text))
    except (TypeError, ValueError):
        return None


def as_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        text = str(value).strip()
        if text == "":
            return None
        return float(text)
    except (TypeError, ValueError):
        return None


def clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def parse_leaderboard_data(payload: str) -> list[dict[str, Any]]:
    marker = "var leaderboardData = "
    start = payload.find(marker)
    if start == -1:
        raise RuntimeError("Could not find Savant leaderboardData payload")

    i = start + len(marker)
    while i < len(payload) and payload[i].isspace():
        i += 1
    if i >= len(payload) or payload[i] != "[":
        raise RuntimeError("Unexpected Savant leaderboardData format")

    depth = 0
    in_string = False
    escaped = False
    end_idx = -1
    for j in range(i, len(payload)):
        ch = payload[j]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue

        if ch == '"':
            in_string = True
            continue
        if ch == "[":
            depth += 1
            continue
        if ch == "]":
            depth -= 1
            if depth == 0:
                end_idx = j
                break

    if end_idx == -1:
        raise RuntimeError("Could not parse Savant leaderboardData JSON boundaries")

    parsed = json.loads(payload[i : end_idx + 1])
    if not isinstance(parsed, list):
        raise RuntimeError("Savant leaderboardData payload is not a list")
    return [row for row in parsed if isinstance(row, dict)]


def fetch_savant_rows(
    session: requests.Session,
    season: int,
    entity: str,
    min_pa: int,
) -> list[dict[str, Any]]:
    params = {
        "type": entity,
        "year": season,
        "min": min_pa,
    }
    response = session.get(SAVANT_URL, params=params, timeout=120)
    response.raise_for_status()
    text = response.text

    try:
        return parse_leaderboard_data(text)
    except Exception:
        csv_params = dict(params)
        csv_params["csv"] = "true"
        csv_response = session.get(SAVANT_URL, params=csv_params, timeout=120)
        csv_response.raise_for_status()
        csv_text = csv_response.content.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(csv_text))
        if not reader.fieldnames:
            return []
        return [row for row in reader if isinstance(row, dict)]


def rows_to_db_rows(raw_rows: list[dict[str, Any]], season: int) -> list[dict[str, Any]]:
    now_iso = datetime.now(timezone.utc).isoformat()
    rows: list[dict[str, Any]] = []
    for raw in raw_rows:
        player_id = as_int(raw.get("player_id"))
        pitch_type = clean_text(raw.get("pitch_type"))
        if player_id is None or not pitch_type:
            continue

        row = {
            "player_id": player_id,
            "season_year": season,
            "team_name_alt": clean_text(raw.get("team_name_alt")),
            "pitch_type": pitch_type,
            "pitch_name": clean_text(raw.get("pitch_name")),
            "run_value_per_100": as_float(raw.get("run_value_per_100")),
            "run_value": as_float(raw.get("run_value")),
            "pitches": as_int(raw.get("pitches")),
            "pitch_usage": as_float(raw.get("pitch_usage")),
            "pa": as_int(raw.get("pa")),
            "obp": as_float(raw.get("obp")),
            "iso": as_float(raw.get("iso")),
            "babip": as_float(raw.get("babip")),
            "ba": as_float(raw.get("ba")),
            "slg": as_float(raw.get("slg")),
            "woba": as_float(raw.get("woba")),
            "whiff_percent": as_float(raw.get("whiff_percent")),
            "k_percent": as_float(raw.get("k_percent")),
            "put_away": as_float(raw.get("put_away")),
            "est_ba": as_float(raw.get("est_ba")),
            "est_slg": as_float(raw.get("est_slg")),
            "est_woba": as_float(raw.get("est_woba")),
            "xba": as_float(raw.get("est_ba")),
            "xslg": as_float(raw.get("est_slg")),
            "xwoba": as_float(raw.get("est_woba")),
            "launch_angle_avg": as_float(raw.get("launch_angle_avg")),
            "exit_velocity_avg": as_float(raw.get("exit_velocity_avg")),
            "hard_hit_percent": as_float(raw.get("hard_hit_percent")),
            "sweet_spot_percent": as_float(raw.get("sweet_spot_percent")),
            "barrel_batted_rate": as_float(raw.get("barrel_batted_rate")),
            "total_pitches": as_int(raw.get("total_pitches")),
            "last_updated": now_iso,
        }
        rows.append(row)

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
    for i in range(0, len(rows), batch_size):
        yield rows[i : i + batch_size]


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


def main() -> None:
    args = parse_args()
    if args.start_season > args.end_season:
        raise ValueError("--start-season cannot be greater than --end-season")

    session = build_session()
    supabase_url, supabase_key = supabase_creds()

    entities: list[tuple[str, str]] = []
    if args.entity in {"pitcher", "both"}:
        entities.append(("pitcher", PITCHING_TABLE))
    if args.entity in {"batter", "both"}:
        entities.append(("batter", BATTING_TABLE))

    totals: dict[str, int] = {tbl: 0 for _, tbl in entities}
    for season in range(args.start_season, args.end_season + 1):
        print(f"\nSeason {season}")
        for entity, table in entities:
            raw_rows = fetch_savant_rows(session, season=season, entity=entity, min_pa=max(0, args.min_pa))
            db_rows = rows_to_db_rows(raw_rows, season)
            print(f"  {entity}: raw_rows={len(raw_rows)} upsert_rows={len(db_rows)}")
            totals[table] += len(db_rows)

            if args.dry_run or not db_rows:
                continue
            upsert_rows(
                session=session,
                supabase_url=supabase_url,
                supabase_key=supabase_key,
                table_name=table,
                rows=db_rows,
                batch_size=max(1, args.batch_size),
            )

    print("\nSavant pitch-type summary ingest complete.")
    for _, table in entities:
        print(f"Total rows processed for {table}: {totals[table]}")
    if args.dry_run:
        print("Dry run complete. No database writes performed.")


if __name__ == "__main__":
    main()
