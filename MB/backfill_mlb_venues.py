#!/usr/bin/env python3
"""Backfill canonical MLB venues into Supabase table public.mlb_venues."""

from __future__ import annotations

import argparse
import csv
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import requests

from mlb_venues_common import fetch_venues, flatten_venues


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Backfill MLB venues to Supabase.")
    parser.add_argument(
        "--hydrate",
        default="location,fieldInfo,timezone",
        help="MLB hydrate argument (default: location,fieldInfo,timezone)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=200,
        help="Upsert batch size (default: 200)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch/transform only; do not write to Supabase",
    )
    parser.add_argument(
        "--csv-out",
        default="",
        help="Optional CSV output path for transformed rows",
    )
    return parser.parse_args()


def get_supabase_creds() -> tuple[str, str]:
    url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
    key = (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        or os.getenv("SUPABASE_KEY")
        or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
    )
    if not url or not key:
        raise RuntimeError(
            "Missing Supabase credentials. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY."
        )
    return url.rstrip("/"), key


def batched(items: list[dict[str, object]], size: int) -> Iterable[list[dict[str, object]]]:
    for index in range(0, len(items), size):
        yield items[index : index + size]


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def upsert_batch(
    supabase_url: str,
    supabase_key: str,
    rows: list[dict[str, object]],
) -> None:
    endpoint = f"{supabase_url}/rest/v1/mlb_venues"
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    params = {"on_conflict": "venue_id"}
    response = requests.post(endpoint, params=params, json=rows, headers=headers, timeout=90)
    if response.status_code >= 300:
        raise RuntimeError(
            f"Supabase upsert failed ({response.status_code}): {response.text[:800]}"
        )


def main() -> None:
    args = parse_args()
    venues = fetch_venues(hydrate=args.hydrate)
    rows = flatten_venues(venues)
    now_utc = datetime.now(timezone.utc).isoformat()
    for row in rows:
        row["updated_at"] = now_utc

    print(f"Fetched raw venues: {len(venues)}")
    print(f"Prepared canonical rows: {len(rows)}")

    if args.csv_out:
        output_path = Path(args.csv_out).expanduser().resolve()
        write_csv(output_path, rows)
        print(f"Wrote transformed CSV: {output_path}")

    if args.dry_run:
        print("Dry run complete. No database writes performed.")
        return

    supabase_url, supabase_key = get_supabase_creds()
    batch_size = max(1, args.batch_size)
    total_batches = (len(rows) + batch_size - 1) // batch_size
    for batch_num, batch in enumerate(batched(rows, batch_size), start=1):
        upsert_batch(supabase_url, supabase_key, batch)
        print(f"Upserted batch {batch_num}/{total_batches} ({len(batch)} rows)")

    print("Venue backfill completed successfully.")


if __name__ == "__main__":
    main()
