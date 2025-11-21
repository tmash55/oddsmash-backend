#!/usr/bin/env python3
"""Ingest MLB per-game batting and pitching logs from game boxscores."""

from __future__ import annotations

import argparse
import os
from collections.abc import Iterable
from datetime import date, datetime, timedelta, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BOX_URL = "https://statsapi.mlb.com/api/v1/game/{game_id}/boxscore"
PLAYERS_URL = "https://statsapi.mlb.com/api/v1/people"
PLAYERS_TABLE = "mlb_players_hr"
BATTING_TABLE = "mlb_batting_game_logs"
PITCHING_TABLE = "mlb_pitching_game_logs"

NULL_STRINGS = {"", "-", "--", "---", ".---", "-.--", "-.---", "N/A", "NA", "null", "None"}

BATTING_MAP = {
    "summary": "summary",
    "note": "note",
    "gamesPlayed": "games_played",
    "atBats": "at_bats",
    "atBatsPerHomeRun": "at_bats_per_home_run",
    "baseOnBalls": "base_on_balls",
    "catchersInterference": "catchers_interference",
    "caughtStealing": "caught_stealing",
    "doubles": "doubles",
    "flyOuts": "fly_outs",
    "groundIntoDoublePlay": "ground_into_double_play",
    "groundIntoTriplePlay": "ground_into_triple_play",
    "groundOuts": "ground_outs",
    "hitByPitch": "hit_by_pitch",
    "hits": "hits",
    "homeRuns": "home_runs",
    "intentionalWalks": "intentional_walks",
    "leftOnBase": "left_on_base",
    "lineOuts": "line_outs",
    "pickoffs": "pickoffs",
    "plateAppearances": "plate_appearances",
    "popOuts": "pop_outs",
    "airOuts": "air_outs",
    "rbi": "rbi",
    "runs": "runs",
    "sacBunts": "sac_bunts",
    "sacFlies": "sac_flies",
    "stolenBasePercentage": "stolen_base_percentage",
    "stolenBases": "stolen_bases",
    "strikeOuts": "strike_outs",
    "totalBases": "total_bases",
    "triples": "triples",
}

PITCHING_MAP = {
    "summary": "summary",
    "note": "note",
    "airOuts": "air_outs",
    "atBats": "at_bats",
    "balks": "balks",
    "balls": "balls",
    "baseOnBalls": "base_on_balls",
    "battersFaced": "batters_faced",
    "blownSaves": "blown_saves",
    "catchersInterference": "catchers_interference",
    "caughtStealing": "caught_stealing",
    "completeGames": "complete_games",
    "doubles": "doubles",
    "earnedRuns": "earned_runs",
    "flyOuts": "fly_outs",
    "gamesFinished": "games_finished",
    "gamesPitched": "games_pitched",
    "gamesPlayed": "games_played",
    "gamesStarted": "games_started",
    "groundOuts": "ground_outs",
    "hitBatsmen": "hit_batsmen",
    "hitByPitch": "hit_by_pitch",
    "hits": "hits",
    "holds": "holds",
    "homeRuns": "home_runs",
    "homeRunsPer9": "home_runs_per_9",
    "inheritedRunners": "inherited_runners",
    "inheritedRunnersScored": "inherited_runners_scored",
    "inningsPitched": "innings_pitched",
    "intentionalWalks": "intentional_walks",
    "lineOuts": "line_outs",
    "losses": "losses",
    "numberOfPitches": "number_of_pitches",
    "outs": "outs",
    "passedBall": "passed_ball",
    "pickoffs": "pickoffs",
    "pitchesThrown": "pitches_thrown",
    "popOuts": "pop_outs",
    "rbi": "rbi",
    "runs": "runs",
    "runsScoredPer9": "runs_scored_per_9",
    "sacBunts": "sac_bunts",
    "sacFlies": "sac_flies",
    "saveOpportunities": "save_opportunities",
    "saves": "saves",
    "shutouts": "shutouts",
    "stolenBasePercentage": "stolen_base_percentage",
    "stolenBases": "stolen_bases",
    "strikeOuts": "strike_outs",
    "strikePercentage": "strike_percentage",
    "strikes": "strikes",
    "triples": "triples",
    "wildPitches": "wild_pitches",
    "wins": "wins",
}

