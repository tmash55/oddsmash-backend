#!/usr/bin/env python3
"""
NBA Games Daily Ingestor - Fetch and upsert game schedule/status to nba_games_hr table.

Fetches game data from NBA Schedule API and intelligently upserts to Supabase.
Only updates rows where data has actually changed (compares before upserting).

Uses ScheduleLeagueV2Int which provides complete season schedule with final scores,
attendance, and all metadata. Much more efficient than fetching day-by-day.

Typically runs daily to update:
- Final scores for completed games
- Game status changes
- Attendance numbers
- Any corrections/updates

Usage:
    # Fetch entire current season, update changed games only
    python nba_games_daily_ingestor.py

    # Fetch specific season
    python nba_games_daily_ingestor.py --season 2024-25

    # Filter by date range (after fetching full season)
    python nba_games_daily_ingestor.py --start-date 2025-11-20 --end-date 2025-11-23

    # Force update all games (ignore change detection)
    python nba_games_daily_ingestor.py --force-update
"""

import argparse
import os
import sys
import random
import time
from datetime import datetime, date, timezone
from typing import Dict, Any, List, Optional

import pandas as pd
import requests
from dotenv import load_dotenv
from loguru import logger
from nba_api.stats.endpoints.scheduleleaguev2int import ScheduleLeagueV2Int
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import ReadTimeout
from supabase import Client, create_client

# ============================================================================
# Configuration
# ============================================================================

# Load environment
load_dotenv("/opt/oddsmash/.env", override=False)

# Logging
logger.add(
    "/opt/oddsmash/logs/nba_games_daily.log",
    rotation="10 MB",
    retention="7 days",
    level="INFO",
)

# ============================================================================
# Supabase client (lazy + env-agnostic)
# ============================================================================

_SB_CLIENT: Optional[Client] = None


def _supabase_creds() -> tuple[str, str]:
    """Get Supabase credentials from environment."""
    url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
    key = (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        or os.getenv("SUPABASE_KEY")
        or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
    )
    if not url or not key:
        raise RuntimeError(
            "Supabase creds missing. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY "
            "in /opt/oddsmash/.env (NEXT_PUBLIC_* fallbacks allowed for dev)."
        )
    if key == os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY") and not (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY")
    ):
        logger.warning(
            "Using ANON key for Supabase writes; prefer SUPABASE_SERVICE_ROLE_KEY."
        )
    return url, key


def supabase_client() -> Client:
    """Get or create Supabase client (lazy initialization)."""
    global _SB_CLIENT
    if _SB_CLIENT is None:
        url, key = _supabase_creds()
        _SB_CLIENT = create_client(url, key)
        logger.info(f"Supabase client initialized: {url}")
    return _SB_CLIENT


# ============================================================================
# NBA API Fetching
# ============================================================================

def detect_back_to_backs(games_df: pd.DataFrame) -> pd.DataFrame:
    """
    Add back_to_back_home and back_to_back_away columns.
    
    A team is on a back-to-back if they played the previous day (home or away).
    Edge case: Away on Monday, Home on Tuesday = still a back-to-back
    """
    # Sort by date to process chronologically
    games_df = games_df.sort_values("game_date").reset_index(drop=True)
    
    # Initialize columns
    games_df["back_to_back_home"] = False
    games_df["back_to_back_away"] = False
    
    # Build a dict of team game dates: {team_id: [date1, date2, ...]}
    team_game_dates = {}
    
    for idx, row in games_df.iterrows():
        game_date = row["game_date"]
        home_team = row["home_team_id"]
        away_team = row["away_team_id"]
        
        # Check if home team played yesterday
        if home_team in team_game_dates:
            last_game_date = team_game_dates[home_team][-1]
            # Calculate days difference
            if isinstance(game_date, date) and isinstance(last_game_date, date):
                days_diff = (game_date - last_game_date).days
            else:
                # Handle if they're datetime objects
                if hasattr(game_date, 'date'):
                    game_date = game_date.date()
                if hasattr(last_game_date, 'date'):
                    last_game_date = last_game_date.date()
                days_diff = (game_date - last_game_date).days
            
            if days_diff == 1:
                games_df.at[idx, "back_to_back_home"] = True
        
        # Check if away team played yesterday
        if away_team in team_game_dates:
            last_game_date = team_game_dates[away_team][-1]
            if isinstance(game_date, date) and isinstance(last_game_date, date):
                days_diff = (game_date - last_game_date).days
            else:
                if hasattr(game_date, 'date'):
                    game_date = game_date.date()
                if hasattr(last_game_date, 'date'):
                    last_game_date = last_game_date.date()
                days_diff = (game_date - last_game_date).days
            
            if days_diff == 1:
                games_df.at[idx, "back_to_back_away"] = True
        
        # Record this game for both teams
        if home_team not in team_game_dates:
            team_game_dates[home_team] = []
        team_game_dates[home_team].append(game_date)
        
        if away_team not in team_game_dates:
            team_game_dates[away_team] = []
        team_game_dates[away_team].append(game_date)
    
    return games_df


