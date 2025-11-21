#!/usr/bin/env python3
"""
Fetch NBA schedule using the static/v2 endpoint for faster, season-level access.
Exports to CSV for ingestion into nba_games_hr.

Usage:
    python nba/nba_schedule_v2.py --season 2024-25 --output nba_schedule_full.csv
"""

import argparse
import csv
import sys
import time
from typing import Dict, Any, List

from nba_api.stats.endpoints import scheduleleaguev2

CSV_COLUMNS = [
    "game_id",
    "season",
    "season_type",  # Derived/inferred
    "game_date",
    "game_time_utc",
    "home_team_id",
    "away_team_id",
    "home_team_score",
    "away_team_score",
    "overtime",     # Not directly in v2, but can default False
    "venue_name",
    "attendance",   # Not in v2, default None
    "neutral_site",
    "game_status",
]

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export NBA schedule (v2) to CSV")
    parser.add_argument("--season", default="2025-26", help="Season label, e.g. 2025-26")
    parser.add_argument("--output", default="nba_schedule_full.csv", help="CSV output path")
    return parser.parse_args()

def extract_row(row_dict: Dict[str, Any], season_label: str) -> Dict[str, Any]:
    """
    Map scheduleleaguev2 'SeasonGames' row to our schema.
    """
    # Inspect keys based on your provided schema
    # "gameId" -> game_id
    # "gameDateEst" -> game_date (take first 10 chars)
    # "gameDateTimeUTC" -> game_time_utc
    # "homeTeam_teamId" -> home_team_id
    # "awayTeam_teamId" -> away_team_id
    # "homeTeam_score" -> home_team_score
    # "awayTeam_score" -> away_team_score
    # "arenaName" -> venue_name
    # "isNeutral" -> neutral_site (0/1 usually)
    # "gameStatusText" -> game_status

    game_id = int(row_dict.get("gameId", 0))
    
    # Default regular season unless labeled otherwise? 
    # v2 doesn't have a clean "season_type" column in your schema dump, 
    # but usually preseason/playoffs have distinct game ID prefixes or are in separate calls.
    # For now, default "regular" or infer from date if needed.
    season_type = "regular" 

    return {
        "game_id": game_id,
        "season": season_label,
        "season_type": season_type,
        "game_date": (row_dict.get("gameDateEst") or "")[:10],
        "game_time_utc": row_dict.get("gameDateTimeUTC"),
        "home_team_id": int(row_dict.get("homeTeam_teamId") or 0),
        "away_team_id": int(row_dict.get("awayTeam_teamId") or 0),
        "home_team_score": int(row_dict.get("homeTeam_score") or 0),
        "away_team_score": int(row_dict.get("awayTeam_score") or 0),
        "overtime": False,  # Not available in this endpoint
        "venue_name": row_dict.get("arenaName"),
        "attendance": None, # Not available
        "neutral_site": bool(row_dict.get("isNeutral")),
        "game_status": row_dict.get("gameStatusText"),
    }

def main():
    args = parse_args()
    
    print(f"Fetching schedule for season {args.season}...")
    
    try:
        # LeagueID '00' is NBA
        schedule = scheduleleaguev2.ScheduleLeagueV2(league_id='00', season=args.season)
        
        # The endpoint returns multiple result sets. We want 'SeasonGames'.
        # get_dict() returns { 'resultSets': [ { 'name': '...', 'rowSet': [], ... } ] } 
        # but get_normalized_dict() or get_data_frames() might be easier.
        # Let's use get_normalized_dict() which maps headers to rows.
        data = schedule.get_normalized_dict()
        games_data = data.get("SeasonGames", [])
        
    except Exception as e:
        print(f"Error fetching schedule: {e}", file=sys.stderr)
        sys.exit(1)

    if not games_data:
        print("No games found.")
        return

    rows = []
    for game in games_data:
        try:
            rows.append(extract_row(game, args.season))
        except Exception as e:
            print(f"Skipping row due to error: {e}", file=sys.stderr)

    with open(args.output, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} games to {args.output}")

if __name__ == "__main__":
    main()