NUMERIC_COLUMNS = {
    "at_bats_per_home_run",
    "stolen_base_percentage",
    "home_runs_per_9",
    "runs_scored_per_9",
    "strike_percentage",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ingest MLB batting/pitching game logs from boxscores.")
    parser.add_argument("--mode", choices=["backfill", "daily"], default="backfill")
    parser.add_argument("--start-season", type=int, default=2023)
    parser.add_argument("--end-season", type=int, default=date.today().year)
    parser.add_argument("--date", default="", help="Daily mode date YYYY-MM-DD (default yesterday).")
    parser.add_argument("--lookback-days", type=int, default=2)
    parser.add_argument("--lookahead-days", type=int, default=1)
    parser.add_argument(
        "--game-types",
        default="R,W,D,L,F",
        help="Comma-separated game types from mlb_games (default R,W,D,L,F).",
    )
    parser.add_argument(
        "--status-codes",
        default="F,FR,FO,FG",
        help="Comma-separated status codes to include (default final/completed statuses).",
    )
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--max-games", type=int, default=0, help="Optional cap for testing.")
    parser.add_argument(
        "--sync-missing-players",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Auto-sync missing players into mlb_players_hr before log upserts.",
    )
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
        return int(value)
    except (TypeError, ValueError):
        return None


def clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text in NULL_STRINGS:
        return None
    return text


def as_numeric(value: Any) -> float | None:
    text = clean_text(value)
    if text is None:
        return None
    if text and set(text) <= {"-", "."}:
        return None
    if text.startswith("."):
        text = "0" + text
    if text.startswith("-."):
        text = text.replace("-.", "-0.", 1)
    try:
        return float(text)
    except ValueError:
        return None


def fetch_paginated_rows(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    table_name: str,
    base_params: dict[str, str],
    page_size: int = 1000,
) -> list[dict[str, Any]]:
    endpoint = f"{supabase_url}/rest/v1/{table_name}"
    headers = {"apikey": supabase_key, "Authorization": f"Bearer {supabase_key}"}

    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        params = dict(base_params)
        params["limit"] = str(page_size)
        params["offset"] = str(offset)
        response = session.get(endpoint, params=params, headers=headers, timeout=120)
        response.raise_for_status()
        batch = response.json()
        if not isinstance(batch, list):
            raise RuntimeError(f"Unexpected response from {table_name}")
        rows.extend(batch)
        if len(batch) < page_size:
            break
        offset += page_size
    return rows


def fetch_players_hr_ids(session: requests.Session, supabase_url: str, supabase_key: str) -> set[int]:
    rows = fetch_paginated_rows(
        session,
        supabase_url,
        supabase_key,
        PLAYERS_TABLE,
        {"select": "mlb_player_id", "mlb_player_id": "not.is.null"},
    )
    return {as_int(r.get("mlb_player_id")) for r in rows if as_int(r.get("mlb_player_id")) is not None}


def fetch_mlb_team_ids(session: requests.Session, supabase_url: str, supabase_key: str) -> set[int]:
    rows = fetch_paginated_rows(
        session,
        supabase_url,
        supabase_key,
        "mlb_teams",
        {"select": "team_id"},
    )
    return {as_int(r.get("team_id")) for r in rows if as_int(r.get("team_id")) is not None}


def fetch_games(
    session: requests.Session,
    supabase_url: str,
    supabase_key: str,
    args: argparse.Namespace,
) -> list[dict[str, Any]]:
    game_types = [x.strip().upper() for x in args.game_types.split(",") if x.strip()]
    status_codes = [x.strip().upper() for x in args.status_codes.split(",") if x.strip()]
    if not game_types:
        raise ValueError("--game-types must include at least one value")
    if not status_codes:
        raise ValueError("--status-codes must include at least one value")

    params = {
        "select": "game_id,season,game_type,official_date,home_id,away_id,status_code",
        "order": "official_date.asc,game_id.asc",
        "game_type": f"in.({','.join(game_types)})",
        "status_code": f"in.({','.join(status_codes)})",
    }

    if args.mode == "daily":
        base_day = datetime.strptime(args.date, "%Y-%m-%d").date() if args.date else (date.today() - timedelta(days=1))
        start_day = base_day - timedelta(days=max(0, args.lookback_days))
        end_day = base_day + timedelta(days=max(0, args.lookahead_days))
        # Supabase uses separate operators for same field via duplicated params.
        # Build these in URL call by using and= expression.
        params["and"] = f"(official_date.gte.{start_day.isoformat()},official_date.lte.{end_day.isoformat()})"
    else:
        if args.start_season > args.end_season:
            raise ValueError("--start-season cannot be greater than --end-season")
        params["and"] = f"(season.gte.{args.start_season},season.lte.{args.end_season})"

    games = fetch_paginated_rows(session, supabase_url, supabase_key, "mlb_games", params)
    if args.max_games and args.max_games > 0:
        games = games[: args.max_games]
    return games


def fetch_boxscore(session: requests.Session, game_id: int) -> dict[str, Any]:
    response = session.get(BOX_URL.format(game_id=game_id), timeout=120)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError(f"Unexpected boxscore payload for game_id={game_id}")
    return payload


def map_stats(stats: dict[str, Any], mapping: dict[str, str]) -> dict[str, Any]:
    mapped: dict[str, Any] = {}
    for source_key, dest_key in mapping.items():
        value = stats.get(source_key)
        if dest_key in NUMERIC_COLUMNS:
            mapped[dest_key] = as_numeric(value)
        elif dest_key in {"innings_pitched", "summary", "note"}:
            mapped[dest_key] = clean_text(value)
        else:
            mapped[dest_key] = as_int(value)
    return mapped


def extract_game_rows(
    game: dict[str, Any],
    boxscore: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], set[int]]:
    game_id = as_int(game.get("game_id"))
    season = as_int(game.get("season"))
    game_type = clean_text(game.get("game_type"))
    official_date = clean_text(game.get("official_date"))
    home_id = as_int(game.get("home_id"))
    away_id = as_int(game.get("away_id"))
    if game_id is None or home_id is None or away_id is None:
        return [], [], set()

    batting_rows: list[dict[str, Any]] = []
    pitching_rows: list[dict[str, Any]] = []
    player_ids: set[int] = set()

    for side in ("home", "away"):
        team_blob = (boxscore.get("teams", {}) or {}).get(side, {}) or {}
        players = team_blob.get("players", {}) or {}
        is_home = side == "home"
        team_id = home_id if is_home else away_id
        opponent_team_id = away_id if is_home else home_id

        for player_blob in players.values():
            person = player_blob.get("person") or {}
            player_id = as_int(person.get("id"))
            if player_id is None:
                continue
            player_ids.add(player_id)
            position_abbr = clean_text((player_blob.get("position") or {}).get("abbreviation"))
            stats = player_blob.get("stats") or {}

            batting = stats.get("batting") or {}
            if batting:
                base = {
                    "game_id": game_id,
                    "player_id": player_id,
                    "team_id": team_id,
                    "opponent_team_id": opponent_team_id,
                    "season": season,
                    "game_type": game_type,
                    "official_date": official_date,
                    "is_home": is_home,
                    "position_abbr": position_abbr,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
                base.update(map_stats(batting, BATTING_MAP))
                batting_rows.append(base)

            pitching = stats.get("pitching") or {}
            if pitching:
                base = {
                    "game_id": game_id,
                    "player_id": player_id,
                    "team_id": team_id,
                    "opponent_team_id": opponent_team_id,
                    "season": season,
                    "game_type": game_type,
                    "official_date": official_date,
                    "is_home": is_home,
                    "position_abbr": position_abbr,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
                base.update(map_stats(pitching, PITCHING_MAP))
                pitching_rows.append(base)

    return batting_rows, pitching_rows, player_ids


def dedupe_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_key: dict[tuple[int, int], dict[str, Any]] = {}
    for row in rows:
        gid = as_int(row.get("game_id"))
        pid = as_int(row.get("player_id"))
        if gid is None or pid is None:
            continue
        by_key[(gid, pid)] = row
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
    params = {"on_conflict": "game_id,player_id"}
    total = (len(rows) + batch_size - 1) // batch_size
    for i, batch in enumerate(batched(rows, batch_size), start=1):
        response = session.post(endpoint, params=params, headers=headers, json=batch, timeout=120)
        if response.status_code >= 300:
            raise RuntimeError(
                f"Upsert failed {table_name} batch {i}/{total} ({response.status_code}): {response.text[:800]}"
            )
        print(f"  {table_name} batch {i}/{total} upserted ({len(batch)} rows)")


def fetch_people_by_ids(session: requests.Session, player_ids: list[int]) -> list[dict[str, Any]]:
    if not player_ids:
        return []
    response = session.get(
        PLAYERS_URL,
        params={"personIds": ",".join(str(pid) for pid in player_ids)},
        timeout=120,
    )
    response.raise_for_status()
    payload = response.json()
    people = payload.get("people", [])
    return people if isinstance(people, list) else []


def build_players_rows(people: list[dict[str, Any]], valid_team_ids: set[int]) -> list[dict[str, Any]]:
    now_iso = datetime.now(timezone.utc).isoformat()
    rows: list[dict[str, Any]] = []
    for person in people:
        player_id = as_int(person.get("id"))
        if player_id is None:
            continue
        first_name = clean_text(person.get("firstName"))
        last_name = clean_text(person.get("lastName"))
        full_name = clean_text(person.get("fullName")) or " ".join(
            [x for x in [first_name or "", last_name or ""] if x.strip()]
        ).strip()
        if not full_name:
            full_name = f"Unknown Player {player_id}"

        current_team = person.get("currentTeam") or {}
        team_id = as_int(current_team.get("id"))
        if team_id not in valid_team_ids:
            team_id = None

        primary_position = person.get("primaryPosition") or {}
        pitch_hand = person.get("pitchHand") or {}
        bat_side = person.get("batSide") or {}
        status = person.get("status") or {}

        rows.append(
            {
                "mlb_player_id": player_id,
                "name": full_name,
                "first_name": first_name,
                "last_name": last_name,
                "team_id": team_id,
                "position": clean_text(primary_position.get("abbreviation")),
                "pos_abbr": clean_text(primary_position.get("abbreviation")),
                "pos_code": clean_text(primary_position.get("code")),
                "pos_name": clean_text(primary_position.get("name")),
                "pos_type": clean_text(primary_position.get("type")),
                "throw_hand": clean_text(pitch_hand.get("code")),
                "bat_hand": clean_text(bat_side.get("code")),
                "jersey_number": as_int(person.get("primaryNumber")),
                "birthdate": clean_text(person.get("birthDate")),
                "rookie_debut_date": clean_text(person.get("mlbDebutDate")),
                "status": clean_text(status.get("description")),
                "status_code": clean_text(status.get("code")),
                "person_link": clean_text(person.get("link")),
                "updated_at": now_iso,
            }
        )

    deduped: dict[int, dict[str, Any]] = {}
    for row in rows:
        pid = as_int(row.get("mlb_player_id"))
        if pid is not None:
            deduped[pid] = row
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
    total = (len(rows) + batch_size - 1) // batch_size
    for i, batch in enumerate(batched(rows, batch_size), start=1):
        response = session.post(endpoint, params=params, headers=headers, json=batch, timeout=120)
        if response.status_code >= 300:
            raise RuntimeError(
                f"Upsert failed {PLAYERS_TABLE} batch {i}/{total} ({response.status_code}): {response.text[:800]}"
            )
        print(f"  {PLAYERS_TABLE} batch {i}/{total} upserted ({len(batch)} rows)")


def main() -> None:
    args = parse_args()
    session = build_session()
    supabase_url, supabase_key = supabase_creds()

    players_hr_ids = fetch_players_hr_ids(session, supabase_url, supabase_key)
    team_ids = fetch_mlb_team_ids(session, supabase_url, supabase_key)
    games = fetch_games(session, supabase_url, supabase_key, args)

    print(f"Loaded players_hr IDs: {len(players_hr_ids)}")
    print(f"Loaded mlb team IDs: {len(team_ids)}")
    print(f"Games to process: {len(games)}")

    batting_rows: list[dict[str, Any]] = []
    pitching_rows: list[dict[str, Any]] = []
    seen_player_ids: set[int] = set()

    for idx, game in enumerate(games, start=1):
        game_id = as_int(game.get("game_id"))
        if game_id is None:
            continue
        boxscore = fetch_boxscore(session, game_id)
        b_rows, p_rows, pids = extract_game_rows(game, boxscore)
        batting_rows.extend(b_rows)
        pitching_rows.extend(p_rows)
        seen_player_ids.update(pids)
        if idx % 100 == 0 or idx == len(games):
            print(
                f"  parsed {idx}/{len(games)} games | batting_rows={len(batting_rows)} "
                f"| pitching_rows={len(pitching_rows)}"
            )

    batting_rows = dedupe_rows(batting_rows)
    pitching_rows = dedupe_rows(pitching_rows)
    missing_ids = {pid for pid in seen_player_ids if pid not in players_hr_ids}

    print(f"Unique batting rows: {len(batting_rows)}")
    print(f"Unique pitching rows: {len(pitching_rows)}")
    print(f"Missing players for FK: {len(missing_ids)}")

    if missing_ids and args.sync_missing_players:
        missing_list = sorted(missing_ids)
        sync_rows: list[dict[str, Any]] = []
        for i in range(0, len(missing_list), 100):
            people = fetch_people_by_ids(session, missing_list[i : i + 100])
            sync_rows.extend(build_players_rows(people, team_ids))
        if sync_rows:
            if args.dry_run:
                print(f"Dry run: would upsert {len(sync_rows)} missing players")
            else:
                upsert_players_hr(session, supabase_url, supabase_key, sync_rows, max(1, args.batch_size))
            players_hr_ids.update({as_int(r.get("mlb_player_id")) for r in sync_rows if as_int(r.get("mlb_player_id"))})

    # Final FK-safe filter.
    batting_rows = [r for r in batting_rows if as_int(r.get("player_id")) in players_hr_ids]
    pitching_rows = [r for r in pitching_rows if as_int(r.get("player_id")) in players_hr_ids]

    if args.dry_run:
        print("Dry run complete. No database writes performed.")
        return

    if batting_rows:
        upsert_rows(session, supabase_url, supabase_key, BATTING_TABLE, batting_rows, max(1, args.batch_size))
    if pitching_rows:
        upsert_rows(session, supabase_url, supabase_key, PITCHING_TABLE, pitching_rows, max(1, args.batch_size))
    print("Boxscore game-log ingest complete.")


if __name__ == "__main__":
    main()