def fetch_season_schedule(
    season: str = "2025-26",
    league_id: str = "00",
    timeout: int = 45,
    max_retries: int = 4,
    backoff_seconds: float = 2.0,
    allow_cdn_fallback: bool = True,
) -> pd.DataFrame:
    """
    Fetch entire season schedule using ScheduleLeagueV2Int API.
    Returns DataFrame with all games for the season.
    """
    for attempt in range(1, max_retries + 1):
        try:
            logger.info(
                f"Fetching schedule for season {season} "
                f"(attempt {attempt}/{max_retries}, timeout={timeout}s)..."
            )
            schedule = ScheduleLeagueV2Int(
                season=season,
                league_id=league_id,
                timeout=timeout,
            )
            raw = schedule.season_games.get_data_frame()

            if raw.empty:
                logger.warning(f"No games found for season {season}")
                return pd.DataFrame()

            logger.info(f"Fetched {len(raw)} games from NBA Schedule API")
            return raw

        except (ReadTimeout, RequestsConnectionError) as exc:
            if attempt >= max_retries:
                if allow_cdn_fallback:
                    logger.warning(
                        f"NBA Stats API failed after {max_retries} attempts ({exc}). "
                        "Falling back to CDN schedule source."
                    )
                    return fetch_season_schedule_from_cdn(
                        season=season,
                        league_id=league_id,
                        timeout=timeout,
                    )
                logger.error(
                    f"Failed to fetch schedule after {max_retries} attempts: {exc}"
                )
                raise

            sleep_seconds = backoff_seconds * (2 ** (attempt - 1)) + random.uniform(0, 1.0)
            logger.warning(
                f"NBA API request failed ({type(exc).__name__}) on attempt {attempt}. "
                f"Retrying in {sleep_seconds:.1f}s..."
            )
            time.sleep(sleep_seconds)

        except Exception as exc:
            # nba_api can sometimes wrap ReadTimeout into a generic exception.
            message = str(exc).lower()
            timeout_like = "read timed out" in message or "max retries exceeded" in message
            if timeout_like and attempt < max_retries:
                sleep_seconds = backoff_seconds * (2 ** (attempt - 1)) + random.uniform(0, 1.0)
                logger.warning(
                    f"NBA API timeout-like failure on attempt {attempt}: {exc}. "
                    f"Retrying in {sleep_seconds:.1f}s..."
                )
                time.sleep(sleep_seconds)
                continue
            if timeout_like and allow_cdn_fallback:
                logger.warning(
                    f"NBA Stats API timeout-like failure after {attempt} attempts ({exc}). "
                    "Falling back to CDN schedule source."
                )
                return fetch_season_schedule_from_cdn(
                    season=season,
                    league_id=league_id,
                    timeout=timeout,
                )

            logger.error(f"Failed to fetch schedule for season {season}: {exc}")
            raise

    return pd.DataFrame()


