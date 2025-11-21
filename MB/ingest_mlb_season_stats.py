#!/usr/bin/env python3
"""Backfill MLB batting and pitching season stats into Supabase."""

from __future__ import annotations

import argparse
import os
from collections.abc import Iterable
from datetime import date, datetime, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

STATS_URL = "https://statsapi.mlb.com/api/v1/stats"
PEOPLE_URL = "https://statsapi.mlb.com/api/v1/people"

BATTING_TABLE = "mlb_batting_season_stats"
PITCHING_TABLE = "mlb_pitching_season_stats"
BATTING_POSTSEASON_TABLE = "mlb_batting_postseason_stats"
PITCHING_POSTSEASON_TABLE = "mlb_pitching_postseason_stats"
PLAYERS_TABLE = "mlb_players_hr"

BATTING_COLUMNS = {
    "age",
    "gamesPlayed",
    "groundOuts",
    "airOuts",
    "runs",
    "doubles",
    "triples",
    "homeRuns",
    "strikeOuts",
    "baseOnBalls",
    "intentionalWalks",
    "hits",
    "hitByPitch",
    "avg",
    "atBats",
    "obp",
    "slg",
    "ops",
    "caughtStealing",
    "stolenBases",
    "stolenBasePercentage",
    "caughtStealingPercentage",
    "groundIntoDoublePlay",
    "numberOfPitches",
    "plateAppearances",
    "totalBases",
    "rbi",
    "leftOnBase",
    "sacBunts",
    "sacFlies",
    "babip",
    "groundOutsToAirouts",
    "catchersInterference",
    "atBatsPerHomeRun",
}

PITCHING_COLUMNS = {
    "age",
    "gamesPlayed",
    "gamesStarted",
    "groundOuts",
    "airOuts",
    "runs",
    "doubles",
    "triples",
    "homeRuns",
    "strikeOuts",
    "baseOnBalls",
    "intentionalWalks",
    "hits",
    "hitByPitch",
    "avg",
    "atBats",
    "obp",
    "slg",
    "ops",
    "caughtStealing",
    "stolenBases",
    "stolenBasePercentage",
    "caughtStealingPercentage",
    "groundIntoDoublePlay",
    "numberOfPitches",
    "era",
    "inningsPitched",
    "wins",
    "losses",
    "saves",
    "saveOpportunities",
    "holds",
    "blownSaves",
    "earnedRuns",
    "whip",
    "battersFaced",
    "outs",
    "gamesPitched",
    "completeGames",
    "shutouts",
    "strikes",
    "strikePercentage",
    "hitBatsmen",
    "balks",
    "wildPitches",
    "pickoffs",
    "totalBases",
    "groundOutsToAirouts",
    "winPercentage",
    "pitchesPerInning",
    "gamesFinished",
    "strikeoutWalkRatio",
    "strikeoutsPer9Inn",
    "walksPer9Inn",
    "hitsPer9Inn",
    "runsScoredPer9",
    "homeRunsPer9",
    "inheritedRunners",
    "inheritedRunnersScored",
    "catchersInterference",
    "sacBunts",
    "sacFlies",
}

NULL_STRINGS = {
    "",
    "-",
    "--",
    "---",
    ".---",
    "-.--",
    "-.---",
    "N/A",
    "NA",
    "null",
    "None",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Backfill MLB season batting/pitching stats.")
    parser.add_argument("--start-season", type=int, default=2023)
    parser.add_argument("--end-season", type=int, default=date.today().year)
    parser.add_argument(
        "--table-set",
        choices=["regular", "postseason"],
        default="regular",
        help="Target table set to write (regular or postseason).",
    )
    parser.add_argument(
        "--game-types",
        default="",
        help="Comma-separated game types override. Defaults: regular=R, postseason=P.",
    )
    parser.add_argument(
        "--player-pool",
        default="ALL",
        help="MLB stats API playerPool (default: ALL)",
    )
    parser.add_argument(
        "--sync-missing-players",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="If true, auto-upsert missing players into mlb_players_hr before stats writes.",
    )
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
        raise RuntimeError(
            "Missing Supabase credentials. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY."
        )
    return url.rstrip("/"), key


def build_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=5,
        backoff_factor=0.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def clean_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        # MLB payload placeholders for unavailable numeric values.
        if text and set(text) <= {"-", "."}:
            return None
        if text in NULL_STRINGS:
            return None
        return text
    return value


def as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def fetch_players_hr_ids(session: requests.Session, supabase_url: str, supabase_key: str) -> set[int]:
    endpoint = f"{supabase_url}/rest/v1/{PLAYERS_TABLE}"
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
    }

    ids: set[int] = set()
    limit = 1000
    offset = 0
    while True:
        params = {
            "select": "mlb_player_id",
            "mlb_player_id": "not.is.null",
            "limit": str(limit),
            "offset": str(offset),
        }
        response = session.get(endpoint, params=params, headers=headers, timeout=90)
        response.raise_for_status()
        rows = response.json()
        if not isinstance(rows, list):
            raise RuntimeError("Unexpected players response from Supabase")
        for row in rows:
            value = as_int(row.get("mlb_player_id"))
            if value is not None:
                ids.add(value)
        if len(rows) < limit:
            break
        offset += limit
    return ids


