#!/usr/bin/env python3
"""Starter MLB backfill script for 2023-current."""

from __future__ import annotations

import argparse
from datetime import date

import statsapi


def parse_args() -> argparse.Namespace:
    current_year = date.today().year
    parser = argparse.ArgumentParser(
        description="Backfill MLB data from a start season through the current season."
    )
    parser.add_argument("--start-season", type=int, default=2023)
    parser.add_argument("--end-season", type=int, default=current_year)
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if args.start_season > args.end_season:
        raise ValueError("--start-season cannot be greater than --end-season")

    print("statsapi import OK")
    print(f"Backfill window: {args.start_season} to {args.end_season}")
    print("Next step: implement per-season player/team stat ingestion and DB upserts.")
    _ = statsapi


if __name__ == "__main__":
    main()
