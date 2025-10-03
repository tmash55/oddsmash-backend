from __future__ import annotations

import os
import sys
import json
import time
import argparse
from typing import Dict, Any, List, Tuple
from datetime import datetime, timezone, timedelta

import requests

# Load .env file if it exists
try:
    from dotenv import load_dotenv
    load_dotenv("/opt/oddsmash/.env")
except ImportError:
    # If python-dotenv not available, manually load .env
    env_path = "/opt/oddsmash/.env"
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                if line.strip() and not line.startswith('#') and '=' in line:
                    key, value = line.strip().split('=', 1)
                    os.environ[key] = value

# Reuse Supabase client and direct Supabase loader (no Redis dependency)
from common.player_resolver import supabase_client, load_players_from_supabase_generic
API_BASE = "https://api.sleeper.app/v1/projections/nfl/regular/{season}/{week}?season_type=regular&position=all"


def _labor_day_thursday_anchor(year: int) -> datetime:
    sep1 = datetime(year, 9, 1, 0, 0, 0, tzinfo=timezone.utc)
    offset_to_monday = (0 - sep1.weekday()) % 7  # Monday = 0
    labor_day = sep1 + timedelta(days=offset_to_monday)
    return labor_day + timedelta(days=3)  # Thursday after Labor Day


def _nfl_season_week(dt: datetime | None) -> Tuple[int, int]:
    if dt is None:
        dt = datetime.now(timezone.utc)

    if dt.month >= 9:
        season_year = dt.year
        anchor = _labor_day_thursday_anchor(season_year)
        if dt < anchor:
            season_year -= 1
            anchor = _labor_day_thursday_anchor(season_year)
    else:
        season_year = dt.year - 1
        anchor = _labor_day_thursday_anchor(season_year)

    delta_days = (dt - anchor).total_seconds() / 86400.0
    week = int(delta_days // 7) + 1
    if week < 1:
        week = 1
    return season_year, week


def fetch_sleeper_weekly_projections(season: int, week: int, timeout: float = 15.0) -> Dict[str, Any]:
    url = API_BASE.format(season=season, week=week)
    print(f"Fetching from: {url}")
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()
    return resp.json()


def _reverse_map_by_sleeper(cache: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    rev: Dict[str, Dict[str, Any]] = {}
    for _, meta in cache.items():
        sid = meta.get("sleeper_id")
        if sid is None:
            continue
        sid_str = str(sid)
        rev.setdefault(sid_str, meta)
    return rev


def upsert_weekly_projections(season: int, week: int, projections_map: Dict[str, Any], enrich_cache: Dict[str, Dict[str, Any]]) -> int:
    sb = supabase_client()
    rows: List[Dict[str, Any]] = []
    now_iso = datetime.now(timezone.utc).isoformat()

    # Build reverse lookup from sleeper_id to our metadata
    sid_to_meta = _reverse_map_by_sleeper(enrich_cache)

    skipped_count = 0
    for sleeper_id, projection in projections_map.items():
        meta = sid_to_meta.get(str(sleeper_id), {})
        
        # Skip players not found in our nfl_players table (no metadata = not in DB)
        if not meta or not meta.get("player_id"):
            skipped_count += 1
            continue
            
        row = {
            "season": season,
            "week": week,
            "sleeper_id": str(sleeper_id),
            "player_id": meta.get("player_id"),
            "full_name": meta.get("full_name"),
            "position": meta.get("position"),
            "team_abbr": meta.get("team_abbr"),
            "team_id": meta.get("team_id"),
            "projections": projection,
            "updated_at": now_iso,
        }
        rows.append(row)

    # Batch in chunks to avoid payload limits
    total = 0
    chunk_size = 500
    for i in range(0, len(rows), chunk_size):
        chunk = rows[i : i + chunk_size]
        # Upsert by (season, week, sleeper_id)
        sb.table("nfl_sleeper_weekly_projections").upsert(chunk, on_conflict="season,week,sleeper_id").execute()
        total += len(chunk)
    
    if skipped_count > 0:
        print(f"Skipped {skipped_count} players not found in nfl_players table")
    
    return total


def run(season: int | None, week: int | None):
    # Resolve season/week if not provided
    if season is None or week is None:
        s, w = _nfl_season_week(datetime.now(timezone.utc))
        if season is None:
            season = s
        if week is None:
            week = w

    print(f"Loading weekly projections for NFL {season} Week {week}")

    # Load players directly from Supabase to enrich rows (names/teams/ids)
    cache = load_players_from_supabase_generic("nfl")

    # Fetch and upsert
    data = fetch_sleeper_weekly_projections(season, week)
    count = upsert_weekly_projections(season, week, data, cache)
    print(f"Upserted {count} projection records for season={season} week={week}")


def main():
    ap = argparse.ArgumentParser(description="Sleeper weekly projections loader -> Supabase")
    ap.add_argument("--season", type=int, default=None, help="NFL season year (e.g., 2025)")
    ap.add_argument("--week", type=int, default=None, help="NFL week (1-based). If omitted, computed from today.")
    args = ap.parse_args()
    run(args.season, args.week)


if __name__ == "__main__":
    main()