def fetch_mlb_team_ids(session: requests.Session, supabase_url: str, supabase_key: str) -> set[int]:
    endpoint = f"{supabase_url}/rest/v1/mlb_teams"
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
    }
    response = session.get(endpoint, params={"select": "team_id"}, headers=headers, timeout=90)
    response.raise_for_status()
    rows = response.json()
    if not isinstance(rows, list):
        raise RuntimeError("Unexpected mlb_teams response from Supabase")
    return {as_int(row.get("team_id")) for row in rows if as_int(row.get("team_id")) is not None}


def fetch_season_group_splits(
    session: requests.Session,
    season: int,
    group: str,
    game_types: str,
    player_pool: str,
) -> list[dict[str, Any]]:
    params = {
        "stats": "season",
        "group": group,
        "season": season,
        "sportIds": 1,
        "gameType": game_types,
        "playerPool": player_pool,
        "limit": 20000,
    }
    response = session.get(STATS_URL, params=params, timeout=120)
    response.raise_for_status()
    payload = response.json()
    stats = payload.get("stats", [])
    if not stats:
        return []
    splits = stats[0].get("splits", [])
    return splits if isinstance(splits, list) else []


def split_to_row(
    split: dict[str, Any],
    season: int,
    allowed_stat_columns: set[str],
) -> tuple[int | None, dict[str, Any]]:
    player = split.get("player") or {}
    player_id = as_int(player.get("id"))
    stat = split.get("stat") or {}

    row: dict[str, Any] = {
        "person_id": player_id,
        "season": season,
    }
    for key, value in stat.items():
        if key in allowed_stat_columns:
            row[key] = clean_value(value)
    return player_id, row


def rows_from_splits(
    splits: list[dict[str, Any]],
    season: int,
    allowed_columns: set[str],
    players_hr_ids: set[int],
) -> tuple[list[dict[str, Any]], set[int]]:
    rows: list[dict[str, Any]] = []
    missing_ids: set[int] = set()

    for split in splits:
        player_id, row = split_to_row(split, season, allowed_columns)
        if player_id is None:
            continue
        if player_id not in players_hr_ids:
            missing_ids.add(player_id)
            continue
        rows.append(row)

    return dedupe_rows(rows), missing_ids


def dedupe_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_key: dict[tuple[int, int], dict[str, Any]] = {}
    for row in rows:
        person_id = as_int(row.get("person_id"))
        season = as_int(row.get("season"))
        if person_id is None or season is None:
            continue
        by_key[(person_id, season)] = row
    return list(by_key.values())


def batched(rows: list[dict[str, Any]], batch_size: int) -> Iterable[list[dict[str, Any]]]:
    for idx in range(0, len(rows), batch_size):
        yield rows[idx : idx + batch_size]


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
    params = {"on_conflict": "person_id,season"}

    total_batches = (len(rows) + batch_size - 1) // batch_size
    for batch_index, batch in enumerate(batched(rows, batch_size), start=1):
        response = session.post(endpoint, params=params, headers=headers, json=batch, timeout=120)
        if response.status_code >= 300:
            raise RuntimeError(
                f"Upsert failed for {table_name} batch {batch_index}/{total_batches} "
                f"({response.status_code}): {response.text[:800]}"
            )
        print(f"  {table_name} batch {batch_index}/{total_batches} upserted ({len(batch)} rows)")


