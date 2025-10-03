import requests
import pandas as pd
import json
from datetime import datetime

def fetch_sleeper_players():
    """
    Fetch ALL NFL players from Sleeper API and save to CSV
    """
    
    # API endpoint
    url = "https://api.sleeper.app/v1/players/nfl"
    
    try:
        # Make GET request to Sleeper API
        print("Fetching players from Sleeper API...")
        response = requests.get(url)
        response.raise_for_status()  # Raise an exception for bad status codes
        
        # Parse JSON response
        players_data = response.json()
        print(f"Successfully fetched {len(players_data)} players")
        
        # Convert all players to list of dictionaries for CSV export
        players_list = []
        print("Processing player data...")
        for player_id, player_info in players_data.items():
            # Add the player_id as a field since it's the key
            player_info['api_player_id'] = player_id
            players_list.append(player_info)
        
        # Create DataFrame
        df = pd.DataFrame(players_list)
        
        # Generate filename with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"sleeper_all_players_{timestamp}.csv"
        
        # Save to CSV
        print("Saving to CSV...")
        df.to_csv(filename, index=False)
        print(f"Successfully saved {len(players_list)} players to {filename}")
        
        # Display basic info about the first few saved players as a sample
        print(f"\nSample of first 5 players from {len(players_list)} total players:")
        for i, player in enumerate(players_list[:5], 1):
            name = f"{player.get('first_name', '')} {player.get('last_name', '')}"
            position = player.get('position', 'N/A')
            team = player.get('team', 'N/A')
            print(f"{i}. {name} - {position} - {team}")
        
        return df
        
    except requests.exceptions.RequestException as e:
        print(f"Error fetching data from API: {e}")
        return None
    except json.JSONDecodeError as e:
        print(f"Error parsing JSON response: {e}")
        return None
    except Exception as e:
        print(f"Unexpected error: {e}")
        return None

if __name__ == "__main__":
    # Run the function
    result = fetch_sleeper_players()
    
    if result is not None:
        print(f"\nDataFrame shape: {result.shape}")
        print("\nColumn names:")
        print(result.columns.tolist())
    else:
        print("Failed to fetch and process player data.")
