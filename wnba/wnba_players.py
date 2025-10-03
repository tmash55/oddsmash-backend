import pandas as pd
from nba_api.stats.endpoints import leaguedashplayerbiostats
from nba_api.stats.library.parameters import SeasonTypeAllStar

# Use correct WNBA League ID
LEAGUE_ID = "10"  # WNBA
SEASON = "2025"  # Must be in this format even for WNBA
SEASON_TYPE = SeasonTypeAllStar.regular  # Regular Season

print(f"Fetching WNBA player bio stats for season {SEASON}...")

# Fetch player bio stats
response = leaguedashplayerbiostats.LeagueDashPlayerBioStats(
    league_id=LEAGUE_ID,
    season=SEASON,
    season_type_all_star=SEASON_TYPE
)

# Convert response to DataFrame
df = response.get_data_frames()[0]

if df.empty:
    print("No data returned. This could be due to the season not being active or no stats being recorded.")
else:
    print(f"Retrieved {len(df)} records.")

    # Save to CSV
    csv_filename = f"wnba_players_{SEASON}.csv"
    df.to_csv(csv_filename, index=False)
    print(f"Saved player data to {csv_filename}")