def fetch_people_by_ids(
    session: requests.Session,
    player_ids: list[int],
) -> list[dict[str, Any]]:
    if not player_ids:
        return []
    params = {"personIds": ",".join(str(pid) for pid in player_ids)}
    response = session.get(PEOPLE_URL, params=params, timeout=120)
    response.raise_for_status()
    payload = response.json()
    people = payload.get("people", [])
    return people if isinstance(people, list) else []


def build_players_hr_rows(
    people: list[dict[str, Any]],
    valid_team_ids: set[int],
) -> list[dict[str, Any]]:
    now_iso = datetime.now(timezone.utc).isoformat()
    rows: list[dict[str, Any]] = []

    for person in people:
        player_id = as_int(person.get("id"))
        if player_id is None:
            continue

        full_name = clean_value(person.get("fullName"))
        first_name = clean_value(person.get("firstName"))
        last_name = clean_value(person.get("lastName"))
        if not full_name:
            full_name = " ".join(
                [part for part in [str(first_name or ""), str(last_name or "")] if part.strip()]
            ).strip()
        if not full_name:
            full_name = f"Unknown Player {player_id}"

        primary_position = person.get("primaryPosition") or {}
        pitch_hand = person.get("pitchHand") or {}
        bat_side = person.get("batSide") or {}
        status = person.get("status") or {}
        current_team = person.get("currentTeam") or {}
        team_id = as_int(current_team.get("id"))
        if team_id not in valid_team_ids:
            team_id = None

        row = {
            "mlb_player_id": player_id,
            "name": full_name,
            "first_name": first_name,
            "last_name": last_name,
            "team_id": team_id,
            "position": clean_value(primary_position.get("abbreviation")),
            "pos_abbr": clean_value(primary_position.get("abbreviation")),
            "pos_code": clean_value(primary_position.get("code")),
            "pos_name": clean_value(primary_position.get("name")),
            "pos_type": clean_value(primary_position.get("type")),
            "throw_hand": clean_value(pitch_hand.get("code")),
            "bat_hand": clean_value(bat_side.get("code")),
            "jersey_number": as_int(person.get("primaryNumber")),
            "birthdate": clean_value(person.get("birthDate")),
            "rookie_debut_date": clean_value(person.get("mlbDebutDate")),
            "status": clean_value(status.get("description")),
            "status_code": clean_value(status.get("code")),
            "person_link": clean_value(person.get("link")),
            "updated_at": now_iso,
        }
        rows.append(row)

    # Keep only one row per MLB player ID.
    deduped: dict[int, dict[str, Any]] = {}
    for row in rows:
        player_id = as_int(row.get("mlb_player_id"))
        if player_id is not None:
            deduped[player_id] = row
    return list(deduped.values())


def upsert_players_hr(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    rows: list[dict[str, Any]],
    batch_size: int,
) -> None:
    endpoint = f"{supabase_url}/rest/v1/{PLAYERS_TABLE}"
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    params = {"on_conflict": "mlb_player_id"}

    total_batches = (len(rows) + batch_size - 1) // batch_size
    for batch_index, batch in enumerate(batched(rows, batch_size), start=1):
        response = session.post(endpoint, params=params, headers=headers, json=batch, timeout=120)
        if response.status_code >= 300:
            raise RuntimeError(
                f"Upsert failed for {PLAYERS_TABLE} batch {batch_index}/{total_batches} "
                f"({response.status_code}): {response.text[:800]}"
            )
        print(f"  {PLAYERS_TABLE} batch {batch_index}/{total_batches} upserted ({len(batch)} rows)")


