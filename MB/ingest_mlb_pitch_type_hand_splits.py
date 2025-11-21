#!/usr/bin/env python3
"""Backfill MLB pitch-type handed splits from Savant statcast-pitches-breakdown."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from collections.abc import Iterable
from datetime import date, datetime, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

SAVANT_BREAKDOWN_URL = "https://baseballsavant.mlb.com/player-services/statcast-pitches-breakdown"

ENTITY_CONFIG = {
    "pitcher": {
        "source_table": "mlb_pitcher_pitchtype_summary",
        "target_table": "mlb_pitcher_pitchtype_hand_splits",
        "position_code": "1",
    },
    "batter": {
        "source_table": "mlb_batter_pitchtype_summary",
        "target_table": "mlb_batter_pitchtype_hand_splits",
        "position_code": "9",
    },
}

PITCH_DETAILS_RE = re.compile(r"window\.serverVals\.pitchDetails\s*=\s*(\[[\s\S]*?\]);")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Backfill MLB pitch-type handed splits from Savant.")
    parser.add_argument("--start-season", type=int, default=2023)
    parser.add_argument("--end-season", type=int, default=date.today().year)
    parser.add_argument(
        "--entity",
        choices=["pitcher", "batter", "both"],
        default="both",
        help="Which split table(s) to load.",
    )
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--progress-every", type=int, default=50)
    parser.add_argument("--max-player-seasons", type=int, default=0)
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
        text = str(value).strip()
        if text in {"", "--"}:
            return None
        return int(float(text))
    except (TypeError, ValueError):
        return None


def as_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        text = str(value).strip()
        if text in {"", "--"}:
            return None
        return float(text)
    except (TypeError, ValueError):
        return None


def as_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def fetch_player_seasons(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    table_name: str,
    start_season: int,
    end_season: int,
) -> list[tuple[int, int]]:
    endpoint = f"{supabase_url}/rest/v1/{table_name}"
    headers = {"apikey": supabase_key, "Authorization": f"Bearer {supabase_key}"}
    limit = 1000
    offset = 0
    out: set[tuple[int, int]] = set()

    while True:
        params = {
            "select": "player_id,season_year",
            "and": f"(season_year.gte.{start_season},season_year.lte.{end_season},pa.not.is.null)",
            "order": "season_year.asc,player_id.asc",
            "limit": str(limit),
            "offset": str(offset),
        }
        response = session.get(endpoint, params=params, headers=headers, timeout=90)
        response.raise_for_status()
        rows = response.json()
        if not isinstance(rows, list):
            raise RuntimeError(f"Unexpected response from {table_name}")

        for row in rows:
            player_id = as_int(row.get("player_id"))
            season_year = as_int(row.get("season_year"))
            if player_id is None or season_year is None:
                continue
            out.add((player_id, season_year))

        if len(rows) < limit:
            break
        offset += limit

    return sorted(out, key=lambda x: (x[1], x[0]))


def fetch_pitch_details(
    session: requests.Session,
    player_id: int,
    season_year: int,
    position_code: str,
    hand: str,
) -> list[dict[str, Any]]:
    params = {
        "playerId": str(player_id),
        "position": position_code,
        "hand": hand,
        "pitchBreakdown": "pitches",
        "timeFrame": "yearly",
        "season": str(season_year),
        "pitchType": "",
        "count": "",
        "gameType": "",
        "updatePitches": "true",
    }
    response = session.get(SAVANT_BREAKDOWN_URL, params=params, timeout=120)
    response.raise_for_status()
    text = response.text
    match = PITCH_DETAILS_RE.search(text)
    if not match:
        return []
    payload = match.group(1)
    rows = json.loads(payload)
    return rows if isinstance(rows, list) else []


def map_row(
    raw: dict[str, Any],
    player_id: int,
    season_year: int,
    hand: str,
) -> dict[str, Any] | None:
    pitch_type = as_text(raw.get("api_pitch_type"))
    if not pitch_type:
        return None

    now_iso = datetime.now(timezone.utc).isoformat()
    return {
        "player_id": player_id,
        "season_year": season_year,
        "opponent_hand": hand,
        "pitch_type": pitch_type,
        "pitches": as_int(raw.get("pitches")),
        "pa": as_int(raw.get("pa")),
        "ab": as_int(raw.get("ab")),
        "hits": as_int(raw.get("hits")),
        "singles": as_int(raw.get("singles")),
        "doubles": as_int(raw.get("doubles")),
        "triples": as_int(raw.get("triples")),
        "home_runs": as_int(raw.get("hr")),
        "strikeouts": as_int(raw.get("k")),
        "bbe": as_int(raw.get("bbe")),
        "swings": as_int(raw.get("swings")),
        "misses": as_int(raw.get("misses")),
        "in_zone": as_int(raw.get("in_zone")),
        "out_zone": as_int(raw.get("out_zone")),
        "in_zone_swings": as_int(raw.get("in_zone_swing")),
        "out_zone_swings": as_int(raw.get("out_zone_swing")),
        "in_zone_swing_misses": as_int(raw.get("in_zone_swing_miss")),
        "out_zone_swing_misses": as_int(raw.get("out_zone_swing_miss")),
        "edge": as_int(raw.get("edge")),
        "two_strike_pitches": as_int(raw.get("two_strike_pitches")),
        "barrels": as_int(raw.get("barrels")),
        "hard_hit_bbe": as_int(raw.get("hardhit")),
        "lhb": as_int(raw.get("lhb")),
        "rhb": as_int(raw.get("rhb")),
        "total_pitches": as_int(raw.get("total_pitches")),
        "pitch_percent": as_float(raw.get("pitch_percent")),
        "bb_percent": as_float(raw.get("bb_percent")),
        "k_percent": as_float(raw.get("k_percent")),
        "whiff_percent": as_float(raw.get("whiff_percent")),
        "put_away_percent": as_float(raw.get("put_away_percent")),
        "barrel_percent": as_float(raw.get("brl_percent")),
        "barrel_per_pa_percent": as_float(raw.get("barrel_per_pa_percent")),
        "hard_hit_percent": as_float(raw.get("hard_hit_percent")),
        "ba": as_float(raw.get("ba")),
        "xba": as_float(raw.get("xba")),
        "slg": as_float(raw.get("slg")),
        "xslg": as_float(raw.get("xslg")),
        "woba": as_float(raw.get("woba")),
        "xwoba": as_float(raw.get("xwoba")),
        "xba_diff": as_float(raw.get("xbadiff")),
        "xslg_diff": as_float(raw.get("xslgdiff")),
        "woba_diff": as_float(raw.get("wobadiff")),
        "babip": as_float(raw.get("babip")),
        "bacon": as_float(raw.get("bacon")),
        "xbacon": as_float(raw.get("xbacon")),
        "wobacon": as_float(raw.get("wobacon")),
        "xwobacon": as_float(raw.get("xwobacon")),
        "obp": as_float(raw.get("obp")),
        "xobp": as_float(raw.get("xobp")),
        "iso": as_float(raw.get("iso")),
        "xiso": as_float(raw.get("xiso")),
        "avg_exit_velocity": as_float(raw.get("avg_ev")),
        "avg_launch_angle": as_float(raw.get("avg_la")),
        "release_speed": as_float(raw.get("release_speed")),
        "avg_spin": as_float(raw.get("avg_spin")),
        "avg_extension": as_float(raw.get("avg_extension")),
        "avg_break_x": as_float(raw.get("avg_break_x")),
        "avg_break_z_without_gravity": as_float(raw.get("avg_break_z_without_gravity")),
        "avg_break_z_with_gravity": as_float(raw.get("avg_break_z_with_gravity")),
        "avg_plate_x": as_float(raw.get("avg_plate_x")),
        "avg_plate_z": as_float(raw.get("avg_plate_z")),
        "avg_release_x": as_float(raw.get("avg_release_x")),
        "avg_release_z": as_float(raw.get("avg_release_z")),
        "bat_speed": as_float(raw.get("bat_speed")),
        "swing_length": as_float(raw.get("swing_length")),
        "attack_angle": as_float(raw.get("attack_angle")),
        "attack_direction_pullopp": as_float(raw.get("attack_direction_pullopp")),
        "swing_path_tilt": as_float(raw.get("swing_path_tilt")),
        "intercept_x": as_float(raw.get("intercept_x")),
        "intercept_y": as_float(raw.get("intercept_y")),
        "ideal_attack_angle_rate": as_float(raw.get("ideal_attack_angle_rate")),
        "arm_angle": as_float(raw.get("arm_angle")),
        "swing_percent": as_float(raw.get("swing_percent")),
        "z_swing_percent": as_float(raw.get("z_swing_percent")),
        "oz_swing_percent": as_float(raw.get("oz_swing_percent")),
        "z_swing_miss_percent": as_float(raw.get("z_swing_miss_percent")),
        "oz_swing_miss_percent": as_float(raw.get("oz_swing_miss_percent")),
        "in_zone_percent": as_float(raw.get("in_zone_percent")),
        "out_zone_percent": as_float(raw.get("out_zone_percent")),
        "edge_percent": as_float(raw.get("edge_percent")),
        "gb_percent": as_float(raw.get("gb_percent")),
        "ld_percent": as_float(raw.get("ld_percent")),
        "fb_percent": as_float(raw.get("fb_percent")),
        "pu_percent": as_float(raw.get("pu_percent")),
        "batted_ball_pull": as_int(raw.get("batted_ball_pull")),
        "batted_ball_straight": as_int(raw.get("batted_ball_straight")),
        "batted_ball_oppo": as_int(raw.get("batted_ball_oppo")),
        "batted_ball_pull_percent": as_float(raw.get("batted_ball_pull_percent")),
        "batted_ball_straight_percent": as_float(raw.get("batted_ball_straight_percent")),
        "batted_ball_oppo_percent": as_float(raw.get("batted_ball_oppo_percent")),
        "source_payload": raw,
        "last_updated": now_iso,
    }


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
    params = {"on_conflict": "player_id,season_year,opponent_hand,pitch_type"}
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

    entities: list[str] = []
    if args.entity in {"pitcher", "both"}:
        entities.append("pitcher")
    if args.entity in {"batter", "both"}:
        entities.append("batter")

    for entity in entities:
        cfg = ENTITY_CONFIG[entity]
        source_table = cfg["source_table"]
        target_table = cfg["target_table"]
        position_code = cfg["position_code"]

        player_seasons = fetch_player_seasons(
            session=session,
            supabase_url=supabase_url,
            supabase_key=supabase_key,
            table_name=source_table,
            start_season=args.start_season,
            end_season=args.end_season,
        )
        if args.max_player_seasons > 0:
            player_seasons = player_seasons[: args.max_player_seasons]

        print(f"\n{entity} player-seasons to process: {len(player_seasons)}")
        total_rows = 0
        pending: list[dict[str, Any]] = []

        for i, (player_id, season_year) in enumerate(player_seasons, start=1):
            for hand in ("R", "L"):
                raw_rows = fetch_pitch_details(
                    session=session,
                    player_id=player_id,
                    season_year=season_year,
                    position_code=position_code,
                    hand=hand,
                )
                mapped: list[dict[str, Any]] = []
                for raw in raw_rows:
                    row = map_row(raw, player_id=player_id, season_year=season_year, hand=hand)
                    if row is not None:
                        mapped.append(row)

                total_rows += len(mapped)
                pending.extend(mapped)

                if args.sleep_ms > 0:
                    time.sleep(args.sleep_ms / 1000.0)

            if args.progress_every > 0 and i % args.progress_every == 0:
                print(f"  progress {i}/{len(player_seasons)} player-seasons, pending_rows={len(pending)}")

            if not args.dry_run and len(pending) >= max(1, args.batch_size):
                upsert_rows(
                    session=session,
                    supabase_url=supabase_url,
                    supabase_key=supabase_key,
                    table_name=target_table,
                    rows=pending,
                    batch_size=max(1, args.batch_size),
                )
                pending = []

        if args.dry_run:
            print(f"  {target_table} dry-run rows: {total_rows}")
            continue

        if pending:
            upsert_rows(
                session=session,
                supabase_url=supabase_url,
                supabase_key=supabase_key,
                table_name=target_table,
                rows=pending,
                batch_size=max(1, args.batch_size),
            )

        print(f"  {target_table} total rows processed: {total_rows}")

    print("\nPitch-type hand split ingest complete.")
    if args.dry_run:
        print("Dry run complete. No database writes performed.")


if __name__ == "__main__":
    main()
