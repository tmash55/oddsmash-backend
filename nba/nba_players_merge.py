import requests
import pandas as pd
from pathlib import Path
from nba_api.stats.static import players

# ---------------------------------------------------------
# Utility: normalize names for reliable matching
# ---------------------------------------------------------

def normalize_name(name: str) -> str:
    if not isinstance(name, str):
        return ""
    return (
        name.lower()
        .replace(".", "")
        .replace("-", " ")
        .strip()
    )


# ---------------------------------------------------------
# 1. Fetch NBA Players (nba_api)
# ---------------------------------------------------------

def fetch_nba_players() -> pd.DataFrame:
    nba_players = players.get_players()
    df = pd.DataFrame(nba_players)

    df["merge_name"] = df["full_name"].apply(normalize_name)

    df.rename(columns={
        "id": "nba_player_id",
        "full_name": "nba_full_name",
        "first_name": "nba_first_name",
        "last_name": "nba_last_name"
    }, inplace=True)

    # Some versions of nba_api do not include team_id
    if "team_id" not in df.columns:
        df["team_id"] = None

    return df


# ---------------------------------------------------------
# 2. Fetch Sleeper NBA Players
# ---------------------------------------------------------

def fetch_sleeper_players() -> pd.DataFrame:
    url = "https://api.sleeper.app/v1/players/nba"
    raw = requests.get(url).json()

    rows = []

    for pid, p in raw.items():
        full = p.get("full_name")
        if not full:
            continue

        rows.append({
            "sleeper_player_id": p.get("player_id"),
            "sleeper_full_name": full,
            "sleeper_first_name": p.get("first_name"),
            "sleeper_last_name": p.get("last_name"),

            "sleeper_position": p.get("position"),
            "sleeper_team": p.get("team"),
            "sleeper_team_abbr": p.get("team_abbr"),
            "sleeper_status": p.get("status"),

            "sleeper_height": p.get("height"),
            "sleeper_weight": p.get("weight"),
            "sleeper_birth_date": p.get("birth_date"),
            "sleeper_draft_round": p.get("draft_round"),
            "sleeper_draft_pick": p.get("draft_pick"),
        })

    df = pd.DataFrame(rows)
    df["merge_name"] = df["sleeper_full_name"].apply(normalize_name)

    return df


# ---------------------------------------------------------
# 3. Fetch OddsBlaze Player Metadata (safe)
# ---------------------------------------------------------

def fetch_odds_players(api_key: str) -> pd.DataFrame:
    url = f"https://api.oddsblaze.com/v2/odds/draftkings/nba.json?key={api_key}"
    resp = requests.get(url)

    # Ensure JSON
    try:
        data = resp.json()
    except Exception:
        print("⚠️ OddsBlaze returned non-JSON. Skipping odds merge.")
        return pd.DataFrame(columns=[
            "odds_player_id", "odds_player_name",
            "odds_team_id", "odds_team_name", "odds_team_abbr",
            "merge_name"
        ])

    players_list = []

    # Walk through all markets/outcomes safely
    for game in data.get("games", []):
        for market in game.get("markets", []):
            for outcome in market.get("outcomes", []):
                player = outcome.get("player")

                # Skip non-player outcomes
                if not player:
                    continue

                players_list.append({
                    "odds_player_id": player.get("id"),
                    "odds_player_name": player.get("name"),
                    "odds_team_id": player.get("team", {}).get("id"),
                    "odds_team_name": player.get("team", {}).get("name"),
                    "odds_team_abbr": player.get("team", {}).get("abbreviation"),
                })

    # If no props are up today, avoid errors
    if len(players_list) == 0:
        print("⚠️ No OddsBlaze player markets found today. (Normal if early AM or props are not posted.)")
        return pd.DataFrame(columns=[
            "odds_player_id", "odds_player_name",
            "odds_team_id", "odds_team_name", "odds_team_abbr",
            "merge_name"
        ])

    df = pd.DataFrame(players_list).drop_duplicates(subset=["odds_player_id"])
    df["merge_name"] = df["odds_player_name"].apply(normalize_name)

    return df


# ---------------------------------------------------------
# 4. Merge All Three Sources Into One DataFrame
# ---------------------------------------------------------

def merge_all(api_key: str) -> pd.DataFrame:
    df_nba = fetch_nba_players()
    df_sleeper = fetch_sleeper_players()
    df_odds = fetch_odds_players(api_key)

    # Merge NBA + Sleeper
    df = df_nba.merge(df_sleeper, on="merge_name", how="left")

    # Merge OddsBlaze
    df = df.merge(df_odds, on="merge_name", how="left")

    # Final output aligned with your DB structure
    df_final = pd.DataFrame({
        "nba_player_id": df["nba_player_id"],
        "sleeper_player_id": df["sleeper_player_id"],
        "odds_player_id": df["odds_player_id"],

        "team_id": df["team_id"],

        "odds_team_id": df["odds_team_id"],
        "odds_team_name": df["odds_team_name"],
        "odds_team_abbr": df["odds_team_abbr"],

        "name": df["nba_full_name"].fillna(df["sleeper_full_name"]),
        "first_name": df["nba_first_name"].fillna(df["sleeper_first_name"]),
        "last_name": df["nba_last_name"].fillna(df["sleeper_last_name"]),

        "position": df["sleeper_position"],

        "height_inches": pd.to_numeric(df["sleeper_height"], errors="coerce"),
        "weight_pounds": pd.to_numeric(df["sleeper_weight"], errors="coerce"),

        "birthdate": pd.to_datetime(df["sleeper_birth_date"], errors="coerce"),

        "draft_round": pd.to_numeric(df["sleeper_draft_round"], errors="coerce"),
        "draft_pick": pd.to_numeric(df["sleeper_draft_pick"], errors="coerce"),

        "status": df["sleeper_status"].fillna("active"),
    })

    return df_final


# ---------------------------------------------------------
# 5. Export to CSV
# ---------------------------------------------------------

def export_players(api_key: str, out_path="nba_players_full_merged.csv"):
    df = merge_all(api_key)
    out_path = Path(out_path)
    df.to_csv(out_path, index=False)
    print(f"✅ Saved {len(df)} merged players → {out_path.resolve()}")


# ---------------------------------------------------------
# Main Run
# ---------------------------------------------------------

if __name__ == "__main__":
    API_KEY = "11f9557a-6007-44f5-a40b-686f9603a6aa"
    export_players(API_KEY, out_path="nba_players_full_merged.csv")