def main() -> None:
    args = parse_args()
    if args.start_season > args.end_season:
        raise ValueError("--start-season cannot be greater than --end-season")

    if args.table_set == "postseason":
        batting_table = BATTING_POSTSEASON_TABLE
        pitching_table = PITCHING_POSTSEASON_TABLE
        default_game_types = "P"
    else:
        batting_table = BATTING_TABLE
        pitching_table = PITCHING_TABLE
        default_game_types = "R"

    raw_game_types = args.game_types if args.game_types.strip() else default_game_types
    game_types = ",".join([token.strip().upper() for token in raw_game_types.split(",") if token.strip()])
    if not game_types:
        raise ValueError("--game-types must include at least one game type")

    session = build_session()
    supabase_url, supabase_key = supabase_creds()
    players_hr_ids = fetch_players_hr_ids(session, supabase_url, supabase_key)
    mlb_team_ids = fetch_mlb_team_ids(session, supabase_url, supabase_key)
    print(f"Loaded mlb_players_hr IDs: {len(players_hr_ids)}")
    print(f"Loaded mlb_teams IDs: {len(mlb_team_ids)}")

    total_batting = 0
    total_pitching = 0
    total_synced_players = 0

    for season in range(args.start_season, args.end_season + 1):
        print(f"\nSeason {season} ({game_types})")

        batting_splits = fetch_season_group_splits(
            session=session,
            season=season,
            group="hitting",
            game_types=game_types,
            player_pool=args.player_pool,
        )
        pitching_splits = fetch_season_group_splits(
            session=session,
            season=season,
            group="pitching",
            game_types=game_types,
            player_pool=args.player_pool,
        )

        batting_rows, batting_missing_ids = rows_from_splits(
            batting_splits, season, BATTING_COLUMNS, players_hr_ids
        )
        pitching_rows, pitching_missing_ids = rows_from_splits(
            pitching_splits, season, PITCHING_COLUMNS, players_hr_ids
        )

        missing_ids = batting_missing_ids | pitching_missing_ids

        if missing_ids and args.sync_missing_players:
            print(f"  syncing missing players into {PLAYERS_TABLE}: {len(missing_ids)} IDs")
            missing_list = sorted(missing_ids)
            synced_rows: list[dict[str, Any]] = []
            for idx in range(0, len(missing_list), 100):
                chunk = missing_list[idx : idx + 100]
                people = fetch_people_by_ids(session, chunk)
                synced_rows.extend(build_players_hr_rows(people, mlb_team_ids))
            synced_rows = dedupe_rows(
                [{"person_id": row["mlb_player_id"], "season": 0, **row} for row in synced_rows]
            )
            synced_rows = [{k: v for k, v in row.items() if k not in {"person_id", "season"}} for row in synced_rows]

            if synced_rows:
                if args.dry_run:
                    print(f"  dry-run: would upsert {len(synced_rows)} missing players")
                else:
                    upsert_players_hr(
                        session=session,
                        supabase_url=supabase_url,
                        supabase_key=supabase_key,
                        rows=synced_rows,
                        batch_size=max(1, args.batch_size),
                    )
                synced_ids = {as_int(row.get("mlb_player_id")) for row in synced_rows}
                players_hr_ids.update({sid for sid in synced_ids if sid is not None})
                total_synced_players += len([sid for sid in synced_ids if sid is not None])

                # Rebuild rows now that missing players were synced.
                batting_rows, batting_missing_ids = rows_from_splits(
                    batting_splits, season, BATTING_COLUMNS, players_hr_ids
                )
                pitching_rows, pitching_missing_ids = rows_from_splits(
                    pitching_splits, season, PITCHING_COLUMNS, players_hr_ids
                )
                missing_ids = batting_missing_ids | pitching_missing_ids

        print(
            f"  batting: raw={len(batting_splits)}, upsertable={len(batting_rows)}, "
            f"missing_players={len(batting_missing_ids)}"
        )
        print(
            f"  pitching: raw={len(pitching_splits)}, upsertable={len(pitching_rows)}, "
            f"missing_players={len(pitching_missing_ids)}"
        )

        total_batting += len(batting_rows)
        total_pitching += len(pitching_rows)

        if args.dry_run:
            continue

        if batting_rows:
            upsert_rows(
                session=session,
                supabase_url=supabase_url,
                supabase_key=supabase_key,
                table_name=batting_table,
                rows=batting_rows,
                batch_size=max(1, args.batch_size),
            )
        if pitching_rows:
            upsert_rows(
                session=session,
                supabase_url=supabase_url,
                supabase_key=supabase_key,
                table_name=pitching_table,
                rows=pitching_rows,
                batch_size=max(1, args.batch_size),
            )

    print(f"\nSeason stats ingest complete ({args.table_set}).")
    print(f"Target batting table: {batting_table}")
    print(f"Target pitching table: {pitching_table}")
    print(f"Total batting rows processed: {total_batting}")
    print(f"Total pitching rows processed: {total_pitching}")
    print(f"Total synced missing players: {total_synced_players}")
    if args.dry_run:
        print("Dry run complete. No database writes performed.")


if __name__ == "__main__":
    main()
