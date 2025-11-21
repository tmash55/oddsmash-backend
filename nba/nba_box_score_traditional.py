import argparse
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd
import re
from nba_api.stats.endpoints import BoxScoreTraditionalV3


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


def load_schedule(
    schedule_csv: str,
    season: Optional[str] = "2025-26",
    season_type: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> pd.DataFrame:
    """Load and filter the schedule dataframe."""
    schedule_path = Path(schedule_csv)
    if not schedule_path.exists():
        raise FileNotFoundError(f"Schedule CSV not found: {schedule_csv}")

    df = pd.read_csv(schedule_path, dtype={"game_id": str, "home_team_id": int, "away_team_id": int})
    if season:
        df = df[df["season"] == season]
    if season_type:
        df = df[df["season_type"] == season_type]
    if start_date:
        df = df[df["game_date"] >= start_date]
    if end_date:
        df = df[df["game_date"] <= end_date]
    if df.empty:
        print("No games found for provided filters.")
        return df
    df["game_id"] = df["game_id"].astype(str).str.zfill(10)
    return df


def _extract_players_out(df: pd.DataFrame, game_id: str) -> pd.DataFrame:
    """Return players marked out (DNP/DND/etc) with their reasons."""
    def norm(name: str) -> str:
        return re.sub(r"[^a-z0-9]", "", name.lower())

    col_map = {norm(col): col for col in df.columns}
    comment_col = col_map.get("comment")
    person_col = col_map.get("personid") or col_map.get("playerid") or col_map.get("person_id")
    team_col = col_map.get("teamid") or col_map.get("team_id")
    if comment_col is None or person_col is None or team_col is None:
        return pd.DataFrame(columns=PLAYERS_OUT_COLUMNS)
    comments = df[comment_col].fillna("").astype(str).str.strip()
    mask = comments != ""
    if not mask.any():
        return pd.DataFrame(columns=PLAYERS_OUT_COLUMNS)
    subset = df.loc[mask, [person_col, team_col, comment_col]].copy()
    subset.rename(columns={
        person_col: "player_id",
        team_col: "team_id",
        comment_col: "reason",
    }, inplace=True)
    subset.insert(0, "game_id", game_id)
    subset["reason"] = subset["reason"].astype(str).str.strip()
    return subset[PLAYERS_OUT_COLUMNS]


def parse_minutes(value: Optional[str]) -> Optional[float]:
    if not value or not isinstance(value, str):
        return None
    value = value.strip()
    if not value:
        return None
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
        "ast", "stl", "blk", "tov",
        "pts", "plus_minus",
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
    df["potential_reb"] = None
    df["potential_assists"] = None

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
        "ast", "stl", "blk", "tov",
        "pts", "plus_minus",
        "game_date",
        "season",
        "season_type",
        "fantasy_pts",
        "dd2",
        "td3",
        "potential_reb",
        "potential_assists",
    ]
    existing_order = [col for col in desired_order if col in df.columns]
    remaining_cols = [col for col in df.columns if col not in existing_order]
    df = df[existing_order + remaining_cols]
    return df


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


def fetch_traditional_boxscore(game_id: str, retries: int = 3, delay: float = 1.0) -> Tuple[Optional[pd.DataFrame], pd.DataFrame]:
    """Fetch a single game's traditional box score with simple retries."""
    for attempt in range(1, retries + 1):
        try:
            box = BoxScoreTraditionalV3(game_id=game_id)
            df = box.get_data_frames()[0].copy()
            df["game_id"] = game_id
            players_out = _extract_players_out(df, game_id)
            return df, players_out
        except Exception as exc:
            print(f"[{game_id}] attempt {attempt} failed: {exc}")
            if attempt < retries:
                time.sleep(delay)
    print(f"Failed to fetch game {game_id} after {retries} attempts.")
    return None, pd.DataFrame(columns=["game_id", "player_id", "team_id", "reason"])