def fetch_season_schedule_from_cdn(
    season: str = "2025-26",
    league_id: str = "00",
    timeout: int = 45,
) -> pd.DataFrame:
    """
    Fallback fetch from CDN static schedule JSON.
    Normalizes shape to match ScheduleLeagueV2Int columns used by transform_to_db_schema.
    """
    if league_id != "00":
        raise RuntimeError("CDN fallback currently supports NBA LeagueID=00 only.")

    url = "https://cdn.nba.com/static/json/staticData/scheduleLeagueV2_1.json"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/140.0.0.0 Safari/537.36"
        ),
        "Referer": "https://www.nba.com/",
        "Origin": "https://www.nba.com",
        "Accept": "application/json, text/plain, */*",
    }

    logger.info(f"Fetching schedule from CDN fallback: {url}")
    response = requests.get(url, headers=headers, timeout=timeout)
    response.raise_for_status()
    payload = response.json()

    league_schedule = payload.get("leagueSchedule") or {}
    schedule_season = str(league_schedule.get("seasonYear") or "")
    if schedule_season and schedule_season != season:
        raise RuntimeError(
            f"CDN fallback returned season {schedule_season}, requested {season}. "
            "Fallback supports current live season only."
        )

    game_dates = league_schedule.get("gameDates") or []
    rows: List[Dict[str, Any]] = []

    for day_bucket in game_dates:
        game_date = day_bucket.get("gameDate")
        for game in day_bucket.get("games", []):
            home_team = game.get("homeTeam") or {}
            away_team = game.get("awayTeam") or {}
            broadcasters = game.get("broadcasters") or {}
            natl_tv = broadcasters.get("nationalTvBroadcasters") or []
            natl_tv_first = natl_tv[0] if natl_tv else {}

            rows.append({
                "gameId": game.get("gameId"),
                "seasonYear": schedule_season or season,
                "gameDate": game_date,
                "day": game.get("day"),
                "monthNum": game.get("monthNum"),
                "weekNumber": game.get("weekNumber"),
                "weekName": game.get("weekName"),
                "seriesText": game.get("seriesText"),
                "homeTeam_teamId": home_team.get("teamId"),
                "homeTeam_teamName": home_team.get("teamName"),
                "homeTeam_teamCity": home_team.get("teamCity"),
                "homeTeam_teamTricode": home_team.get("teamTricode"),
                "awayTeam_teamId": away_team.get("teamId"),
                "awayTeam_teamName": away_team.get("teamName"),
                "awayTeam_teamCity": away_team.get("teamCity"),
                "awayTeam_teamTricode": away_team.get("teamTricode"),
                "homeTeam_score": home_team.get("score"),
                "awayTeam_score": away_team.get("score"),
                "gameStatusText": game.get("gameStatusText"),
                "arenaName": game.get("arenaName"),
                "arenaCity": game.get("arenaCity"),
                "arenaState": game.get("arenaState"),
                "isNeutral": game.get("isNeutral"),
                "gameLabel": game.get("gameLabel"),
                "nationalTvBroadcasters_0_broadcasterDisplay": natl_tv_first.get("broadcasterDisplay"),
                "nationalTvBroadcasters_0_broadcasterScope": natl_tv_first.get("broadcasterScope"),
            })

    raw = pd.DataFrame(rows)
    if raw.empty:
        logger.warning(f"No games found in CDN schedule for season {season}")
        return raw

    expected_cols = [
        "gameId",
        "seasonYear",
        "gameDate",
        "day",
        "monthNum",
        "weekNumber",
        "weekName",
        "seriesText",
        "homeTeam_teamId",
        "homeTeam_teamName",
        "homeTeam_teamCity",
        "homeTeam_teamTricode",
        "awayTeam_teamId",
        "awayTeam_teamName",
        "awayTeam_teamCity",
        "awayTeam_teamTricode",
        "homeTeam_score",
        "awayTeam_score",
        "gameStatusText",
        "arenaName",
        "arenaCity",
        "arenaState",
        "isNeutral",
        "gameLabel",
        "nationalTvBroadcasters_0_broadcasterDisplay",
        "nationalTvBroadcasters_0_broadcasterScope",
    ]
    for col in expected_cols:
        if col not in raw.columns:
            raw[col] = None

    logger.info(f"Fetched {len(raw)} games from NBA CDN schedule fallback")
    return raw[expected_cols]


