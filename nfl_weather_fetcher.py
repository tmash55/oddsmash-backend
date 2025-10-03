#!/usr/bin/env python3
"""
NFL Game Weather Fetcher
Fetches weather data for NFL stadium locations using OpenWeatherMap API
"""

import os
import json
import requests
import pandas as pd
from datetime import datetime, timedelta
from typing import Dict, List, Tuple, Optional

# NFL Stadium Coordinates (lat, lon)
NFL_STADIUMS = {
    "ARI": {"name": "State Farm Stadium", "city": "Glendale", "lat": 33.5276, "lon": -112.2626, "dome": True},
    "ATL": {"name": "Mercedes-Benz Stadium", "city": "Atlanta", "lat": 33.7553, "lon": -84.4006, "dome": True},
    "BAL": {"name": "M&T Bank Stadium", "city": "Baltimore", "lat": 39.2780, "lon": -76.6227, "dome": False},
    "BUF": {"name": "Highmark Stadium", "city": "Orchard Park", "lat": 42.7738, "lon": -78.7870, "dome": False},
    "CAR": {"name": "Bank of America Stadium", "city": "Charlotte", "lat": 35.2258, "lon": -80.8528, "dome": False},
    "CHI": {"name": "Soldier Field", "city": "Chicago", "lat": 41.8623, "lon": -87.6167, "dome": False},
    "CIN": {"name": "Paycor Stadium", "city": "Cincinnati", "lat": 39.0955, "lon": -84.5161, "dome": False},
    "CLE": {"name": "Cleveland Browns Stadium", "city": "Cleveland", "lat": 41.5061, "lon": -81.6995, "dome": False},
    "DAL": {"name": "AT&T Stadium", "city": "Arlington", "lat": 32.7473, "lon": -97.0945, "dome": True},
    "DEN": {"name": "Empower Field at Mile High", "city": "Denver", "lat": 39.7439, "lon": -105.0201, "dome": False},
    "DET": {"name": "Ford Field", "city": "Detroit", "lat": 42.3400, "lon": -83.0456, "dome": True},
    "GB": {"name": "Lambeau Field", "city": "Green Bay", "lat": 44.5013, "lon": -88.0622, "dome": False},
    "HOU": {"name": "NRG Stadium", "city": "Houston", "lat": 29.6847, "lon": -95.4107, "dome": True},
    "IND": {"name": "Lucas Oil Stadium", "city": "Indianapolis", "lat": 39.7601, "lon": -86.1639, "dome": True},
    "JAX": {"name": "TIAA Bank Field", "city": "Jacksonville", "lat": 30.3240, "lon": -81.6373, "dome": False},
    "KC": {"name": "Arrowhead Stadium", "city": "Kansas City", "lat": 39.0489, "lon": -94.4839, "dome": False},
    "LV": {"name": "Allegiant Stadium", "city": "Las Vegas", "lat": 36.0909, "lon": -115.1833, "dome": True},
    "LAC": {"name": "SoFi Stadium", "city": "Los Angeles", "lat": 33.9535, "lon": -118.3392, "dome": True},
    "LAR": {"name": "SoFi Stadium", "city": "Los Angeles", "lat": 33.9535, "lon": -118.3392, "dome": True},
    "MIA": {"name": "Hard Rock Stadium", "city": "Miami Gardens", "lat": 25.9580, "lon": -80.2389, "dome": False},
    "MIN": {"name": "U.S. Bank Stadium", "city": "Minneapolis", "lat": 44.9739, "lon": -93.2277, "dome": True},
    "NE": {"name": "Gillette Stadium", "city": "Foxborough", "lat": 42.0909, "lon": -71.2643, "dome": False},
    "NO": {"name": "Caesars Superdome", "city": "New Orleans", "lat": 29.9510, "lon": -90.0811, "dome": True},
    "NYG": {"name": "MetLife Stadium", "city": "East Rutherford", "lat": 40.8135, "lon": -74.0745, "dome": False},
    "NYJ": {"name": "MetLife Stadium", "city": "East Rutherford", "lat": 40.8135, "lon": -74.0745, "dome": False},
    "PHI": {"name": "Lincoln Financial Field", "city": "Philadelphia", "lat": 39.9008, "lon": -75.1675, "dome": False},
    "PIT": {"name": "Acrisure Stadium", "city": "Pittsburgh", "lat": 40.4468, "lon": -80.0158, "dome": False},
    "SF": {"name": "Levi's Stadium", "city": "Santa Clara", "lat": 37.4031, "lon": -121.9695, "dome": False},
    "SEA": {"name": "Lumen Field", "city": "Seattle", "lat": 47.5950, "lon": -122.3316, "dome": False},
    "TB": {"name": "Raymond James Stadium", "city": "Tampa", "lat": 27.9759, "lon": -82.5033, "dome": False},
    "TEN": {"name": "Nissan Stadium", "city": "Nashville", "lat": 36.1665, "lon": -86.7713, "dome": False},
    "WAS": {"name": "FedExField", "city": "Landover", "lat": 38.9076, "lon": -76.8645, "dome": False}
}

