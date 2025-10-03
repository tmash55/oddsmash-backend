import requests
import pandas as pd

def get_wnba_playergamelogs(player_id, season="2025", season_type="Regular Season"):
    url = "https://stats.nba.com/stats/playergamelogs"
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://www.wnba.com/",
        "Origin": "https://www.wnba.com",
        "Accept-Encoding": "gzip, deflate, br",
        "Accept-Language": "en-US,en;q=0.9"
    }

    params = {
        "PlayerID": player_id,
        "Season": season,
        "SeasonType": season_type,
        "LeagueID": "10",  # WNBA league ID
        "PerMode": "Totals"
    }

    response = requests.get(url, headers=headers, params=params, timeout=10)
    response.raise_for_status()
    result = response.json()

    # Extract headers and rows
    headers = result["resultSets"][0]["headers"]
    rows = result["resultSets"][0]["rowSet"]
    df = pd.DataFrame(rows, columns=headers)

    return df

# Test with Caitlin Clark (player_id: 1642286)
if __name__ == "__main__":
    player_id = 1642286
    season = "2025"
    df = get_wnba_playergamelogs(player_id, season)

    # Display a few columns for confirmation
    print(df[["GAME_DATE", "MATCHUP", "PTS", "AST", "REB"]].head())

    # Save to CSV
    output_file = f"wnba_gamelogs_caitlin_clark_{season}.csv"
    df.to_csv(output_file, index=False)
    print(f"Saved {len(df)} records to {output_file}")
