#!/usr/bin/env python3
"""
NFL Schedule Ingestor for OddsBlaze
Fetches game schedule and stores in Redis for frontend filters.
Runs daily to update upcoming games.
"""

import os
import json
import time
import argparse
from datetime import datetime, timezone
from typing import Dict, Any, List

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from loguru import logger
from dotenv import load_dotenv

from common.player_resolver import redis_client

# --------------- Config ---------------
logger.add("/opt/oddsmash/logs/nfl_schedule.log", rotation="10 MB", retention="30 days")
load_dotenv("/opt/oddsmash/.env", override=False)

SPORT_CODE = "nfl"
ODDSBLAZE_API_BASE = os.getenv("ODDSBLAZE_API_BASE", "https://api.oddsblaze.com/v2")
ODDSBLAZE_API_KEY = os.environ["ODDSBLAZE_API_KEY"]
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "15"))

def build_session() -> requests.Session:
    """Build HTTP session with retries and compression."""
    s = requests.Session()
    
    retry_strategy = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
    )
    adapter = HTTPAdapter(max_retries=retry_strategy)
    s.mount("http://", adapter)
    s.mount("https://", adapter)
    
    s.headers.update({
        "Accept": "application/json",
        "Accept-Encoding": "gzip, deflate",
        "User-Agent": "OddSmash-Schedule/1.0"
    })
    
    return s

SESSION = build_session()

