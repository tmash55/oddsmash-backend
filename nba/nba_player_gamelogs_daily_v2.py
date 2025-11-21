import argparse
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple, Set

import pandas as pd
import requests
from dotenv import load_dotenv
from loguru import logger
from nba_api.stats.endpoints import BoxScoreTraditionalV3, BoxScorePlayerTrackV3, BoxScoreAdvancedV3, CommonPlayerInfo, CommonTeamRoster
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
    "/opt/oddsmash/logs/nba_daily_boxscores.log",
    rotation="10 MB",
    retention="7 days",
    level="INFO",
)

# NBA endpoint resilience defaults (override with env/CLI)
DEFAULT_NBA_TIMEOUT = int(os.getenv("NBA_API_TIMEOUT", "45"))
DEFAULT_NBA_RETRIES = int(os.getenv("NBA_API_MAX_RETRIES", "3"))
DEFAULT_NBA_BACKOFF_SECONDS = float(os.getenv("NBA_API_BACKOFF_SECONDS", "1.5"))
DEFAULT_CDN_FALLBACK_ENABLED = os.getenv("NBA_CDN_FALLBACK_ENABLED", "1").lower() not in {"0", "false", "no"}

# ============================================================================
# Supabase client (lazy + env-agnostic)
# ============================================================================

_SB_CLIENT: Optional[Client] = None


def _supabase_creds() -> tuple[str, str]:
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
    global _SB_CLIENT
    if _SB_CLIENT is None:
        url, key = _supabase_creds()
        _SB_CLIENT = create_client(url, key)
        logger.info(f"Supabase client initialized: {url}")
    return _SB_CLIENT


# ============================================================================
# NBA Box Score Fetching (Traditional)
# ============================================================================

BOX_COL_RENAMES: Dict[str, str] = {
    "teamId": "team_id",
    "personId": "player_id",
    "minutes": "minutes_raw",
    "fieldGoalsMade": "fgm",
    "fieldGoalsAttempted": "fga",
    "fieldGoalsPercentage": "fg_pct",
    "threePointersMade": "fg3m",
    "threePointersAttempted": "fg3a",
    "threePointersPercentage": "fg3_pct",
    "freeThrowsMade": "ftm",
    "freeThrowsAttempted": "fta",
    "freeThrowsPercentage": "ft_pct",
    "reboundsOffensive": "oreb",
    "reboundsDefensive": "dreb",
    "reboundsTotal": "reb",
    "assists": "ast",
    "steals": "stl",
    "blocks": "blk",
    "turnovers": "tov",
    "foulsPersonal": "fouls",
    "points": "pts",
    "plusMinusPoints": "plus_minus",
    "teamCity": "team_city",
    "teamName": "team_name",
    "teamTricode": "team_tricode",
    "teamSlug": "team_slug",
    "firstName": "first_name",
    "familyName": "last_name",
    "nameI": "name_i",
    "playerSlug": "player_slug",
    "position": "position",
    "comment": "comment",
    "jerseyNum": "jersey_number",
}

PLAYERS_OUT_COLUMNS = ["game_id", "player_id", "team_id", "reason"]

BOX_DB_COLUMNS = [
    "game_id",
    "player_id",
    "team_id",
    "opponent_team_id",
    "home_away",
    "minutes",
    "fgm",
    "fga",
    "fg_pct",
    "fg3m",
    "fg3a",
    "fg3_pct",
    "ftm",
    "fta",
    "ft_pct",
    "oreb",
    "dreb",
    "reb",
    "ast",
    "stl",
    "blk",
    "tov",
    "fouls",
    "pts",
    "plus_minus",
    "game_date",
    "season",
    "season_type",
    "fantasy_pts",
    "dd2",
    "td3",
    "potential_off_reb",
    "potential_def_reb",
    "potential_reb",
    "potential_assists",
    "passes",
    "pace",
    "estimated_pace",
    "pace_per_40",
    "possessions",
    "usage_pct",
    "estimated_usage_pct",
    "efg_pct",
    "ts_pct",
    "off_rating",
    "def_rating",
    "net_rating",
    "pie",
]

ISO_8601_MINUTES_RE = re.compile(r"^PT(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?$")


def is_timeout_like_error(exc: Exception) -> bool:
    """Identify network timeout/connectivity failures from nba_api/requests wrappers."""
    if isinstance(exc, (ReadTimeout, RequestsConnectionError)):
        return True
    msg = str(exc).lower()
    timeout_markers = [
        "read timed out",
        "max retries exceeded",
        "connection aborted",
        "connection reset",
        "operation timed out",
        "timed out",
    ]
    return any(marker in msg for marker in timeout_markers)


def retry_sleep_seconds(attempt: int, base_delay: float) -> float:
    return base_delay * (2 ** (attempt - 1))


def build_player_comment(player_obj: Dict[str, any]) -> Optional[str]:
    """
    Build comment value compatible with existing players_out extraction logic.
    """
    reason = player_obj.get("notPlayingReason")
    if reason:
        return str(reason)
    status = player_obj.get("status")
    played = str(player_obj.get("played", "")).strip()
    if status and status != "ACTIVE":
        return str(status)
    if played == "0":
        return "DNP"
    return None


def fetch_traditional_boxscore_from_cdn(game_id: str, timeout: int = DEFAULT_NBA_TIMEOUT) -> pd.DataFrame:
    """
    Fetch traditional player box score from NBA CDN live data.
    Returns a DataFrame aligned to BOX_COL_RENAMES input column names.
    """
    url = f"https://cdn.nba.com/static/json/liveData/boxscore/boxscore_{game_id}.json"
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

    response = requests.get(url, headers=headers, timeout=timeout)
    response.raise_for_status()
    payload = response.json()
    game = payload.get("game") or {}

    rows: List[Dict[str, any]] = []
    for side_key in ("homeTeam", "awayTeam"):
        team = game.get(side_key) or {}
        players = team.get("players") or []
        team_id = team.get("teamId")
        team_city = team.get("teamCity")
        team_name = team.get("teamName")
        team_tricode = team.get("teamTricode")

        for player in players:
            stats = player.get("statistics") or {}
            row = dict(stats)
            row["gameId"] = game.get("gameId", game_id)
            row["teamId"] = team_id
            row["personId"] = player.get("personId")
            row["teamCity"] = team_city
            row["teamName"] = team_name
            row["teamTricode"] = team_tricode
            row["teamSlug"] = None
            row["firstName"] = player.get("firstName")
            row["familyName"] = player.get("familyName")
            row["nameI"] = player.get("nameI")
            row["playerSlug"] = None
            row["position"] = player.get("position")
            row["jerseyNum"] = player.get("jerseyNum")
            row["comment"] = build_player_comment(player)
            rows.append(row)

    return pd.DataFrame(rows)