def transform_to_db_schema(raw: pd.DataFrame) -> List[Dict[str, Any]]:
    """
    Transform raw NBA API schedule data to nba_games_hr schema.
    Matches the exact schema from fetch_nba_schedule_simple.py
    """
    if raw.empty:
        return []
    
    # Handle broadcaster columns safely
    natl_display = (
        raw["nationalTvBroadcasters_0_broadcasterDisplay"]
        if "nationalTvBroadcasters_0_broadcasterDisplay" in raw.columns
        else pd.Series([None] * len(raw))
    )
    natl_scope = (
        raw["nationalTvBroadcasters_0_broadcasterScope"].fillna("")
        if "nationalTvBroadcasters_0_broadcasterScope" in raw.columns
        else pd.Series([""] * len(raw))
    )

    # Derived fields
    overtime = raw["gameStatusText"].fillna("").str.contains("Final/OT", case=False)
    
    neutral_site = (
        raw["isNeutral"].fillna(False)
        | raw["seriesText"].fillna("").str.contains("Neutral", case=False)
    )
    
    # Keep exact season_type from API, default to "Regular Season" if empty/null
    season_type = raw["gameLabel"].fillna("").replace("", "Regular Season")

    # Build DataFrame matching nba_games_hr schema (same as fetch_nba_schedule_simple.py)
    df = pd.DataFrame({
        # Core identifiers / season info
        "game_id": raw["gameId"].astype(str).str.zfill(10),
        "season": raw["seasonYear"],
        "season_type": season_type,
        
        # Date + week info
        "game_date": pd.to_datetime(raw["gameDate"]).dt.date,
        "day": raw["day"],
        "month_num": raw["monthNum"],
        "week_number": raw["weekNumber"],
        "week_name": raw["weekName"],
        "series_text": raw["seriesText"],
        
        # Teams (with full details)
        "home_team_id": raw["homeTeam_teamId"].astype(int),
        "home_team_name": raw["homeTeam_teamName"],
        "home_team_city": raw["homeTeam_teamCity"],
        "home_team_tricode": raw["homeTeam_teamTricode"],
        "away_team_id": raw["awayTeam_teamId"].astype(int),
        "away_team_name": raw["awayTeam_teamName"],
        "away_team_city": raw["awayTeam_teamCity"],
        "away_team_tricode": raw["awayTeam_teamTricode"],
        
        # Scores / status
        "home_team_score": pd.to_numeric(raw["homeTeam_score"], errors="coerce").fillna(0).astype(int),
        "away_team_score": pd.to_numeric(raw["awayTeam_score"], errors="coerce").fillna(0).astype(int),
        "overtime": overtime,
        "game_status": raw["gameStatusText"],
        
        # Venue
        "venue_name": raw["arenaName"],
        "venue_city": raw["arenaCity"],
        "venue_state": raw["arenaState"],
        
        # National TV / primetime
        "national_broadcast": natl_display,
        "is_primetime": natl_scope.str.lower().eq("natl"),
        
        # Neutral site
        "neutral_site": neutral_site,
    })
    
    # Detect back-to-backs (must be done before converting to dicts)
    logger.info("Detecting back-to-back games...")
    df = detect_back_to_backs(df)
    
    # Convert to list of dicts for database insert
    records = df.to_dict(orient="records")
    
    # Clean up date objects and boolean values
    for record in records:
        if isinstance(record.get("game_date"), date):
            record["game_date"] = record["game_date"].isoformat()
        
        # Convert numpy booleans to Python booleans
        for bool_field in ["overtime", "is_primetime", "neutral_site", "back_to_back_home", "back_to_back_away"]:
            if bool_field in record:
                record[bool_field] = bool(record[bool_field])
    
    return records


# ============================================================================
# Database Operations
# ============================================================================

