import os

import requests
import pandas as pd
from nba_api.stats.static import players
from pathlib import Path


# ------------------------------------------
# Helpers
# ------------------------------------------

def normalize_name(name: str) -> str:
    """Normalize names for merge matching."""
    if not isinstance(name, str):
        return ""
    return name.lower().strip()


def split_height(total_inches):
    """Convert Sleeper integer height (in inches) -> (feet, inches)."""
    if pd.isna(total_inches):
        return (None, None)
    try:
        total_inches = int(total_inches)
        return (total_inches // 12, total_inches % 12)
    except:
        return (None, None)


def to_nullable_int(series: pd.Series) -> pd.Series:
    """Coerce numeric column to nullable Int64 (keeps NaNs)."""
    return pd.to_numeric(series, errors="coerce").round().astype("Int64")


# OddsBlaze config
ODDSBLAZE_API_BASE = "https://api.oddsblaze.com/v2"
# TODO: drop your OddsBlaze API key string below if you prefer not to use env vars.
# Example: ODDSBLAZE_API_KEY = "abc123"
ODDSBLAZE_API_KEY = os.getenv("ODDSBLAZE_API_KEY", "28847600-9ef8-4ab9-91be-a49f55169453")


# ------------------------------------------
# Fetch NBA API Players
# ------------------------------------------

def fetch_nba_players() -> pd.DataFrame:
    nba_players = players.get_players()  # list of dicts
    df = pd.DataFrame(nba_players)

    # Normalize for merge
    df["merge_name"] = df["full_name"].apply(normalize_name)

    # Rename fields
    df.rename(columns={
        "id": "nba_player_id",
        "full_name": "nba_full_name",
        "first_name": "nba_first_name",
        "last_name": "nba_last_name",
    }, inplace=True)

    # FIX: team_id does NOT exist in newer nba_api versions
    if "team_id" not in df.columns:
        df["team_id"] = None

    return df


# ------------------------------------------
# Fetch Sleeper Players
# ------------------------------------------

def fetch_sleeper_players() -> pd.DataFrame:
    url = "https://api.sleeper.app/v1/players/nba"
    sleeper_data = requests.get(url).json()

    # dict-of-dicts → rows
    df = pd.DataFrame(sleeper_data).T

    df.rename(columns={
        "player_id": "sleeper_player_id",
        "full_name": "sleeper_full_name",
        "first_name": "sleeper_first_name",
        "last_name": "sleeper_last_name",
        "position": "sleeper_position",
        "number": "sleeper_number",
        "height": "sleeper_height_inches",
        "weight": "sleeper_weight",
        "birth_date": "sleeper_birthdate",
        "draft_year": "sleeper_draft_year",
        "draft_round": "sleeper_draft_round",
        "draft_pick": "sleeper_draft_pick"
    }, inplace=True)

    df["merge_name"] = df["sleeper_full_name"].apply(normalize_name)

    return df


# ------------------------------------------
# Fetch OddsBlaze Players
# ------------------------------------------

def fetch_oddsblaze_players(
    sportsbook: str = "draftkings",
    api_key: str | None = None,
    timeout: int = 20,
) -> pd.DataFrame:
    """Fetch player/team metadata from OddsBlaze odds feed."""
    columns = [
        "merge_name",
        "odds_player_id",
        "odds_player_name",
        "odds_team_id",
        "odds_team_name",
        "odds_team_abbr",
    ]

    api_key = api_key or ODDSBLAZE_API_KEY
    if not api_key:
        print("ODDSBLAZE_API_KEY not set; skipping odds vendor merge.")
        return pd.DataFrame(columns=columns)

    url = f"{ODDSBLAZE_API_BASE}/odds/{sportsbook}/nba.json"
    try:
        resp = requests.get(url, params={"key": api_key}, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as exc:
        print(f"Failed to fetch OddsBlaze data: {exc}")
        return pd.DataFrame(columns=columns)
    except ValueError:
        print("Invalid JSON returned by OddsBlaze API.")
        return pd.DataFrame(columns=columns)

    records = []
    seen = set()
    for event in data.get("events", []):
        for odds_item in event.get("odds", []):
            player = odds_item.get("player")
            if not player:
                continue
            player_name = player.get("name")
            if not player_name:
                continue
            team = player.get("team") or {}
            team_abbr = team.get("abbreviation")
            dedup_key = player.get("id") or f"{player_name}|{team_abbr or ''}"
            if not dedup_key or dedup_key in seen:
                continue
            seen.add(dedup_key)
            records.append({
                "odds_player_id": player.get("id"),
                "odds_player_name": player_name,
                "odds_team_id": team.get("id"),
                "odds_team_name": team.get("name"),
                "odds_team_abbr": team_abbr,
            })

    if not records:
        return pd.DataFrame(columns=columns)

    df = pd.DataFrame(records)
    df["merge_name"] = df["odds_player_name"].apply(normalize_name)
    return df[columns]


# ------------------------------------------
# Merge + Transform
# ------------------------------------------

def merge_players(oddsblaze_api_key: str | None = None) -> pd.DataFrame:
    df_nba = fetch_nba_players()
    df_slp = fetch_sleeper_players()
    df_odds = fetch_oddsblaze_players(api_key=oddsblaze_api_key or ODDSBLAZE_API_KEY)

    # Merge on full name
    df = df_nba.merge(
        df_slp,
        on="merge_name",
        how="left",
        suffixes=("_nba", "_slp")
    )
    df = df.merge(
        df_odds.drop_duplicates(subset="merge_name"),
        on="merge_name",
        how="left"
    )

    # Clean numeric fields
    df["sleeper_height_inches"] = pd.to_numeric(df["sleeper_height_inches"], errors="coerce")
    df["sleeper_weight"] = pd.to_numeric(df["sleeper_weight"], errors="coerce")

    # Split height
    df["height_feet"], df["height_inches"] = zip(*df["sleeper_height_inches"].apply(split_height))
    df["height_feet"] = to_nullable_int(df["height_feet"])
    df["height_inches"] = to_nullable_int(df["height_inches"])

    # Birthdate
    df["birthdate"] = pd.to_datetime(df["sleeper_birthdate"], errors="coerce").dt.date

    # Draft info
    df["draft_year"] = pd.to_numeric(df.get("sleeper_draft_year"), errors="coerce")
    df["draft_round"] = pd.to_numeric(df.get("sleeper_draft_round"), errors="coerce")
    df["draft_pick"] = pd.to_numeric(df.get("sleeper_draft_pick"), errors="coerce")

    # Jersey
    df["jersey_number"] = to_nullable_int(df["sleeper_number"])

    # Status
    df["status"] = df["is_active"].apply(lambda x: "active" if x else "inactive")

    # Injury status (Sleeper)
    df["injury_status"] = df["injury_status"].fillna("available")

    # Weight
    df["weight_pounds"] = to_nullable_int(df["sleeper_weight"])

    # Position (Sleeper > NBA)
    df["position"] = df["sleeper_position"]

    # Build final dataframe
    df_final = pd.DataFrame({
        "nba_player_id": df["nba_player_id"],
        "sleeper_player_id": df["sleeper_player_id"],
        "odds_player_id": df["odds_player_id"],

        "team_id": pd.to_numeric(df["team_id"], errors="coerce"),
        "odds_team_id": df["odds_team_id"],
        "odds_team_name": df["odds_team_name"],
        "odds_team_abbr": df["odds_team_abbr"],

        "name": df["nba_full_name"],
        "first_name": df["nba_first_name"],
        "last_name": df["nba_last_name"],

        "position": df["position"],
        "jersey_number": df["jersey_number"],

        "height_feet": df["height_feet"],
        "height_inches": df["height_inches"],
        "weight_pounds": df["weight_pounds"],

        "birthdate": df["birthdate"],

        "draft_year": df["draft_year"],
        "draft_round": df["draft_round"],
        "draft_pick": df["draft_pick"],

        "status": df["status"],
        "injury_status": df["injury_status"],
    })

    return df_final


def backfill_odds_columns_from_csv(
    existing_csv: str,
    out_path: str | None = None,
    oddsblaze_api_key: str | None = None,
) -> pd.DataFrame:
    """
    Reload existing merged CSV, refresh OddsBlaze data, and fill missing odds_* columns.
    Existing non-null odds values are preserved.
    """
    odds_cols = ["odds_player_id", "odds_team_id", "odds_team_name", "odds_team_abbr"]
    existing_path = Path(existing_csv)
    if not existing_path.exists():
        raise FileNotFoundError(f"{existing_csv} not found")
    df_existing = pd.read_csv(existing_path)
    df_new = merge_players(oddsblaze_api_key=oddsblaze_api_key)
    df_subset = df_new[["nba_player_id"] + odds_cols].drop_duplicates(subset="nba_player_id")
    df_updated = df_existing.merge(
        df_subset,
        on="nba_player_id",
        how="left",
        suffixes=("", "_new")
    )
    for col in odds_cols:
        new_col = f"{col}_new"
        if new_col not in df_updated.columns:
            continue
        df_updated[col] = df_updated[col].combine_first(df_updated[new_col])
        df_updated.drop(columns=new_col, inplace=True)
    out_path = Path(out_path) if out_path else existing_path
    df_updated.to_csv(out_path, index=False)
    print(f"Saved odds backfill → {out_path.resolve()}")
    return df_updated


# ------------------------------------------
# Export CSV
# ------------------------------------------

def export_players_csv(out_path="nba_players_merged.csv", oddsblaze_api_key: str | None = None):
    df = merge_players(oddsblaze_api_key=oddsblaze_api_key or ODDSBLAZE_API_KEY)
    out_path = Path(out_path)
    df.to_csv(out_path, index=False)
    print(f"Saved {len(df)} merged NBA players → {out_path.resolve()}")
    return df


if __name__ == "__main__":
    export_players_csv()