def export_traditional_boxscores_for_season(
    schedule_csv: str = "nba_schedule_2025_26.csv",
    out_path: str = "traditional_raw.csv",
    players_out_path: str = "traditional_players_out.csv",
    season: Optional[str] = "2025-26",
    season_type: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    rate_limit_seconds: float = 0.6,
    max_games: Optional[int] = None,
) -> pd.DataFrame:
    """Loop through the season schedule and export all player-level box scores."""
    schedule_df = load_schedule(
        schedule_csv=schedule_csv,
        season=season,
        season_type=season_type,
        start_date=start_date,
        end_date=end_date,
    )
    if schedule_df.empty:
        print("No schedule rows; aborting.")
        return pd.DataFrame(), pd.DataFrame(columns=PLAYERS_OUT_COLUMNS)
    game_ids = schedule_df["game_id"].unique().tolist()
    if max_games:
        game_ids = game_ids[:max_games]
    all_frames: List[pd.DataFrame] = []
    players_out_frames: List[pd.DataFrame] = []
    for idx, gid in enumerate(game_ids, start=1):
        print(f"[{idx}/{len(game_ids)}] Fetching game {gid}")
        df_box, df_players_out = fetch_traditional_boxscore(gid)
        if df_box is not None:
            all_frames.append(df_box)
            if not df_players_out.empty:
                players_out_frames.append(df_players_out)
        time.sleep(rate_limit_seconds)
    if not all_frames:
        print("No box scores fetched; skipping export.")
        return pd.DataFrame(), pd.DataFrame(columns=PLAYERS_OUT_COLUMNS)
    df_all = pd.concat(all_frames, ignore_index=True)
    df_all = enrich_boxscores_with_schedule(df_all, schedule_df)
    out_file = Path(out_path)
    df_all.to_csv(out_file, index=False)
    print(f"Saved {len(df_all)} rows → {out_file.resolve()}")
    players_out_df = pd.DataFrame(columns=PLAYERS_OUT_COLUMNS)
    if players_out_frames:
        players_out_df = pd.concat(players_out_frames, ignore_index=True)
        players_out_df.drop_duplicates(subset=["game_id", "player_id"], inplace=True)
        players_out_file = Path(players_out_path)
        players_out_df.to_csv(players_out_file, index=False)
        print(f"Saved {len(players_out_df)} out-status rows → {players_out_file.resolve()}")
    else:
        print("No players marked out; skipping players-out export.")
    return df_all, players_out_df


def main():
    parser = argparse.ArgumentParser(description="Export NBA Traditional Box Scores for an entire season.")
    parser.add_argument("--schedule", default="nba_schedule_2025_26.csv", help="Schedule CSV with game_ids.")
    parser.add_argument("--season", default="2025-26", help="Season filter, e.g., 2025-26.")
    parser.add_argument("--season-type", help="Season type filter (Regular Season, Preseason, Playoffs). Omit for all.")
    parser.add_argument("--start-date", help="Optional inclusive start date filter (YYYY-MM-DD).")
    parser.add_argument("--end-date", help="Optional inclusive end date filter (YYYY-MM-DD).")
    parser.add_argument("--out", default="traditional_raw.csv", help="Output CSV path.")
    parser.add_argument("--players-out-out", default="traditional_players_out.csv", help="CSV path for players-out records.")
    parser.add_argument("--max-games", type=int, help="Optional limit for number of games (useful for testing).")
    parser.add_argument("--rate-limit", type=float, default=0.6, help="Seconds to sleep between API calls.")
    args = parser.parse_args()

    export_traditional_boxscores_for_season(
        schedule_csv=args.schedule,
        out_path=args.out,
        players_out_path=args.players_out_out,
        season=args.season,
        season_type=args.season_type,
        start_date=args.start_date,
        end_date=args.end_date,
        rate_limit_seconds=args.rate_limit,
        max_games=args.max_games,
    )


if __name__ == "__main__":
    main()