def get_existing_games(client: Client, game_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    """Fetch existing games from database, return as dict keyed by game_id."""
    if not game_ids:
        return {}
    
    try:
        response = client.table("nba_games_hr").select("*").in_("game_id", game_ids).execute()
        existing = {row["game_id"]: row for row in response.data}
        logger.info(f"Found {len(existing)} existing games in database")
        return existing
    except Exception as exc:
        logger.error(f"Failed to fetch existing games: {exc}")
        return {}


def records_differ(new_record: Dict[str, Any], existing_record: Dict[str, Any]) -> bool:
    """
    Compare two game records to see if any meaningful data changed.
    Focus on fields that update as games progress (scores, status, overtime).
    """
    # Fields to compare (exclude static fields and DB metadata)
    compare_fields = [
        "home_team_score",
        "away_team_score",
        "overtime",
        "game_status",
        "week_name",  # Can change if schedule adjusts
        "series_text",  # Can change for playoffs
        "back_to_back_home",  # Can change as schedule updates
        "back_to_back_away",  # Can change as schedule updates
    ]
    
    for field in compare_fields:
        new_val = new_record.get(field)
        existing_val = existing_record.get(field)
        
        # Handle None vs 0 for numeric fields
        if field in ["home_team_score", "away_team_score"]:
            new_val = new_val or 0
            existing_val = existing_val or 0
        
        # Handle boolean fields
        if field in ["overtime", "back_to_back_home", "back_to_back_away"]:
            new_val = bool(new_val)
            existing_val = bool(existing_val)
        
        if new_val != existing_val:
            logger.debug(f"Game {new_record['game_id']}: {field} changed from {existing_val} to {new_val}")
            return True
    
    return False


def upsert_games(
    client: Client,
    games: List[Dict[str, Any]],
    force_update: bool = False,
    chunk_size: int = 100,
) -> Dict[str, int]:
    """
    Intelligently upsert games - only update if data changed.
    
    Returns dict with counts: {'inserted': X, 'updated': Y, 'skipped': Z}
    """
    if not games:
        logger.info("No games to upsert")
        return {"inserted": 0, "updated": 0, "skipped": 0}
    
    stats = {"inserted": 0, "updated": 0, "skipped": 0}
    
    # Fetch existing games
    game_ids = [g["game_id"] for g in games]
    existing_games = get_existing_games(client, game_ids)
    
    # Separate into new vs updates
    to_upsert = []
    
    for game in games:
        game_id = game["game_id"]
        
        if game_id not in existing_games:
            # New game
            to_upsert.append(game)
            stats["inserted"] += 1
            logger.debug(f"New game: {game_id}")
        else:
            # Existing game - check if changed
            if force_update or records_differ(game, existing_games[game_id]):
                to_upsert.append(game)
                stats["updated"] += 1
                logger.debug(f"Game changed: {game_id}")
            else:
                stats["skipped"] += 1
                logger.debug(f"Game unchanged: {game_id}")
    
    # Batch upsert
    if to_upsert:
        logger.info(f"Upserting {len(to_upsert)} games ({stats['inserted']} new, {stats['updated']} updated)")
        
        for i in range(0, len(to_upsert), chunk_size):
            chunk = to_upsert[i:i + chunk_size]
            try:
                client.table("nba_games_hr").upsert(chunk, on_conflict="game_id").execute()
                logger.debug(f"Upserted chunk {i//chunk_size + 1} ({len(chunk)} games)")
            except Exception as exc:
                logger.error(f"Failed to upsert chunk: {exc}")
                raise
    else:
        logger.info("No games need updating (all unchanged)")
    
    return stats


def fetch_known_team_ids(client: Client) -> set[int]:
    """Fetch all known team IDs from nba_teams."""
    try:
        response = client.table("nba_teams").select("team_id").execute()
        return {int(row["team_id"]) for row in response.data if row.get("team_id") is not None}
    except Exception as exc:
        logger.error(f"Failed to fetch nba_teams: {exc}")
        return set()


def collect_team_details(games: List[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """Collect team details keyed by team_id from game records."""
    details: Dict[int, Dict[str, Any]] = {}
    for game in games:
        for side in ("home", "away"):
            team_id = game.get(f"{side}_team_id")
            if team_id is None:
                continue
            if team_id not in details:
                details[team_id] = {
                    "team_id": team_id,
                    "team_name": game.get(f"{side}_team_name"),
                    "team_city": game.get(f"{side}_team_city"),
                    "team_tricode": game.get(f"{side}_team_tricode"),
                }
    return details


def filter_unknown_team_games(
    games: List[Dict[str, Any]],
    known_team_ids: set[int],
    skip_unknown_teams: bool,
) -> List[Dict[str, Any]]:
    """Optionally filter out games with unknown teams; otherwise raise with details."""
    if not games or not known_team_ids:
        return games

    team_details = collect_team_details(games)
    unknown_ids = sorted(set(team_details.keys()) - known_team_ids)

    if not unknown_ids:
        return games

    logger.error("Unknown team IDs found in schedule (not present in nba_teams):")
    for team_id in unknown_ids:
        info = team_details.get(team_id, {})
        name = info.get("team_name") or "Unknown"
        city = info.get("team_city") or ""
        tricode = info.get("team_tricode") or ""
        logger.error(f"  team_id={team_id} | {city} {name} | {tricode}")

    if skip_unknown_teams:
        filtered = [
            g for g in games
            if g.get("home_team_id") in known_team_ids and g.get("away_team_id") in known_team_ids
        ]
        logger.warning(
            f"Skipping {len(games) - len(filtered)} games with unknown teams "
            f"(remaining: {len(filtered)})"
        )
        return filtered

    raise RuntimeError(
        "nba_teams is missing one or more team IDs referenced by the schedule. "
        "Add the missing teams or rerun with --skip-unknown-teams to skip those games."
    )


# ============================================================================
# Main Ingestion Logic
# ============================================================================

def infer_season_from_date(target_date: date) -> str:
    """Infer NBA season label from date (e.g., 2025-11-23 -> 2025-26)."""
    year = target_date.year
    month = target_date.month
    
    # NBA season typically runs Oct-Jun
    # Games in Oct-Dec are start of season (year -> year+1)
    # Games in Jan-Jun are end of season (year-1 -> year)
    if month >= 10:  # Oct, Nov, Dec
        return f"{year}-{str(year + 1)[-2:]}"
    else:  # Jan-Jun
        return f"{year - 1}-{str(year)[-2:]}"


def ingest_games(
    season: str,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    force_update: bool = False,
    skip_unknown_teams: bool = False,
    nba_timeout: int = 45,
    nba_max_retries: int = 4,
    nba_backoff_seconds: float = 2.0,
    allow_cdn_fallback: bool = True,
) -> Dict[str, int]:
    """
    Main ingestion function.
    
    Fetches entire season schedule from NBA API, optionally filters by date,
    then intelligently upserts to database.
    
    Returns stats dict with insert/update/skip counts.
    """
    client = supabase_client()
    
    # Fetch entire season schedule (single API call)
    raw_schedule = fetch_season_schedule(
        season=season,
        timeout=nba_timeout,
        max_retries=nba_max_retries,
        backoff_seconds=nba_backoff_seconds,
        allow_cdn_fallback=allow_cdn_fallback,
    )
    
    if raw_schedule.empty:
        logger.warning(f"No games found for season {season}")
        return {"inserted": 0, "updated": 0, "skipped": 0}
    
    # Transform to database schema
    all_games = transform_to_db_schema(raw_schedule)
    logger.info(f"Transformed {len(all_games)} games to database schema")
    
    # Filter by date range if provided
    if start_date or end_date:
        filtered_games = []
        for game in all_games:
            game_date_str = game.get("game_date")
            if game_date_str:
                game_date = datetime.strptime(game_date_str, "%Y-%m-%d").date()
                
                if start_date and game_date < start_date:
                    continue
                if end_date and game_date > end_date:
                    continue
                
                filtered_games.append(game)
        
        logger.info(f"Filtered to {len(filtered_games)} games in date range {start_date} to {end_date}")
        all_games = filtered_games
    
    if not all_games:
        logger.warning("No games match the date filter")
        return {"inserted": 0, "updated": 0, "skipped": 0}
    
    # Validate team IDs against nba_teams before upsert
    known_team_ids = fetch_known_team_ids(client)
    all_games = filter_unknown_team_games(
        all_games,
        known_team_ids=known_team_ids,
        skip_unknown_teams=skip_unknown_teams,
    )

    if not all_games:
        logger.warning("No games left after filtering unknown teams")
        return {"inserted": 0, "updated": 0, "skipped": 0}

    # Upsert to database (with smart diffing)
    stats = upsert_games(client, all_games, force_update=force_update)
    
    return stats


# ============================================================================
# CLI
# ============================================================================

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch and upsert NBA games to nba_games_hr table.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Fetch entire current season, update only changed games
  python nba_games_daily_ingestor.py

  # Fetch specific season
  python nba_games_daily_ingestor.py --season 2024-25

  # Filter to recent games only (still fetches full season, filters locally)
  python nba_games_daily_ingestor.py --start-date 2025-11-20 --end-date 2025-11-23

  # Force update all games (ignore change detection)
  python nba_games_daily_ingestor.py --force-update

Note: Uses NBA Schedule API which fetches the entire season in one call.
Date filters are applied after fetching. Very efficient!
        """
    )
    
    parser.add_argument(
        "--season",
        type=str,
        help="Season label (e.g., 2025-26). Auto-detected from current date if omitted.",
    )
    parser.add_argument(
        "--start-date",
        type=str,
        help="Filter to games on/after this date (YYYY-MM-DD). Optional.",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        help="Filter to games on/before this date (YYYY-MM-DD). Optional.",
    )
    parser.add_argument(
        "--force-update",
        action="store_true",
        help="Force update all games even if unchanged.",
    )
    parser.add_argument(
        "--skip-unknown-teams",
        action="store_true",
        help="Skip games that reference team_ids missing from nba_teams.",
    )
    parser.add_argument(
        "--nba-timeout",
        type=int,
        default=int(os.getenv("NBA_API_TIMEOUT", "45")),
        help="NBA API read timeout in seconds (default: 45 or NBA_API_TIMEOUT env).",
    )
    parser.add_argument(
        "--nba-max-retries",
        type=int,
        default=int(os.getenv("NBA_API_MAX_RETRIES", "4")),
        help="NBA API fetch retry attempts on timeout/connection errors.",
    )
    parser.add_argument(
        "--nba-backoff-seconds",
        type=float,
        default=float(os.getenv("NBA_API_BACKOFF_SECONDS", "2.0")),
        help="Base backoff seconds between NBA API retries.",
    )
    parser.add_argument(
        "--disable-cdn-fallback",
        action="store_true",
        help="Disable fallback to CDN schedule source if stats.nba.com times out.",
    )
    
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    
    # Determine season (auto-detect from current date if not provided)
    if args.season:
        season = args.season
    else:
        season = infer_season_from_date(datetime.now(timezone.utc).date())
    
    # Parse date filters (optional)
    start_date = None
    end_date = None
    
    if args.start_date:
        start_date = datetime.strptime(args.start_date, "%Y-%m-%d").date()
    
    if args.end_date:
        end_date = datetime.strptime(args.end_date, "%Y-%m-%d").date()
    
    logger.info("=" * 60)
    logger.info("NBA Games Daily Ingestor (Schedule API)")
    logger.info(f"Season: {season}")
    if start_date or end_date:
        logger.info(f"Date Filter: {start_date or 'start'} to {end_date or 'end'}")
    else:
        logger.info("Date Filter: None (fetching entire season)")
    logger.info(f"Force Update: {args.force_update}")
    logger.info(f"Skip Unknown Teams: {args.skip_unknown_teams}")
    logger.info(
        f"NBA API: timeout={args.nba_timeout}s retries={args.nba_max_retries} "
        f"backoff={args.nba_backoff_seconds}s"
    )
    logger.info(f"CDN Fallback Enabled: {not args.disable_cdn_fallback}")
    logger.info("=" * 60)
    
    # Run ingestion
    stats = ingest_games(
        season=season,
        start_date=start_date,
        end_date=end_date,
        force_update=args.force_update,
        skip_unknown_teams=args.skip_unknown_teams,
        nba_timeout=args.nba_timeout,
        nba_max_retries=args.nba_max_retries,
        nba_backoff_seconds=args.nba_backoff_seconds,
        allow_cdn_fallback=not args.disable_cdn_fallback,
    )
    
    logger.info("=" * 60)
    logger.info("✅ Ingestion Complete")
    logger.info(f"   New games inserted: {stats['inserted']}")
    logger.info(f"   Existing games updated: {stats['updated']}")
    logger.info(f"   Unchanged games skipped: {stats['skipped']}")
    logger.info(f"   Total games processed: {sum(stats.values())}")
    logger.info("=" * 60)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        logger.exception(f"Ingestion failed: {exc}")
        sys.exit(1)
