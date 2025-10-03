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

# Sleeper API endpoint for season stats
API_BASE = "https://api.sleeper.app/v1/stats/nfl/regular/{season}?season_type=regular&position=all"


def _current_nfl_season() -> int:
    """Determine current NFL season year based on current date"""
    now = datetime.now(timezone.utc)
    # NFL season typically runs from September to February of next year
    # If we're in Jan-July, we're still in the previous season
    if now.month >= 9:
        return now.year
    else:
        return now.year - 1


def fetch_sleeper_season_stats(season: int, timeout: float = 15.0) -> Dict[str, Any]:
    """Fetch season stats from Sleeper API for given season"""
    url = API_BASE.format(season=season)
    print(f"Fetching from: {url}")
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()
    return resp.json()


def _reverse_map_by_sleeper(cache: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Create reverse mapping from sleeper_id to player metadata"""
    rev: Dict[str, Dict[str, Any]] = {}
    for _, meta in cache.items():
        sid = meta.get("sleeper_id")
        if sid is None:
            continue
        sid_str = str(sid)
        rev.setdefault(sid_str, meta)
    return rev




def upsert_season_stats(season: int, stats_map: Dict[str, Any], enrich_cache: Dict[str, Dict[str, Any]]) -> int:
    """Upsert season stats to Supabase table"""
    sb = supabase_client()
    rows: List[Dict[str, Any]] = []
    now_iso = datetime.now(timezone.utc).isoformat()

    # Build reverse lookup from sleeper_id to our metadata
    sid_to_meta = _reverse_map_by_sleeper(enrich_cache)

    skipped_count = 0
    for sleeper_id, stat in stats_map.items():
        meta = sid_to_meta.get(str(sleeper_id), {})
        
        # Skip players not found in our nfl_players table (no metadata = not in DB)
        if not meta or not meta.get("player_id"):
            skipped_count += 1
            continue
        
        row = {
            "season": season,
            "sleeper_id": str(sleeper_id),
            "player_id": meta.get("player_id"),
            "full_name": meta.get("full_name"),
            "position": meta.get("position"),
            "team_abbr": meta.get("team_abbr"),
            "team_id": meta.get("team_id"),
            "stats": stat,
            "updated_at": now_iso,
        }
        rows.append(row)

    # Batch in chunks to avoid payload limits
    total = 0
    chunk_size = 500
    for i in range(0, len(rows), chunk_size):
        chunk = rows[i : i + chunk_size]
        # Upsert by (season, sleeper_id)
        sb.table("nfl_season_stats").upsert(chunk, on_conflict="season,sleeper_id").execute()
        total += len(chunk)
    
    if skipped_count > 0:
        print(f"Skipped {skipped_count} players not found in nfl_players table")
    
    return total


def run(season: int | None):
    """Main execution function"""
    # Resolve season if not provided
    if season is None:
        season = _current_nfl_season()

    print(f"Loading season stats for NFL {season}")
    
    # Load players directly from Supabase to enrich rows (names/teams/ids)
    cache = load_players_from_supabase_generic("nfl")

    # Fetch and upsert
    data = fetch_sleeper_season_stats(season)
    count = upsert_season_stats(season, data, cache)
    print(f"Upserted {count} season stat records for {season}")


def main():
    """CLI entry point"""
    ap = argparse.ArgumentParser(description="Sleeper season stats loader -> Supabase")
    ap.add_argument("--season", type=int, default=None, 
                   help="NFL season year (e.g., 2025). If omitted, computed from current date.")
    args = ap.parse_args()
    run(args.season)


if __name__ == "__main__":
    main()
