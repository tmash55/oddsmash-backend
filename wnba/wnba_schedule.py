import requests
import pandas as pd
from datetime import datetime

def get_wnba_schedule(season="2025"):
    """
    Fetch WNBA schedule for a given season using the NBA Stats International Broadcaster Schedule API.
    
    Args:
        season (str): The season year (e.g., "2025")
        
    Returns:
        pandas.DataFrame: DataFrame containing the schedule information
    """
    url = "https://stats.nba.com/stats/internationalbroadcasterschedule"
    
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
        'Accept': 'application/json, text/plain, */*',
        'Accept-Language': 'en-US,en;q=0.9',
        'Accept-Encoding': 'gzip, deflate, br',
        'Origin': 'https://www.nba.com',
        'Referer': 'https://www.nba.com/'
    }
    
    params = {
        "LeagueID": "10",  # WNBA
        "Season": season
    }
    
    try:
        response = requests.get(url, params=params, headers=headers)
        response.raise_for_status()  # Raise an exception for bad status codes
        
        data = response.json()
        
        # Extract the CompleteGameList from the response
        complete_games = data['resultSets'][1]['CompleteGameList']
        
        # Create DataFrame
        df = pd.DataFrame(complete_games)
        
        # Rename columns to be more readable
        column_mapping = {
            'vtCity': 'VisitorCity',
            'vtNickName': 'VisitorTeam',
            'vtShortName': 'VisitorShortName',
            'vtAbbreviation': 'VisitorAbbrev',
            'htCity': 'HomeCity',
            'htNickName': 'HomeTeam',
            'htShortName': 'HomeShortName',
            'htAbbreviation': 'HomeAbbrev'
        }
        df = df.rename(columns=column_mapping)
        
        # Save to CSV with timestamp
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f'wnba_schedule_{season}_{timestamp}.csv'
        df.to_csv(filename, index=False)
        print(f"Schedule saved to {filename}")
        
        return df
        
    except requests.exceptions.RequestException as e:
        print(f"Error fetching schedule: {e}")
        return None

if __name__ == "__main__":
    # Fetch current season's schedule
    schedule_df = get_wnba_schedule()
    
    if schedule_df is not None:
        print("\nFirst few games in the schedule:")
        print(schedule_df.head())