def load_schedule_from_db(
    client: Client,
    season: Optional[str] = "2025-26",
    season_type: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    game_status: Optional[str] = "Final",
) -> pd.DataFrame:
    """
    Load schedule from nba_games_hr table with filters.
    
    Args:
        client: Supabase client
        season: Season filter (e.g., "2025-26")
        season_type: Season type filter (e.g., "regular_season")
        start_date: Start date filter (YYYY-MM-DD)
        end_date: End date filter (YYYY-MM-DD)
        game_status: Game status filter (default "Final" for completed games only)
    
    Returns:
        DataFrame with game schedule matching filters
    """
    query = client.table("nba_games_hr").select("*")
    
    if season:
        query = query.eq("season", season)
    if season_type:
        query = query.eq("season_type", season_type)
    if start_date:
        query = query.gte("game_date", start_date)
    if end_date:
        query = query.lte("game_date", end_date)
    if game_status:
        query = query.like("game_status", f"{game_status}%")
    
    try:
        response = query.execute()
        games = response.data
        
        if not games:
            logger.warning(f"No games found for filters: season={season}, dates={start_date} to {end_date}, status={game_status}")
            return pd.DataFrame()
        
        df = pd.DataFrame(games)
        df["game_id"] = df["game_id"].astype(str).str.zfill(10)
        
        logger.info(f"Loaded {len(df)} games from nba_games_hr table")
        return df
        
    except Exception as exc:
        logger.error(f"Failed to load schedule from database: {exc}")
        raise


def get_team_active_roster(
    team_id: int,
    season: str = "2025-26",
    timeout: int = DEFAULT_NBA_TIMEOUT,
    retries: int = DEFAULT_NBA_RETRIES,
    backoff_seconds: float = DEFAULT_NBA_BACKOFF_SECONDS,
) -> Set[int]:
    """
    Fetch active roster for a team for the current season.
    
    Returns set of player IDs on the active roster.
    """
    for attempt in range(1, retries + 1):
        try:
            roster = CommonTeamRoster(team_id=team_id, season=season, timeout=timeout)
            df = roster.get_data_frames()[0]

            if df.empty:
                logger.warning(f"No roster found for team {team_id}")
                return set()

            player_ids = {int(pid) for pid in df["PLAYER_ID"].values if pd.notna(pid)}
            logger.debug(f"Team {team_id} has {len(player_ids)} players on roster")
            return player_ids

        except Exception as exc:
            if is_timeout_like_error(exc) and attempt < retries:
                sleep_seconds = retry_sleep_seconds(attempt, backoff_seconds)
                logger.warning(
                    f"Roster fetch timeout-like failure for team {team_id} "
                    f"(attempt {attempt}/{retries}): {exc}. Retrying in {sleep_seconds:.1f}s..."
                )
                time.sleep(sleep_seconds)
                continue
            logger.error(f"Failed to fetch roster for team {team_id}: {exc}")
            return set()

    return set()


def _extract_players_out(
    df: pd.DataFrame,
    game_id: str,
    schedule_df: Optional[pd.DataFrame] = None,
    season: str = "2025-26",
    nba_timeout: int = DEFAULT_NBA_TIMEOUT,
    nba_retries: int = DEFAULT_NBA_RETRIES,
    nba_backoff_seconds: float = DEFAULT_NBA_BACKOFF_SECONDS,
) -> pd.DataFrame:
    """
    Extract players who were out/inactive.
    
    This includes:
    1. Players listed in box score with a comment (DNP-Rest, DNP-Injury, etc.)
    2. Players on team rosters who didn't appear in the box score at all (healthy scratches, inactive)
    
    Args:
        df: Box score dataframe
        game_id: Game ID
        schedule_df: Optional schedule dataframe to get team IDs
        season: Season for roster lookup
    
    Returns:
        DataFrame with columns: game_id, player_id, team_id, reason
    """
    def norm(name: str) -> str:
        return re.sub(r"[^a-z0-9]", "", name.lower())

    players_out_list = []
    
    # Part 1: Extract players with comments (traditional method)
    col_map = {norm(col): col for col in df.columns}
    comment_col = col_map.get("comment")
    person_col = col_map.get("personid") or col_map.get("playerid") or col_map.get("person_id")
    team_col = col_map.get("teamid") or col_map.get("team_id")
    
    if comment_col and person_col and team_col:
        comments = df[comment_col].fillna("").astype(str).str.strip()
        mask = comments != ""
        if mask.any():
            subset = df.loc[mask, [person_col, team_col, comment_col]].copy()
            subset.rename(columns={
                person_col: "player_id",
                team_col: "team_id",
                comment_col: "reason",
            }, inplace=True)
            subset["game_id"] = game_id
            subset["reason"] = subset["reason"].astype(str).str.strip()
            players_out_list.append(subset[PLAYERS_OUT_COLUMNS])
    
    # Part 2: Find players on roster who didn't play (not in box score at all)
    if schedule_df is not None and not schedule_df.empty and person_col and team_col:
        try:
            # Get team IDs for this game
            game_row = schedule_df[schedule_df["game_id"] == game_id]
            if not game_row.empty:
                home_team_id = int(game_row.iloc[0]["home_team_id"])
                away_team_id = int(game_row.iloc[0]["away_team_id"])
                
                # Get players who actually played (person_col is already the actual column name)
                played_player_ids = {int(pid) for pid in df[person_col].values if pd.notna(pid)}
                
                logger.debug(f"Game {game_id}: {len(played_player_ids)} players appeared in box score")
                
                # Check both team rosters
                for team_id in [home_team_id, away_team_id]:
                    roster_ids = get_team_active_roster(
                        team_id,
                        season=season,
                        timeout=nba_timeout,
                        retries=nba_retries,
                        backoff_seconds=nba_backoff_seconds,
                    )
                    
                    # Find players on roster but not in box score
                    missing_players = roster_ids - played_player_ids
                    
                    if missing_players:
                        logger.info(f"Found {len(missing_players)} players on team {team_id} roster who didn't play")
                        
                        # Add these as "Inactive" players
                        for player_id in missing_players:
                            players_out_list.append(pd.DataFrame([{
                                "game_id": game_id,
                                "player_id": int(player_id),
                                "team_id": int(team_id),
                                "reason": "Inactive"
                            }]))
                    
                    time.sleep(0.6)  # Rate limiting for roster API calls
                    
        except Exception as exc:
            logger.warning(f"Could not check rosters for missing players: {exc}")
            import traceback
            logger.debug(traceback.format_exc())
    
    # Combine all sources
    if players_out_list:
        result = pd.concat(players_out_list, ignore_index=True)
        result = result[PLAYERS_OUT_COLUMNS].drop_duplicates(subset=["game_id", "player_id"])
        return result
    else:
        return pd.DataFrame(columns=PLAYERS_OUT_COLUMNS)


