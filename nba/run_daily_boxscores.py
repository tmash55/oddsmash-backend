import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from nba_box_score_traditional import export_traditional_boxscores_for_season


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch previous day's NBA box scores and player-out data."
    )
    parser.add_argument(
        "--schedule",
        default="nba_schedule_2024_25.csv",
        help="Path to schedule CSV (defaults to current season file).",
    )
    parser.add_argument(
        "--target-date",
        help="Target date (YYYY-MM-DD). Defaults to yesterday in UTC.",
    )
    parser.add_argument(
        "--out-dir",
        default="nba/daily_exports",
        help="Directory to store output CSVs.",
    )
    parser.add_argument(
        "--season",
        default="2024-25",
        help="Season identifier to pass through (default 2024-25).",
    )
    parser.add_argument(
        "--rate-limit",
        type=float,
        default=0.6,
        help="Seconds to sleep between API calls.",
    )
    return parser.parse_args()


def determine_target_date(target_date_arg: str | None) -> str:
    if target_date_arg:
        return target_date_arg
    utc_now = datetime.now(timezone.utc)
    target = utc_now.date() - timedelta(days=1)
    return target.isoformat()


def main() -> None:
    args = parse_args()
    target_date = determine_target_date(args.target_date)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    box_csv = out_dir / f"traditional_{target_date}.csv"
    players_out_csv = out_dir / f"traditional_players_out_{target_date}.csv"

    print(f"Exporting box scores for {target_date} → {box_csv}")
    export_traditional_boxscores_for_season(
        schedule_csv=args.schedule,
        out_path=str(box_csv),
        players_out_path=str(players_out_csv),
        season=args.season,
        start_date=target_date,
        end_date=target_date,
        rate_limit_seconds=args.rate_limit,
    )


if __name__ == "__main__":
    main()