def fetch_nfl_schedule() -> Dict[str, Any]:
    """Fetch NFL schedule from OddsBlaze."""
    url = f"{ODDSBLAZE_API_BASE}/schedule/{SPORT_CODE}.json"
    params = {"key": ODDSBLAZE_API_KEY}
    
    try:
        logger.info("Fetching NFL schedule from OddsBlaze...")
        resp = SESSION.get(url, params=params, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        
        logger.info(f"Successfully fetched schedule: {len(data.get('events', []))} events")
        return data
        
    except requests.RequestException as e:
        logger.error(f"Failed to fetch NFL schedule: {e}")
        raise
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JSON response: {e}")
        raise

def process_schedule_data(schedule_data: Dict[str, Any]) -> Dict[str, Any]:
    """Process and normalize schedule data."""
    if not schedule_data or "events" not in schedule_data:
        logger.warning("No events found in schedule data")
        return {"games": [], "metadata": {}}
    
    events = schedule_data["events"]
    now = datetime.now(timezone.utc)
    
    # Separate live and upcoming games
    live_games = []
    upcoming_games = []
    
    for event in events:
        # Parse event date
        try:
            event_date = datetime.fromisoformat(event["date"].replace("Z", "+00:00"))
        except (ValueError, KeyError):
            logger.warning(f"Invalid date for event {event.get('id', 'unknown')}")
            continue
            
        is_live = event.get("live", False)
        
        # Normalize team data
        teams = event.get("teams", {})
        home_team = teams.get("home", {})
        away_team = teams.get("away", {})
        
        game_data = {
            "id": event["id"],
            "home": {
                "id": home_team.get("id", ""),
                "name": home_team.get("name", ""),
                "abbr": home_team.get("abbreviation", "")
            },
            "away": {
                "id": away_team.get("id", ""),
                "name": away_team.get("name", ""),
                "abbr": away_team.get("abbreviation", "")
            },
            "start": event["date"],
            "live": is_live,
            "week": _calculate_nfl_week(event_date),
            "day_of_week": event_date.strftime("%A"),
            "time_slot": _get_time_slot(event_date)
        }
        
        if is_live:
            live_games.append(game_data)
        else:
            upcoming_games.append(game_data)
    
    # Sort by start time
    live_games.sort(key=lambda g: g["start"])
    upcoming_games.sort(key=lambda g: g["start"])
    
    # Build metadata
    metadata = {
        "updated_at": int(time.time()),
        "updated_iso": schedule_data.get("updated", ""),
        "league": schedule_data.get("league", {}),
        "total_games": len(events),
        "live_games": len(live_games),
        "upcoming_games": len(upcoming_games),
        "next_game": upcoming_games[0] if upcoming_games else None
    }
    
    return {
        "live_games": live_games,
        "upcoming_games": upcoming_games,
        "metadata": metadata
    }

def _calculate_nfl_week(game_date: datetime) -> int:
    """Calculate NFL week number (simplified)."""
    # NFL Week 1 typically starts first Thursday after Labor Day
    # This is a simplified calculation - you may want to refine this
    year = game_date.year
    season_start = datetime(year, 9, 1, tzinfo=timezone.utc)  # Rough season start
    
    # Calculate weeks since season start
    days_diff = (game_date - season_start).days
    week = max(1, (days_diff // 7) + 1)
    
    # Cap at 18 weeks (17 regular season + 1 for playoffs)
    return min(week, 18)

def _get_time_slot(game_date: datetime) -> str:
    """Get readable time slot for game."""
    hour = game_date.hour
    
    if hour < 14:  # Before 2 PM ET
        return "Early"
    elif hour < 18:  # 2-6 PM ET  
        return "Afternoon"
    elif hour < 22:  # 6-10 PM ET
        return "Prime Time"
    else:
        return "Late Night"

def store_schedule_data(processed_data: Dict[str, Any]):
    """Store schedule data in Redis."""
    r = redis_client()
    
    # TTL settings
    live_ttl = 300  # 5 minutes for live games
    upcoming_ttl = 86400  # 24 hours for upcoming games
    
    try:
        with r.pipeline() as pipe:
            # Store live games
            if processed_data["live_games"]:
                live_payload = {
                    "updated_at": processed_data["metadata"]["updated_at"],
                    "games": processed_data["live_games"]
                }
                live_key = f"schedule:{SPORT_CODE}:games:live"
                pipe.setex(live_key, live_ttl, json.dumps(live_payload, separators=(",", ":")))
                logger.info(f"Stored {len(processed_data['live_games'])} live games")
            
            # Store upcoming games
            if processed_data["upcoming_games"]:
                upcoming_payload = {
                    "updated_at": processed_data["metadata"]["updated_at"],
                    "games": processed_data["upcoming_games"]
                }
                upcoming_key = f"schedule:{SPORT_CODE}:games:upcoming"
                pipe.setex(upcoming_key, upcoming_ttl, json.dumps(upcoming_payload, separators=(",", ":")))
                logger.info(f"Stored {len(processed_data['upcoming_games'])} upcoming games")
            
            # Store metadata
            metadata_key = f"schedule:{SPORT_CODE}:metadata"
            pipe.setex(metadata_key, upcoming_ttl, json.dumps(processed_data["metadata"], separators=(",", ":")))
            
            # Store combined view (for easy frontend access)
            combined_payload = {
                "updated_at": processed_data["metadata"]["updated_at"],
                "live_games": processed_data["live_games"],
                "upcoming_games": processed_data["upcoming_games"],
                "metadata": processed_data["metadata"]
            }
            combined_key = f"schedule:{SPORT_CODE}:all"
            pipe.setex(combined_key, upcoming_ttl, json.dumps(combined_payload, separators=(",", ":")))
            
            # Execute pipeline
            pipe.execute()
            
        logger.info("Successfully stored all schedule data to Redis")
        
    except Exception as e:
        logger.error(f"Failed to store schedule data: {e}")
        raise

def run_schedule_ingestion():
    """Main schedule ingestion function."""
    logger.info("Starting NFL schedule ingestion")
    
    try:
        # Fetch schedule from OddsBlaze
        schedule_data = fetch_nfl_schedule()
        
        # Process and normalize data
        processed_data = process_schedule_data(schedule_data)
        
        # Store in Redis
        store_schedule_data(processed_data)
        
        # Summary
        metadata = processed_data["metadata"]
        logger.info(f"Schedule ingestion completed successfully:")
        logger.info(f"  Total games: {metadata['total_games']}")
        logger.info(f"  Live games: {metadata['live_games']}")
        logger.info(f"  Upcoming games: {metadata['upcoming_games']}")
        
        if metadata.get("next_game"):
            next_game = metadata["next_game"]
            logger.info(f"  Next game: {next_game['away']['abbr']} @ {next_game['home']['abbr']} at {next_game['start']}")
            
    except Exception as e:
        logger.error(f"Schedule ingestion failed: {e}")
        raise

def main():
    """Entry point with argument parsing."""
    parser = argparse.ArgumentParser(description="NFL Schedule Ingestor")
    parser.add_argument("--test", action="store_true", help="Test mode - single run")
    parser.add_argument("--verbose", "-v", action="store_true", help="Verbose logging")
    
    args = parser.parse_args()
    
    if args.verbose:
        logger.remove()
        logger.add("/opt/oddsmash/logs/nfl_schedule.log", rotation="10 MB", retention="30 days", level="DEBUG")
        logger.add(lambda msg: print(msg, end=""), level="DEBUG")
    
    if args.test:
        logger.info("Running in test mode")
    
    run_schedule_ingestion()

if __name__ == "__main__":
    main()