def parse_minutes(value: Optional[str]) -> Optional[float]:
    if not value or not isinstance(value, str):
        return None
    value = value.strip()
    if not value:
        return None
    # NBA CDN liveData format, e.g. "PT35M26.00S"
    iso_match = ISO_8601_MINUTES_RE.match(value)
    if iso_match:
        mins = int(iso_match.group(1) or 0)
        secs = float(iso_match.group(2) or 0.0)
        return round(mins + secs / 60.0, 2)
    if ":" not in value:
        try:
            return round(float(value), 2)
        except ValueError:
            return None
    mins, secs = value.split(":")
    try:
        total = int(mins) + int(secs) / 60.0
        return round(total, 2)
    except ValueError:
        return None


def determine_home_away(row: pd.Series, schedule_meta: pd.DataFrame) -> Optional[str]:
    try:
        game = schedule_meta.loc[row["game_id"]]
    except KeyError:
        return None
    team_id = row.get("team_id")
    if pd.isna(team_id):
        return None
    team_id = int(team_id)
    if team_id == game["home_team_id"]:
        return "H"
    if team_id == game["away_team_id"]:
        return "A"
    return None


def determine_opponent(row: pd.Series, schedule_meta: pd.DataFrame) -> Optional[int]:
    try:
        game = schedule_meta.loc[row["game_id"]]
    except KeyError:
        return None
    team_id = row.get("team_id")
    if pd.isna(team_id):
        return None
    team_id = int(team_id)
    if team_id == game["home_team_id"]:
        return int(game["away_team_id"])
    if team_id == game["away_team_id"]:
        return int(game["home_team_id"])
    return None


def is_double_double(row: pd.Series) -> bool:
    stats = [row.get("pts"), row.get("reb"), row.get("ast"), row.get("stl"), row.get("blk")]
    count = sum(1 for val in stats if pd.notna(val) and val >= 10)
    return count >= 2


def is_triple_double(row: pd.Series) -> bool:
    stats = [row.get("pts"), row.get("reb"), row.get("ast"), row.get("stl"), row.get("blk")]
    count = sum(1 for val in stats if pd.notna(val) and val >= 10)
    return count >= 3


def enrich_boxscores_with_schedule(df: pd.DataFrame, schedule_df: pd.DataFrame) -> pd.DataFrame:
    """Rename columns to DB schema, compute derived fields, merge schedule metadata."""
    df = df.rename(columns={k: v for k, v in BOX_COL_RENAMES.items() if k in df.columns})
    if "game_id" not in df.columns and "gameId" in df.columns:
        df["game_id"] = df["gameId"]
    if "gameId" in df.columns:
        df = df.drop(columns=["gameId"])
    df["game_id"] = df["game_id"].astype(str).str.zfill(10)
    df["team_id"] = pd.to_numeric(df.get("team_id"), errors="coerce").astype("Int64")
    df["player_id"] = pd.to_numeric(df.get("player_id"), errors="coerce").astype("Int64")
    df["minutes"] = df.get("minutes_raw", df.get("minutes")).apply(parse_minutes)
    df.drop(columns=[col for col in ["minutes_raw"] if col in df.columns], inplace=True)
    numeric_cols = [
        "fgm", "fga", "fg_pct",
        "fg3m", "fg3a", "fg3_pct",
        "ftm", "fta", "ft_pct",
        "oreb", "dreb", "reb",
        "ast", "stl", "blk", "tov", "fouls",
        "pts", "plus_minus",
        "potential_off_reb", "potential_def_reb", "potential_reb",
        "passes",
        "pace", "estimated_pace", "pace_per_40", "possessions",
        "usage_pct", "estimated_usage_pct",
        "efg_pct", "ts_pct",
        "off_rating", "def_rating", "net_rating",
        "pie",
    ]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    schedule_meta = schedule_df.set_index("game_id")
    df["home_away"] = df.apply(
        lambda row: determine_home_away(row, schedule_meta), axis=1
    )
    df["opponent_team_id"] = df.apply(
        lambda row: determine_opponent(row, schedule_meta), axis=1
    )
    df["game_date"] = df["game_id"].map(
        schedule_meta["game_date"].to_dict()
    )
    df["season"] = df["game_id"].map(schedule_meta["season"].to_dict())
    df["season_type"] = df["game_id"].map(schedule_meta["season_type"].to_dict())
    df["game_date"] = pd.to_datetime(df["game_date"]).dt.date

    df["dd2"] = df.apply(is_double_double, axis=1)
    df["td3"] = df.apply(is_triple_double, axis=1)
    df["fantasy_pts"] = None
    
    # Initialize tracking columns if they don't exist (in case tracking API failed)
    if "potential_off_reb" not in df.columns:
        df["potential_off_reb"] = None
    if "potential_def_reb" not in df.columns:
        df["potential_def_reb"] = None
    if "potential_reb" not in df.columns:
        df["potential_reb"] = None
    if "potential_assists" not in df.columns:
        df["potential_assists"] = None
    if "passes" not in df.columns:
        df["passes"] = None
    
    # Initialize advanced stat columns if they don't exist (in case advanced API failed)
    if "pace" not in df.columns:
        df["pace"] = None
    if "estimated_pace" not in df.columns:
        df["estimated_pace"] = None
    if "pace_per_40" not in df.columns:
        df["pace_per_40"] = None
    if "possessions" not in df.columns:
        df["possessions"] = None
    if "usage_pct" not in df.columns:
        df["usage_pct"] = None
    if "estimated_usage_pct" not in df.columns:
        df["estimated_usage_pct"] = None
    if "efg_pct" not in df.columns:
        df["efg_pct"] = None
    if "ts_pct" not in df.columns:
        df["ts_pct"] = None
    if "off_rating" not in df.columns:
        df["off_rating"] = None
    if "def_rating" not in df.columns:
        df["def_rating"] = None
    if "net_rating" not in df.columns:
        df["net_rating"] = None
    if "pie" not in df.columns:
        df["pie"] = None

    drop_cols = [
        "team_city", "team_name", "team_tricode", "team_slug",
        "first_name", "last_name", "name_i", "player_slug",
        "position", "comment", "jersey_number",
    ]
    df.drop(columns=[col for col in drop_cols if col in df.columns], inplace=True)

    desired_order = [
        "game_id",
        "player_id",
        "team_id",
        "opponent_team_id",
        "home_away",
        "minutes",
        "fgm", "fga", "fg_pct",
        "fg3m", "fg3a", "fg3_pct",
        "ftm", "fta", "ft_pct",
        "oreb", "dreb", "reb",
        "ast", "stl", "blk", "tov", "fouls",
        "pts", "plus_minus",
        "game_date",
        "season",
        "season_type",
        "fantasy_pts",
        "dd2",
        "td3",
        "potential_off_reb",
        "potential_def_reb",
        "potential_reb",
        "potential_assists",
        "passes",
        "pace",
        "estimated_pace",
        "pace_per_40",
        "possessions",
        "usage_pct",
        "estimated_usage_pct",
        "efg_pct",
        "ts_pct",
        "off_rating",
        "def_rating",
        "net_rating",
        "pie",
    ]
    existing_order = [col for col in desired_order if col in df.columns]
    remaining_cols = [col for col in df.columns if col not in existing_order]
    df = df[existing_order + remaining_cols]
    return df


