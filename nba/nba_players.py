import time
import pandas as pd
from nba_api.stats.static import players
from nba_api.stats.endpoints import commonplayerinfo

# Get all active NBA players
nba_players = players.get_active_players()

# Optional: limit to first N players for testing
#nba_players = nba_players[:10]

player_data = []

for player in nba_players:
    try:
        player_id = player['id']
        print(f"Found id:{player_id}")
        info = commonplayerinfo.CommonPlayerInfo(player_id=player_id).get_data_frames()[0]
        player_data.append(info)
        time.sleep(0.3)  # Respect rate limits
    except Exception as e:
        print(f"Failed for {player['full_name']} (ID: {player_id}): {e}")

# Combine all player info
df = pd.concat(player_data, ignore_index=True)

# Save as CSV
df.to_csv("nba_common_player_info.csv", index=False)
print("Saved to nba_common_player_info.csv")
