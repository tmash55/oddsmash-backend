"""
Enhancement to add dedicated games index to OddsBlaze ingestor.
Add this function to ingestor_nfl_oddsblaze.py
"""

def store_games_index(ing: BaseIngestor, all_events_info: Dict[str, Dict], scope: str = "pregame"):
    """Store a lightweight games index for frontend filters."""
    if not all_events_info:
        return
        
    # Build games list with essential info
    games = []
    for event_id, event_info in all_events_info.items():
        if event_info.get("live") == (scope == "live"):  # Match scope
            games.append({
                "id": event_id,
                "home": {
                    "abbr": event_info["home"]["abbr"],
                    "name": event_info["home"]["name"]
                },
                "away": {
                    "abbr": event_info["away"]["abbr"], 
                    "name": event_info["away"]["name"]
                },
                "start": event_info["start"],
                "live": event_info["live"]
            })
    
    # Sort by start time
    games.sort(key=lambda g: g["start"])
    
    # Create payload
    games_payload = {
        "updated_at": int(time.time()),
        "games": games
    }
    
    # Store in Redis
    with ing.pipeline() as pipe:
        key = f"idx:{SPORT_CODE}:games:{scope}"
        payload_json = json.dumps(games_payload, separators=(",", ":"))
        
        ttl = 90 if scope == "live" else 1800  # Match other TTLs
        pipe.setex(key, ttl, payload_json)
        
        logger.debug(f"Stored games index: {key} ({len(games)} games, {len(payload_json)} bytes)")

# Add this to the main run_ingestion() function after storing other keys:
# 4. Games index (for frontend filters)
# store_games_index(ing, all_events_info, scope=scope)