def fetch_traditional_boxscore(game_id: str, schedule_df: Optional[pd.DataFrame] = None, season: str = "2025-26", retries: int = 3, delay: float = 1.0) -> Tuple[Optional[pd.DataFrame], pd.DataFrame]:
    """
    Fetch a single game's traditional box score with simple retries.
    
    Also checks team rosters to find players who were inactive (not listed in box score at all).
    Also fetches player tracking data for rebound chances and passes.
    """
    for attempt in range(1, retries + 1):
        try:
            # Fetch traditional box score
            box = BoxScoreTraditionalV3(game_id=game_id)
            df = box.get_data_frames()[0].copy()
            df["game_id"] = game_id
            
            # Fetch player tracking data
            try:
                tracking = BoxScorePlayerTrackV3(game_id=game_id)
                df_tracking = tracking.get_data_frames()[0].copy()
                
                # Find the person ID column in tracking data
                person_col = None
                for col in df_tracking.columns:
                    if col.lower() == "personid":
                        person_col = col
                        break
                
                if person_col:
                    # Rename tracking columns to match our database schema
                    tracking_cols_map = {
                        "reboundChancesOffensive": "potential_off_reb",
                        "reboundChancesDefensive": "potential_def_reb",
                        "reboundChancesTotal": "potential_reb",
                        "passes": "passes"
                    }
                    
                    # Find and rename columns that exist
                    rename_map = {}
                    for api_col, db_col in tracking_cols_map.items():
                        for col in df_tracking.columns:
                            if col.lower() == api_col.lower():
                                rename_map[col] = db_col
                                break
                    
                    if rename_map:
                        df_tracking = df_tracking.rename(columns=rename_map)
                        
                        # Merge tracking data into traditional box score
                        # Find person ID column in traditional box score
                        trad_person_col = None
                        for col in df.columns:
                            if col.lower() == "personid":
                                trad_person_col = col
                                break
                        
                        if trad_person_col:
                            merge_cols = [person_col] + list(rename_map.values())
                            df_tracking_subset = df_tracking[[col for col in merge_cols if col in df_tracking.columns]]
                            df = df.merge(
                                df_tracking_subset,
                                left_on=trad_person_col,
                                right_on=person_col,
                                how="left",
                                suffixes=("", "_tracking")
                            )
                            # Drop duplicate personId column from tracking if it exists
                            tracking_person_col = f"{person_col}_tracking"
                            if tracking_person_col in df.columns:
                                df = df.drop(columns=[tracking_person_col])
                            logger.debug(f"Merged {len(rename_map)} tracking columns for game {game_id}")
                        else:
                            logger.warning(f"Could not find person ID column in traditional box score for game {game_id}")
                    else:
                        logger.warning(f"No tracking columns found to merge for game {game_id}")
                else:
                    logger.warning(f"Could not find person ID column in tracking data for game {game_id}")
            except Exception as tracking_exc:
                logger.warning(f"Could not fetch player tracking data for game {game_id}: {tracking_exc}")
            
            # Fetch advanced stats
            try:
                advanced = BoxScoreAdvancedV3(game_id=game_id)
                df_advanced = advanced.get_data_frames()[0].copy()
                
                # Find the person ID column in advanced data
                person_col_adv = None
                for col in df_advanced.columns:
                    if col.lower() == "personid":
                        person_col_adv = col
                        break
                
                if person_col_adv:
                    # Map advanced stat columns to database schema
                    advanced_cols_map = {
                        "usagePercentage": "usage_pct",
                        "estimatedUsagePercentage": "estimated_usage_pct",
                        "estimatedPace": "estimated_pace",
                        "pace": "pace",
                        "pacePer40": "pace_per_40",
                        "possessions": "possessions",
                        "PIE": "pie",
                        "effectiveFieldGoalPercentage": "efg_pct",
                        "netRating": "net_rating",
                        "defensiveRating": "def_rating",
                        "offensiveRating": "off_rating",
                        "trueShootingPercentage": "ts_pct"
                    }
                    
                    # Find and rename columns that exist
                    rename_map_adv = {}
                    for api_col, db_col in advanced_cols_map.items():
                        for col in df_advanced.columns:
                            if col.lower() == api_col.lower():
                                rename_map_adv[col] = db_col
                                break
                    
                    if rename_map_adv:
                        df_advanced = df_advanced.rename(columns=rename_map_adv)
                        
                        # Merge advanced data into traditional box score
                        # Find person ID column in traditional box score
                        trad_person_col_adv = None
                        for col in df.columns:
                            if col.lower() == "personid":
                                trad_person_col_adv = col
                                break
                        
                        if trad_person_col_adv:
                            merge_cols_adv = [person_col_adv] + list(rename_map_adv.values())
                            df_advanced_subset = df_advanced[[col for col in merge_cols_adv if col in df_advanced.columns]]
                            df = df.merge(
                                df_advanced_subset,
                                left_on=trad_person_col_adv,
                                right_on=person_col_adv,
                                how="left",
                                suffixes=("", "_advanced")
                            )
                            # Drop duplicate personId column from advanced if it exists
                            advanced_person_col = f"{person_col_adv}_advanced"
                            if advanced_person_col in df.columns:
                                df = df.drop(columns=[advanced_person_col])
                            logger.debug(f"Merged {len(rename_map_adv)} advanced columns for game {game_id}")
                        else:
                            logger.warning(f"Could not find person ID column in traditional box score for advanced merge for game {game_id}")
                    else:
                        logger.warning(f"No advanced columns found to merge for game {game_id}")
                else:
                    logger.warning(f"Could not find person ID column in advanced data for game {game_id}")
            except Exception as advanced_exc:
                logger.warning(f"Could not fetch advanced stats for game {game_id}: {advanced_exc}")
            
            # Extract players out (including roster check)
            players_out = _extract_players_out(df, game_id, schedule_df, season)
            
            return df, players_out
        except Exception as exc:
            logger.warning(f"[{game_id}] attempt {attempt} failed: {exc}")
            if attempt < retries:
                time.sleep(delay)
    logger.error(f"Failed to fetch game {game_id} after {retries} attempts.")
    return None, pd.DataFrame(columns=PLAYERS_OUT_COLUMNS)


