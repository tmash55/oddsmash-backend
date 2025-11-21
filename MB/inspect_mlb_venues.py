#!/usr/bin/env python3
"""Inspect MLB venue payload fields and optionally export canonical rows to CSV."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from mlb_venues_common import collect_field_inventory, fetch_venues, flatten_venues


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Inspect MLB venue fields from StatsAPI.")
    parser.add_argument(
        "--hydrate",
        default="location,fieldInfo,timezone",
        help="MLB hydrate argument (default: location,fieldInfo,timezone)",
    )
    parser.add_argument(
        "--csv-out",
        default="",
        help="Optional CSV output path for canonical venue rows",
    )
    parser.add_argument(
        "--sample-count",
        type=int,
        default=3,
        help="Number of canonical sample rows to print",
    )
    return parser.parse_args()


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    if not rows:
        raise RuntimeError("No rows to write")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    args = parse_args()
    venues = fetch_venues(hydrate=args.hydrate)
    rows = flatten_venues(venues)
    counts, types = collect_field_inventory(venues)

    print(f"Fetched {len(venues)} raw venues")
    print(f"Canonical rows: {len(rows)}")

    top_level = sorted([field for field in counts.keys() if "." not in field])
    nested = sorted([field for field in counts.keys() if field.count(".") == 1])

    print("\nTop-level fields:")
    for field in top_level:
        print(f"- {field}: count={counts[field]}, types={sorted(types[field])}")

    print("\nNested fields:")
    for field in nested:
        print(f"- {field}: count={counts[field]}, types={sorted(types[field])}")

    sample_count = max(0, min(args.sample_count, len(rows)))
    if sample_count:
        print("\nCanonical sample rows:")
        for row in rows[:sample_count]:
            print(row)

    if args.csv_out:
        output_path = Path(args.csv_out).expanduser().resolve()
        write_csv(output_path, rows)
        print(f"\nWrote canonical venue CSV: {output_path}")


if __name__ == "__main__":
    main()