class NFLWeatherFetcher:
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.base_url = "https://api.openweathermap.org/data/2.5"
        
    def get_current_weather(self, team_abbr: str) -> Optional[Dict]:
        """Get current weather for a team's stadium"""
        if team_abbr not in NFL_STADIUMS:
            print(f"Team {team_abbr} not found in stadium database")
            return None
            
        stadium = NFL_STADIUMS[team_abbr]
        
        # Skip weather for dome stadiums (unless you want it for context)
        if stadium["dome"]:
            return {
                "team": team_abbr,
                "stadium": stadium["name"],
                "city": stadium["city"],
                "dome": True,
                "weather_status": "Indoor/Dome",
                "temperature": None,
                "feels_like": None,
                "humidity": None,
                "wind_speed": None,
                "wind_direction": None,
                "precipitation": None,
                "conditions": "Indoor/Controlled"
            }
        
        url = f"{self.base_url}/weather"
        params = {
            "lat": stadium["lat"],
            "lon": stadium["lon"],
            "appid": self.api_key,
            "units": "imperial"  # Fahrenheit, mph
        }
        
        try:
            response = requests.get(url, params=params, timeout=10)
            response.raise_for_status()
            data = response.json()
            
            return {
                "team": team_abbr,
                "stadium": stadium["name"],
                "city": stadium["city"],
                "dome": False,
                "weather_status": "Outdoor",
                "temperature": data["main"]["temp"],
                "feels_like": data["main"]["feels_like"],
                "humidity": data["main"]["humidity"],
                "wind_speed": data["wind"].get("speed", 0),
                "wind_direction": data["wind"].get("deg", 0),
                "precipitation": data.get("rain", {}).get("1h", 0) + data.get("snow", {}).get("1h", 0),
                "conditions": data["weather"][0]["description"],
                "visibility": data.get("visibility", 10000) / 1609.34,  # Convert to miles
                "pressure": data["main"]["pressure"],
                "timestamp": datetime.now().isoformat()
            }
            
        except Exception as e:
            print(f"Error fetching weather for {team_abbr}: {e}")
            return None
    
    def get_forecast_weather(self, team_abbr: str, days: int = 5) -> Optional[List[Dict]]:
        """Get 5-day forecast for a team's stadium"""
        if team_abbr not in NFL_STADIUMS:
            return None
            
        stadium = NFL_STADIUMS[team_abbr]
        
        url = f"{self.base_url}/forecast"
        params = {
            "lat": stadium["lat"],
            "lon": stadium["lon"],
            "appid": self.api_key,
            "units": "imperial"
        }
        
        try:
            response = requests.get(url, params=params, timeout=10)
            response.raise_for_status()
            data = response.json()
            
            forecasts = []
            for item in data["list"][:days*8]:  # 8 forecasts per day (3-hour intervals)
                forecasts.append({
                    "team": team_abbr,
                    "stadium": stadium["name"],
                    "city": stadium["city"],
                    "dome": stadium["dome"],
                    "datetime": datetime.fromtimestamp(item["dt"]).isoformat(),
                    "temperature": item["main"]["temp"],
                    "feels_like": item["main"]["feels_like"],
                    "humidity": item["main"]["humidity"],
                    "wind_speed": item["wind"].get("speed", 0),
                    "wind_direction": item["wind"].get("deg", 0),
                    "precipitation": item.get("rain", {}).get("3h", 0) + item.get("snow", {}).get("3h", 0),
                    "conditions": item["weather"][0]["description"],
                    "visibility": item.get("visibility", 10000) / 1609.34,
                    "pressure": item["main"]["pressure"]
                })
                
            return forecasts
            
        except Exception as e:
            print(f"Error fetching forecast for {team_abbr}: {e}")
            return None
    
    def get_all_current_weather(self) -> List[Dict]:
        """Get current weather for all NFL stadiums"""
        all_weather = []
        
        for team in NFL_STADIUMS.keys():
            weather = self.get_current_weather(team)
            if weather:
                all_weather.append(weather)
                
        return all_weather
    
    def get_game_weather(self, home_team: str, game_datetime: datetime) -> Optional[Dict]:
        """Get weather forecast for a specific game"""
        # For games more than 5 days out, use current conditions as estimate
        days_until_game = (game_datetime - datetime.now()).days
        
        if days_until_game > 5:
            return self.get_current_weather(home_team)
        else:
            # Get forecast and find closest time to game
            forecasts = self.get_forecast_weather(home_team)
            if not forecasts:
                return None
                
            # Find forecast closest to game time
            closest_forecast = min(forecasts, 
                                 key=lambda x: abs(datetime.fromisoformat(x["datetime"]) - game_datetime))
            return closest_forecast

def main():
    # You'll need to set your OpenWeatherMap API key
    api_key = os.getenv("OPENWEATHER_API_KEY", "YOUR_API_KEY_HERE")
    
    if api_key == "YOUR_API_KEY_HERE":
        print("Please set your OpenWeatherMap API key in the OPENWEATHER_API_KEY environment variable")
        print("Or replace 'YOUR_API_KEY_HERE' with your actual API key")
        print("\nGet a free API key at: https://openweathermap.org/api")
        return
    
    weather_fetcher = NFLWeatherFetcher(api_key)
    
    print("Fetching current weather for all NFL stadiums...")
    all_weather = weather_fetcher.get_all_current_weather()
    
    # Convert to DataFrame and save
    df = pd.DataFrame(all_weather)
    csv_filename = f"nfl_stadium_weather_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    df.to_csv(csv_filename, index=False)
    
    print(f"✅ Weather data saved to: {csv_filename}")
    print(f"📊 Fetched weather for {len(all_weather)} stadiums")
    
    # Show sample
    print("\nSample weather data:")
    print(df[['team', 'city', 'dome', 'temperature', 'wind_speed', 'conditions']].head(10))

if __name__ == "__main__":
    main()







