#!/usr/bin/env python3
"""
Fetch NBA schedule data via nba_api (swar repo) and dump to CSV for HR ingestion.

Usage:
    python nba/nba_games_hr.py --season 2024-25 --season-type "Regular Season" \
        --start-date 2024-10-01 --end-date 2025-06-30 --output nba_games_schedule.csv
"""

import argparse
import csv
import json
import sys
import time
from datetime import datetime, date, timedelta
from typing import Dict, Any, List

from nba_api.live.nba.endpoints import scoreboard

SEASON_STAGE_MAP = {
    1: "preseason",
    2: "regular",
    3: "playoffs",
    4: "play-in",
}

CSV_COLUMNS = [
    "game_id",
    "season",
    "season_type",
    "game_date",
    "game_time_utc",
    "home_team_id",
    "away_team_id",
    "home_team_score",
    "away_team_score",
    "overtime",
    "venue_name",
    "attendance",
    "neutral_site",
    "game_status",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export NBA schedule to CSV")
    parser.add_argument("--season", default="2024-25", help="Season label, e.g. 2024-25")
    parser.add_argument(
        "--season-type",
        default="Regular Season",
        choices=["Preseason", "Regular Season", "Playoffs", "Play-In Tournament"],
        help="Season type label",
    )
    parser.add_argument(
        "--start-date",
        type=str,
        help="YYYY-MM-DD start date (defaults based on season)",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        help="YYYY-MM-DD end date (defaults based on season)",
    )
    parser.add_argument(
        "--output",
        default="nba_games_schedule.csv",
        help="CSV output path",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=0.6,
        help="Delay between API calls (seconds)",
    )
    parser.add_argument(
        "--dump-raw",
        action="store_true",
        help="Print raw scoreboard JSON for each date (debug)",
    )
    return parser.parse_args()


def infer_season_dates(season_label: str) -> Dict[str, date]:
    start_year = int(season_label.split("-")[0])
    end_year = start_year + 1
    start_date = date(start_year, 10, 1)
    end_date = date(end_year, 6, 30)
    return {"start": start_date, "end": end_date}


def daterange(start: date, end: date):
    cur = start
    while cur <= end:
        yield cur
        cur += timedelta(days=1)


def fetch_games_for_date(target_date: date) -> List[Dict[str, Any]]:
    iso_date = target_date.strftime("%Y-%m-%d")
    sb = scoreboard.ScoreBoard(gameDate=iso_date)
    return sb.games.get_dict()


def extract_row(game: Dict[str, Any], season: str, season_type: str) -> Dict[str, Any]:
    home_team = game.get("homeTeam", {})
    away_team = game.get("awayTeam", {})
    arena = game.get("arena", {})
    period = game.get("period", {}) or {}

    # Determine overtime (any period over 4)
    current_period = int(period.get("current", 0))
    overtime = current_period > 4

    return {
        "game_id": int(game["gameId"]),
        "season": season,
        "season_type": season_type.lower().replace(" ", "_"),
        "game_date": game.get("gameDateEst", "")[:10],
        "game_time_utc": game.get("gameTimeUTC"),
        "home_team_id": int(home_team.get("teamId")),
        "away_team_id": int(away_team.get("teamId")),
        "home_team_score": int(home_team.get("score") or 0),
        "away_team_score": int(away_team.get("score") or 0),
        "overtime": overtime,
        "venue_name": arena.get("arenaName"),
        "attendance": game.get("attendance"),
        "neutral_site": bool(game.get("isNeutralVenue", False)),
        "game_status": game.get("gameStatusText"),
    }


def main():
    args = parse_args()
    inferred = infer_season_dates(args.season)
    start_date = datetime.strptime(args.start_date, "%Y-%m-%d").date() if args.start_date else inferred["start"]
    end_date = datetime.strptime(args.end_date, "%Y-%m-%d").date() if args.end_date else inferred["end"]

    rows: List[Dict[str, Any]] = []

    for current_date in daterange(start_date, end_date):
        try:
            games = fetch_games_for_date(current_date)
        except Exception as exc:
            print(f"[WARN] Failed to fetch {current_date}: {exc}", file=sys.stderr)
            time.sleep(args.sleep)
            continue

        if not games:
            time.sleep(args.sleep)
            continue

        if args.dump_raw:
            print(f"=== {current_date} ===")
            print(json.dumps(games, indent=2))

        for game in games:
            try:
                row = extract_row(game, args.season, args.season_type)
                rows.append(row)
            except Exception as exc:
                print(f"[WARN] Skipping game due to parse error: {exc}", file=sys.stderr)

        time.sleep(args.sleep)

    if args.dump_raw:
        print("Dump complete.")

    if rows:
        with open(args.output, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        print(f"Wrote {len(rows)} games to {args.output}")
    else:
        print("No games found for given range.")


if __name__ == "__main__":
    main()