def export_traditional_boxscores_for_season(
    client: Client,
    season: Optional[str] = "2025-26",
    season_type: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    game_status: str = "Final",
    rate_limit_seconds: float = 0.6,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Fetch box scores for games from nba_games_hr table.
    
    Only fetches completed games (game_status='Final' by default).
    """
    schedule_df = load_schedule_from_db(
        client=client,
        season=season,
        season_type=season_type,
        start_date=start_date,
        end_date=end_date,
        game_status=game_status,
    )
    if schedule_df.empty:
        logger.warning("No completed games found; aborting.")
        return pd.DataFrame(), pd.DataFrame(columns=PLAYERS_OUT_COLUMNS)
    
    game_ids = schedule_df["game_id"].unique().tolist()
    all_frames: List[pd.DataFrame] = []
    players_out_frames: List[pd.DataFrame] = []
    
    for idx, gid in enumerate(game_ids, start=1):
        logger.info(f"[{idx}/{len(game_ids)}] Fetching game {gid}")
        # Pass schedule_df and season to enable roster checking
        df_box, df_players_out = fetch_traditional_boxscore(gid, schedule_df, season or "2025-26")
        if df_box is not None:
            all_frames.append(df_box)
            if not df_players_out.empty:
                players_out_frames.append(df_players_out)
        time.sleep(rate_limit_seconds)
    
    if not all_frames:
        logger.warning("No box scores fetched; skipping export.")
        return pd.DataFrame(), pd.DataFrame(columns=PLAYERS_OUT_COLUMNS)
    
    df_all = pd.concat(all_frames, ignore_index=True)
    df_all = enrich_boxscores_with_schedule(df_all, schedule_df)
    
    players_out_df = pd.DataFrame(columns=PLAYERS_OUT_COLUMNS)
    if players_out_frames:
        players_out_df = pd.concat(players_out_frames, ignore_index=True)
        players_out_df.drop_duplicates(subset=["game_id", "player_id"], inplace=True)
    
    return df_all, players_out_df


# ============================================================================
# Database Operations
# ============================================================================

def chunked(iterable: List[dict], size: int) -> Iterable[List[dict]]:
    for i in range(0, len(iterable), size):
        yield iterable[i : i + size]


def clean_record(record: dict) -> dict:
    for key, value in list(record.items()):
        if isinstance(value, pd.Timestamp):
            record[key] = value.date().isoformat()
        elif isinstance(value, (datetime,)):
            record[key] = value.isoformat()
        elif isinstance(value, timedelta):
            record[key] = value.total_seconds()
        elif isinstance(value, pd.Series):
            record[key] = value.to_dict()
        elif pd.isna(value):
            record[key] = None
        elif hasattr(value, "isoformat"):
            try:
                record[key] = value.isoformat()
            except Exception:
                pass
    return record


def determine_target_date(target_arg: Optional[str]) -> str:
    if target_arg:
        return target_arg
    utc_now = datetime.now(timezone.utc)
    return (utc_now.date() - timedelta(days=1)).isoformat()


def delete_existing_rows(
    client: Client, table: str, game_ids: List[str], date_field: Optional[str] = None, target_date: Optional[str] = None
) -> None:
    if not game_ids:
        return
    games_list = sorted(set(game_ids))
    logger.info(f"Deleting {table} rows for {len(games_list)} game_ids")
    query = client.table(table).delete().in_("game_id", games_list)
    if date_field and target_date:
        query = query.eq(date_field, target_date)
    query.execute()


def get_valid_player_ids(client: Client) -> set:
    """
    Fetch all valid NBA player IDs from nba_players_hr table.
    
    Note: We query the 'nba_player_id' column (not 'id' column).
    This matches the NBA API player IDs used in box scores.
    
    Returns: Set of NBA player IDs (integers)
    """
    try:
        # Fetch ALL rows (Supabase defaults to 1000 limit, we need to paginate or set high limit)
        # Using a very high count to get all players (adjust if you have more than 10k players)
        response = client.table("nba_players_hr").select("nba_player_id").limit(10000).execute()
        
        logger.debug(f"Raw response from nba_players_hr: {len(response.data)} rows")
        if response.data and len(response.data) > 0:
            logger.debug(f"First row sample: {response.data[0]}")
        
        # Build set of player IDs, ensuring they're integers
        player_ids = set()
        for row in response.data:
            player_id = row.get("nba_player_id")
            if player_id is not None:
                # Ensure it's an integer (in case DB returns string)
                try:
                    pid = int(player_id)
                    player_ids.add(pid)
                except (ValueError, TypeError):
                    logger.warning(f"Invalid player_id in database: {player_id} (type: {type(player_id)})")
        
        logger.info(f"Loaded {len(player_ids)} valid NBA player IDs from nba_players_hr.nba_player_id")
        
        # Debug: Show a sample of IDs (should be 6+ digits like 1630217)
        if player_ids:
            sample_ids = sorted(list(player_ids))[:5]
            logger.info(f"Sample player IDs from DB: {sample_ids}")
            if all(pid < 1000 for pid in sample_ids):
                logger.error("âš ï¸  WARNING: Player IDs look like row IDs, not NBA player IDs!")
                logger.error("âš ï¸  Check that nba_players_hr.nba_player_id column has correct data")
        
        if len(player_ids) == 0:
            logger.warning("âš ï¸  nba_players_hr table appears to be EMPTY!")
            logger.warning("ðŸ’¡ Run: python nba_players_sync.py --sync-all --season 2025-26")
            logger.warning("    to populate the table with all active players first.")
        elif len(player_ids) < 100:
            logger.warning(f"âš ï¸  Only {len(player_ids)} players in nba_players_hr - this seems low")
            logger.warning("ðŸ’¡ Consider running: python nba_players_sync.py --sync-all --season 2025-26")
        
        return player_ids
    except Exception as exc:
        logger.error(f"Failed to fetch player IDs: {exc}")
        return set()


def map_position_to_enum(position_str: Optional[str]) -> Optional[str]:
    """
    Map NBA API position strings to database enum values.
    
    NBA API returns: "Guard", "Forward", "Center", "Guard-Forward", etc.
    Database enum (nba_position): PG, SG, SF, PF, C, G, F, FC, GF
    
    Maps to generic positions (G, F, C, GF, FC) since we don't know specifics.
    """
    if not position_str or pd.isna(position_str):
        return None
    
    position_str = str(position_str).strip()
    
    # Exact match first (API sometimes returns short codes)
    if position_str in ["PG", "SG", "SF", "PF", "C", "G", "F", "FC", "GF"]:
        return position_str
    
    # Map NBA API verbose positions to enum values
    position_lower = position_str.lower()
    
    if "guard" in position_lower and "forward" in position_lower:
        # "Guard-Forward" â†’ GF
        return "GF"
    elif "forward" in position_lower and "center" in position_lower:
        # "Forward-Center" â†’ FC
        return "FC"
    elif "guard" in position_lower:
        # "Guard" â†’ G
        return "G"
    elif "forward" in position_lower:
        # "Forward" â†’ F
        return "F"
    elif "center" in position_lower:
        # "Center" â†’ C
        return "C"
    else:
        # Unknown position
        logger.warning(f"Unknown position '{position_str}' - setting to None")
        return None


def parse_draft_value(value: any) -> Optional[int]:
    """
    Parse draft year/round/pick, handling 'Undrafted' case.
    
    Returns int or None if undrafted/invalid.
    """
    if not value or pd.isna(value):
        return None
    
    value_str = str(value).strip()
    
    # Handle "Undrafted" case
    if value_str.lower() in ["undrafted", "0", ""]:
        return None
    
    try:
        return int(value_str)
    except ValueError:
        return None


def fetch_player_from_api(player_id: int) -> Optional[Dict[str, any]]:
    """
    Fetch player info from NBA API and transform to nba_players_hr schema.
    
    Returns dict ready for database insert or None if fetch fails.
    """
    try:
        logger.info(f"ðŸ” Fetching player info from NBA API for ID: {player_id}")
        player_info = CommonPlayerInfo(player_id=player_id)
        df = player_info.get_data_frames()[0]
        
        if df.empty:
            logger.warning(f"No data found in NBA API for player_id: {player_id}")
            return None
        
        row = df.iloc[0]
        
        # Parse height (e.g., "6-7" -> feet=6, inches=7)
        height_str = str(row.get("HEIGHT", ""))
        height_feet = None
        height_inches = None
        if height_str and "-" in height_str:
            try:
                feet, inches = height_str.split("-")
                height_feet = int(feet)
                height_inches = int(inches)
            except:
                pass
        
        # Parse weight
        weight = row.get("WEIGHT", None)
        if weight and not pd.isna(weight):
            try:
                weight = int(weight)
            except:
                weight = None
        else:
            weight = None
        
        # Parse jersey number
        jersey = row.get("JERSEY", None)
        if jersey and not pd.isna(jersey):
            try:
                jersey = int(jersey)
            except:
                jersey = None
        else:
            jersey = None
        
        # Parse draft info (handles "Undrafted" case)
        draft_year = parse_draft_value(row.get("DRAFT_YEAR"))
        draft_round = parse_draft_value(row.get("DRAFT_ROUND"))
        draft_pick = parse_draft_value(row.get("DRAFT_NUMBER"))
        
        # Map position to enum value
        position = map_position_to_enum(row.get("POSITION"))
        
        # Build player record matching nba_players_hr schema
        player_data = {
            "nba_player_id": int(player_id),
            "team_id": int(row.get("TEAM_ID")) if row.get("TEAM_ID") and not pd.isna(row.get("TEAM_ID")) else None,
            "name": f"{row.get('FIRST_NAME', '')} {row.get('LAST_NAME', '')}".strip(),
            "first_name": row.get("FIRST_NAME", None),
            "last_name": row.get("LAST_NAME", None),
            "position": position,
            "jersey_number": jersey,
            "height_feet": height_feet,
            "height_inches": height_inches,
            "weight_pounds": weight,
            "birthdate": row.get("BIRTHDATE", None) if row.get("BIRTHDATE") and not pd.isna(row.get("BIRTHDATE")) else None,
            "draft_year": draft_year,
            "draft_round": draft_round,
            "draft_pick": draft_pick,
            "status": "active",
            "injury_status": "available",
        }
        
        # Clean up None values
        for key, value in list(player_data.items()):
            if pd.isna(value) or value == "":
                player_data[key] = None
        
        logger.info(f"âœ… Fetched player: {player_data['name']} (#{jersey}, {row.get('TEAM_ABBREVIATION', 'FA')}, {position or 'N/A'})")
        return player_data
        
    except Exception as exc:
        logger.error(f"Failed to fetch player {player_id} from NBA API: {exc}")
        return None


def add_missing_player(client: Client, player_id: int) -> bool:
    """
    Fetch player from NBA API and add to nba_players_hr table.
    
    Returns True if successful, False otherwise.
    """
    player_data = fetch_player_from_api(player_id)
    
    if not player_data:
        return False
    
    try:
        # Use upsert instead of insert to handle duplicates gracefully
        client.table("nba_players_hr").upsert(player_data, on_conflict="nba_player_id").execute()
        logger.info(f"âœ… Added player {player_id} ({player_data['name']}) to nba_players_hr")
        return True
    except Exception as exc:
        # Check if it's a duplicate key error (player already exists)
        error_msg = str(exc)
        if "duplicate key" in error_msg.lower() or "already exists" in error_msg.lower():
            logger.warning(f"Player {player_id} already exists in database (treating as success)")
            return True  # Treat as success since player is in the DB
        else:
            logger.error(f"Failed to insert player {player_id} into database: {exc}")
            return False


def sync_missing_players(client: Client, missing_player_ids: set) -> set:
    """
    Attempt to fetch and add all missing players from NBA API.
    
    Returns set of player IDs that were successfully added.
    """
    if not missing_player_ids:
        return set()
    
    logger.info(f"ðŸ”„ Attempting to sync {len(missing_player_ids)} missing players from NBA API...")
    
    successfully_added = set()
    
    for player_id in missing_player_ids:
        if add_missing_player(client, player_id):
            successfully_added.add(player_id)
        time.sleep(0.6)  # Rate limiting between API calls
    
    logger.info(f"âœ… Successfully added {len(successfully_added)} / {len(missing_player_ids)} missing players")
    
    return successfully_added


def upsert_rows(
    client: Client, table: str, rows: List[dict], on_conflict: str, chunk_size: int = 500
) -> None:
    if not rows:
        logger.info(f"No rows to upsert for {table}")
        return
    total = len(rows)
    logger.info(f"Upserting {total} rows into {table}")
    for chunk in chunked(rows, chunk_size):
        client.table(table).upsert(chunk, on_conflict=on_conflict).execute()


def ingest_day(
    target_date: Optional[str] = None,
    season: Optional[str] = None,
    season_type: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    delete_existing: bool = False,
    rate_limit_seconds: float = 0.6,
    chunk_size: int = 500,
    include_in_progress: bool = False,
) -> None:
    """
    Main ingestion function - fetches box scores and loads into Supabase.
    
    Can operate in two modes:
    1. Single day mode: Uses target_date (defaults to yesterday)
    2. Date range mode: Uses start_date and end_date for backfilling
    
    Queries nba_games_hr table for games, then fetches their box scores from NBA API.
    """
    client = supabase_client()

    # Determine date range
    if start_date and end_date:
        # Date range mode (for backfilling)
        query_start = start_date
        query_end = end_date
        date_label = f"{start_date} to {end_date}"
    elif target_date:
        # Single day mode
        query_start = target_date
        query_end = target_date
        date_label = target_date
    else:
        # Default to yesterday
        yesterday = determine_target_date(None)
        query_start = yesterday
        query_end = yesterday
        date_label = yesterday

    # Determine game status filter
    game_status = None if include_in_progress else "Final"
    
    # Fetch data from NBA API based on games in database
    df_box, df_players_out = export_traditional_boxscores_for_season(
        client=client,
        season=season,
        season_type=season_type,
        start_date=query_start,
        end_date=query_end,
        game_status=game_status,
        rate_limit_seconds=rate_limit_seconds,
    )

    if df_box.empty:
        logger.warning(f"No box scores fetched for {date_label}")
        return

    # Filter out players who played 0 minutes (DNP but still listed in box score)
    # These cause issues with hit rate calculations since they have 0 stats
    initial_count = len(df_box)
    df_box = df_box[df_box["minutes"].notna() & (df_box["minutes"] > 0)]
    filtered_count = initial_count - len(df_box)
    if filtered_count > 0:
        logger.info(f"Filtered out {filtered_count} records with 0 minutes played")

    if df_box.empty:
        logger.warning(f"No box scores with minutes > 0 for {date_label}")
        return

    # Prepare data for database
    df_box = df_box[BOX_DB_COLUMNS].copy()
    df_box["game_date"] = pd.to_datetime(df_box["game_date"]).dt.date.apply(lambda d: d.isoformat())
    box_records = [clean_record(row) for row in df_box.to_dict(orient="records")]

    df_players_out = df_players_out.copy()
    if not df_players_out.empty:
        df_players_out = df_players_out[PLAYERS_OUT_COLUMNS]
    players_out_records = [clean_record(r) for r in df_players_out.to_dict(orient="records")]

    game_ids = df_box["game_id"].unique().tolist()
    logger.info(f"Fetched {len(box_records)} player box scores from {len(game_ids)} games")

    # Check for missing players and auto-sync from NBA API
    # Note: We're checking nba_player_id column from nba_players_hr table
    valid_player_ids = get_valid_player_ids(client)
    
    if valid_player_ids:
        # Find all unique NBA player IDs in the box scores
        # Box score records have 'player_id' field which is the NBA player ID
        all_player_ids = {int(r.get("player_id")) for r in box_records if r.get("player_id")}
        all_player_ids.update({int(r.get("player_id")) for r in players_out_records if r.get("player_id")})
        
        logger.debug(f"Box scores contain {len(all_player_ids)} unique player IDs")
        logger.debug(f"Sample box score player IDs: {sorted(list(all_player_ids))[:5]}")
        
        # Identify missing players (box score player_id NOT in nba_players_hr.nba_player_id)
        missing_player_ids = all_player_ids - valid_player_ids
        
        if missing_player_ids:
            logger.warning(f"âš ï¸  Found {len(missing_player_ids)} players not in nba_players_hr table")
            logger.warning(f"Missing player IDs: {sorted(missing_player_ids)}")
            
            # Auto-sync missing players from NBA API
            newly_added = sync_missing_players(client, missing_player_ids)
            
            if newly_added:
                # Update valid player IDs set
                valid_player_ids.update(newly_added)
                logger.info(f"âœ… Auto-synced {len(newly_added)} players - proceeding with full ingestion")
            
            # Check if there are still missing players after sync attempt
            still_missing = missing_player_ids - newly_added
            if still_missing:
                logger.error(f"âŒ Could not sync {len(still_missing)} players from NBA API")
                logger.error(f"Still missing: {sorted(still_missing)}")
                logger.warning("These records will be skipped")
                
                # Filter out records for players that couldn't be synced
                box_records = [r for r in box_records if r.get("player_id") not in still_missing]
                players_out_records = [r for r in players_out_records if r.get("player_id") not in still_missing]
        
        logger.info(f"Proceeding with {len(box_records)} valid box score records")
    else:
        logger.warning("Could not fetch valid player IDs - attempting to insert all records (may fail)")

    # Delete existing records if requested
    if delete_existing:
        delete_existing_rows(client, "nba_player_box_scores", game_ids, date_field="game_date", target_date=target_date)
        delete_existing_rows(client, "game_players_out", game_ids)

    # Upsert to database
    upsert_rows(
        client,
        "nba_player_box_scores",
        box_records,
        on_conflict="game_id,player_id",
        chunk_size=chunk_size,
    )
    upsert_rows(
        client,
        "game_players_out",
        players_out_records,
        on_conflict="game_id,player_id",
        chunk_size=chunk_size,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Ingest NBA box scores from completed games into Supabase.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Ingest yesterday's completed games (default)
  python ingest_daily_boxscores.py --delete-existing

  # Ingest specific date
  python ingest_daily_boxscores.py --target-date 2025-11-23 --delete-existing

  # Backfill entire 2024-25 season
  python ingest_daily_boxscores.py --season 2024-25 --season-type regular_season

  # Backfill date range (e.g., October 2024)
  python ingest_daily_boxscores.py --start-date 2024-10-01 --end-date 2024-10-31

  # Backfill last season and current season
  python ingest_daily_boxscores.py --start-date 2024-10-01 --end-date 2025-11-24

  # Ingest all games (including in-progress) - useful for live updates
  python ingest_daily_boxscores.py --include-in-progress

Note: This script queries nba_games_hr table for games, then fetches their box scores.
Run nba_games_daily_ingestor.py first to populate game schedule.
        """
    )
    parser.add_argument(
        "--target-date",
        help="YYYY-MM-DD (defaults to yesterday UTC).",
    )
    parser.add_argument(
        "--season",
        help="Season label (e.g., 2025-26). Auto-detected from date if omitted.",
    )
    parser.add_argument(
        "--season-type",
        help="Season type filter (regular_season, playoffs, etc.).",
    )
    parser.add_argument(
        "--start-date",
        help="Start date for range ingestion (YYYY-MM-DD). Use with --end-date for backfilling.",
    )
    parser.add_argument(
        "--end-date",
        help="End date for range ingestion (YYYY-MM-DD). Use with --start-date for backfilling.",
    )
    parser.add_argument(
        "--delete-existing",
        action="store_true",
        help="Delete existing box score rows before upserting.",
    )
    parser.add_argument(
        "--include-in-progress",
        action="store_true",
        help="Include in-progress games (default: only Final games).",
    )
    parser.add_argument(
        "--rate-limit",
        type=float,
        default=0.6,
        help="Seconds between NBA API calls.",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=500,
        help="Upsert batch size.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    
    # Determine mode: date range or single day
    if args.start_date and args.end_date:
        # Date range mode
        date_label = f"{args.start_date} to {args.end_date}"
        logger.info("=" * 60)
        logger.info("NBA Box Score Ingestion (DATE RANGE MODE)")
        logger.info(f"Date Range: {date_label}")
        logger.info(f"Season: {args.season or 'auto-detect'}")
        logger.info(f"Season Type: {args.season_type or 'all'}")
        logger.info(f"Include In-Progress: {args.include_in_progress}")
        logger.info(f"Delete Existing: {args.delete_existing}")
        logger.info("=" * 60)
        
        ingest_day(
            start_date=args.start_date,
            end_date=args.end_date,
            season=args.season,
            season_type=args.season_type,
            delete_existing=args.delete_existing,
            rate_limit_seconds=args.rate_limit,
            chunk_size=args.chunk_size,
            include_in_progress=args.include_in_progress,
        )
    elif args.season and not args.target_date:
        # Full season mode
        logger.info("=" * 60)
        logger.info("NBA Box Score Ingestion (FULL SEASON MODE)")
        logger.info(f"Season: {args.season}")
        logger.info(f"Season Type: {args.season_type or 'all'}")
        logger.info(f"Include In-Progress: {args.include_in_progress}")
        logger.info(f"Delete Existing: {args.delete_existing}")
        logger.info("=" * 60)
        
        ingest_day(
            season=args.season,
            season_type=args.season_type,
            delete_existing=args.delete_existing,
            rate_limit_seconds=args.rate_limit,
            chunk_size=args.chunk_size,
            include_in_progress=args.include_in_progress,
        )
        date_label = f"season {args.season}"
    else:
        # Single day mode (default)
        target_date = determine_target_date(args.target_date)
        date_label = target_date
        
        logger.info("=" * 60)
        logger.info("NBA Daily Box Score Ingestion")
        logger.info(f"Target Date: {target_date}")
        logger.info(f"Season: {args.season or 'auto-detect'}")
        logger.info(f"Season Type: {args.season_type or 'all'}")
        logger.info(f"Include In-Progress: {args.include_in_progress}")
        logger.info(f"Delete Existing: {args.delete_existing}")
        logger.info("=" * 60)
        
        ingest_day(
            target_date=target_date,
            season=args.season,
            season_type=args.season_type,
            delete_existing=args.delete_existing,
            rate_limit_seconds=args.rate_limit,
            chunk_size=args.chunk_size,
            include_in_progress=args.include_in_progress,
        )
    
    logger.info("=" * 60)
    logger.info(f"âœ… Successfully ingested box scores for {date_label}")
    logger.info("=" * 60)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        logger.exception(f"Ingestion failed: {exc}")
        sys.exit(1)
