#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import requests
import json
from datetime import datetime, timezone, timedelta
import redis

# ENV VARS
ODDS_API_KEY = os.environ["ODDS_API_KEY"]
ODDS_API_BASE_URL = os.environ["ODDS_API_BASE_URL"]
UPSTASH_URL = os.environ.get("UPSTASH_REDIS_REST_URL")
UPSTASH_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN")

# Sportsbook name standardization
SPORTSBOOK_NAME_MAP = {
    "draftkings": "draftkings",
    "fanduel": "fanduel",
    "betmgm": "betmgm",
    "williamhill_us": "caesars",
    "espnbet": "espn bet",
    "fanatics": "fanatics",
    "hardrockbet": "hard rock bet",
    "betrivers": "betrivers",
    "novig": "novig",
    "ballybet": "bally bet",
    "pinnacle": "pinnacle"
}

# SETTINGS
SPORT_KEY = "americanfootball_nfl"
REDIS_SPORT_KEY = "nfl"  # Use shorter key for Redis consistency
SPORTSBOOKS = "draftkings,fanduel,betmgm,williamhill_us,espnbet,fanatics,hardrockbet,betrivers,novig,ballybet,pinnacle"
ODDS_FORMAT = "american"
REDIS_TTL = 21600  # 6 hours in seconds

# Initialize Redis client if available
redis_client = None
if UPSTASH_URL and UPSTASH_TOKEN:
    redis_client = redis.Redis(
        host=UPSTASH_URL.replace("https://", "").split(":")[0],
        port=6379,
        password=UPSTASH_TOKEN,
        ssl=True
    )
    print("Redis client initialized for game lines storage")

# Game market configuration based on game-markets.ts
GAME_MARKETS = {
    # Full Game Markets
    "h2h": {
        "label": "Moneyline",
        "description": "Pick the winner of the game",
        "market_type": "2_way",
        "has_alternates": False
    },
    "spreads": {
        "label": "Spread",
        "description": "Bet with a spread",
        "market_type": "spread",
        "has_alternates": True,
        "alternate_key": "alternate_spreads"
    },
    "totals": {
        "label": "Total Points",
        "description": "Combined points scored by both teams",
        "market_type": "total",
        "has_alternates": True,
        "alternate_key": "alternate_totals"
    },
    
    # 1st Half Markets
    "h2h_h1": {
        "label": "1st Half ML",
        "description": "Moneyline for first half",
        "market_type": "2_way",
        "has_alternates": False
    },
    "spreads_h1": {
        "label": "1st Half Spread",
        "description": "Point spread for first half",
        "market_type": "spread",
        "has_alternates": True,
        "alternate_key": "alternate_spreads_h1"
    },
    "totals_h1": {
        "label": "1st Half Total",
        "description": "Total points in first half",
        "market_type": "total",
        "has_alternates": True,
        "alternate_key": "alternate_totals_h1"
    },
    
    # 2nd Half Markets
    "h2h_h2": {
        "label": "2nd Half ML",
        "description": "Moneyline for second half",
        "market_type": "2_way",
        "has_alternates": False
    },
    "spreads_h2": {
        "label": "2nd Half Spread", 
        "description": "Point spread for second half",
        "market_type": "spread",
        "has_alternates": True,
        "alternate_key": "alternate_spreads_h2"
    },
    "totals_h2": {
        "label": "2nd Half Total",
        "description": "Total points in second half", 
        "market_type": "total",
        "has_alternates": True,
        "alternate_key": "alternate_totals_h2"
    },
    
    # 1st Quarter Markets
    "h2h_q1": {
        "label": "1st Quarter ML",
        "description": "Moneyline for first quarter",
        "market_type": "2_way",
        "has_alternates": False
    },
    "spreads_q1": {
        "label": "1st Quarter Spread",
        "description": "Point spread for first quarter",
        "market_type": "spread",
        "has_alternates": True,
        "alternate_key": "alternate_spreads_q1"
    },
    "totals_q1": {
        "label": "1st Quarter Total",
        "description": "Total points in first quarter",
        "market_type": "total",
        "has_alternates": True,
        "alternate_key": "alternate_totals_q1"
    },
    
    # 2nd Quarter Markets
    "h2h_q2": {
        "label": "2nd Quarter ML",
        "description": "Moneyline for second quarter",
        "market_type": "2_way", 
        "has_alternates": False
    },
    "spreads_q2": {
        "label": "2nd Quarter Spread",
        "description": "Point spread for second quarter",
        "market_type": "spread",
        "has_alternates": True,
        "alternate_key": "alternate_spreads_q2"
    },
    "totals_q2": {
        "label": "2nd Quarter Total",
        "description": "Total points in second quarter",
        "market_type": "total",
        "has_alternates": True,
        "alternate_key": "alternate_totals_q2"
    },
    
    # 3rd Quarter Markets
    "h2h_q3": {
        "label": "3rd Quarter ML",
        "description": "Moneyline for third quarter", 
        "market_type": "2_way",
        "has_alternates": False
    },
    "spreads_q3": {
        "label": "3rd Quarter Spread",
        "description": "Point spread for third quarter",
        "market_type": "spread",
        "has_alternates": True,
        "alternate_key": "alternate_spreads_q3"
    },
    "totals_q3": {
        "label": "3rd Quarter Total",
        "description": "Total points in third quarter",
        "market_type": "total",
        "has_alternates": True,
        "alternate_key": "alternate_totals_q3"
    },
    
    # 4th Quarter Markets
    "h2h_q4": {
        "label": "4th Quarter ML",
        "description": "Moneyline for fourth quarter",
        "market_type": "2_way",
        "has_alternates": False
    },
    "spreads_q4": {
        "label": "4th Quarter Spread",
        "description": "Point spread for fourth quarter", 
        "market_type": "spread",
        "has_alternates": True,
        "alternate_key": "alternate_spreads_q4"
    },
    "totals_q4": {
        "label": "4th Quarter Total",
        "description": "Total points in fourth quarter",
        "market_type": "total",
        "has_alternates": True,
        "alternate_key": "alternate_totals_q4"
    }
}

# Create a list of markets to request (base markets only; no alternates)
MARKETS = []
for market_key, market_info in GAME_MARKETS.items():
    MARKETS.append(market_key)
MARKETS = ",".join(MARKETS)

def get_base_market_key(market_key):
    """Get the base market key without alternate prefix"""
    if market_key.startswith("alternate_"):
        # Extract base market key (e.g., alternate_spreads -> spreads)
        return market_key.replace("alternate_", "")
    return market_key

def determine_primary_line(lines_data, has_alternates, market_type="spread"):
    """Determine primary line from all available lines"""
    if not lines_data:
        return None
    
    # For moneyline markets, return "0" since there's only one primary line
    if market_type == "2_way":
        return "0"
    
    # For spread and total markets, find the line with most sportsbook coverage
    line_book_counts = {}
    for line_key, line_data in lines_data.items():
        count = len(line_data.get("sportsbooks", {}))
        line_book_counts[line_key] = count
    
    # Return line with most sportsbook coverage
    if line_book_counts:
        most_common = max(line_book_counts.items(), key=lambda x: x[1])
        return most_common[0]  # This will be the numeric point value like "3.5"
    
    return None

def process_market_odds(market_data, market_info, home_team, away_team):
    """Process odds for a specific market type"""
    market_type = market_info["market_type"]
    odds_data = {
        "market_key": market_data["key"],
        "market_label": market_info["label"],
        "market_type": market_type,
        "description": market_info["description"],
        "has_alternates": market_info.get("has_alternates", False),
        "lines": {}
    }
    
    # Alternate markets are no longer processed; treating all as standard
    is_alternate = False
    
    for outcome in market_data.get("outcomes", []):
        # Map the raw sportsbook name to our standardized name
        raw_sportsbook = market_data["bookmaker"].lower()
        sportsbook = SPORTSBOOK_NAME_MAP.get(raw_sportsbook, raw_sportsbook)
        
        # Get team name from outcome
        team_name = outcome.get("name", "")
        
        # Get the point value for totals/spreads
        point = outcome.get("point")
        if point is None and market_type in ["spread", "total"]:
            # Try to get point from handicap
            point = outcome.get("handicap")
        
        # Format the line key based on the point value
        line_key = str(point) if point is not None else "0"
        
        # Initialize the line if it doesn't exist
        if line_key not in odds_data["lines"]:
            odds_data["lines"][line_key] = {
                "point": point,
                "sportsbooks": {}
            }
        
        # Get or create the sportsbook entry for this line
        if sportsbook not in odds_data["lines"][line_key]["sportsbooks"]:
            odds_data["lines"][line_key]["sportsbooks"][sportsbook] = {
                "is_standard": True
            }
        else:
            # Always mark as standard
            odds_data["lines"][line_key]["sportsbooks"][sportsbook]["is_standard"] = True
        
        # Add the outcome data
        if market_type == "total":
            # For totals, we need to organize by over/under
            side = outcome.get("name", "").lower()
            if side in ["over", "under"]:
                odds_data["lines"][line_key]["sportsbooks"][sportsbook][side] = {
                    "price": outcome.get("price"),
                    "link": outcome.get("link"),
                    "sid": outcome.get("sid")
                }
        elif market_type == "2_way":
            # For moneyline, organize by home/away team under each sportsbook
            team_key = "home_team" if team_name == home_team else "away_team"
            
            # Initialize team structure if it doesn't exist
            if team_key not in odds_data["lines"][line_key]["sportsbooks"][sportsbook]:
                odds_data["lines"][line_key]["sportsbooks"][sportsbook][team_key] = {}
            
            # Add the team's odds
            odds_data["lines"][line_key]["sportsbooks"][sportsbook][team_key] = {
                "price": outcome.get("price"),
                "link": outcome.get("link"),
                "sid": outcome.get("sid"),
                "team": team_name
            }
            
            # Make sure is_standard is set at the sportsbook level (prioritize standard markets)
            if not is_alternate:
                odds_data["lines"][line_key]["sportsbooks"][sportsbook]["is_standard"] = True
        else:
            # For spreads, store the team's odds directly
            existing_sportsbook = odds_data["lines"][line_key]["sportsbooks"][sportsbook]
            
            # Always standard
            is_standard_value = True
            
            odds_data["lines"][line_key]["sportsbooks"][sportsbook] = {
                "price": outcome.get("price"),
                "link": outcome.get("link"),
                "sid": outcome.get("sid"),
                "is_standard": is_standard_value,
                "team": team_name  # Add team name to the sportsbook entry
            }
    
    # Ensure all sportsbooks for its lines are marked standard
    for _line_key, _line_data in odds_data["lines"].items():
        for _sb_name, _sb_entry in _line_data["sportsbooks"].items():
            _sb_entry["is_standard"] = True

    return odds_data

def fetch_nfl_events():
    """Fetch upcoming NFL events from the odds API"""
    url = f"{ODDS_API_BASE_URL}/sports/{SPORT_KEY}/events?apiKey={ODDS_API_KEY}"
    response = requests.get(url)
    response.raise_for_status()
    return response.json()

def fetch_odds_for_event(event_id):
    """Fetch odds for a specific event"""
    url = f"{ODDS_API_BASE_URL}/sports/{SPORT_KEY}/events/{event_id}/odds"
    params = {
        "apiKey": ODDS_API_KEY,
        "markets": MARKETS,
        "oddsFormat": ODDS_FORMAT,
        "bookmakers": SPORTSBOOKS,
        "includeLinks": "true",  # Add this to get link values
        "includeSids": "true"    # Add this to get selection IDs
    }
    response = requests.get(url, params=params)
    response.raise_for_status()
    return response.json()

def process_event_odds(event_odds):
    """Process all markets for an event"""
    vendor_event_id = event_odds.get("id")
    home_team = event_odds.get("home_team")
    away_team = event_odds.get("away_team")
    commence_time = event_odds.get("commence_time")
    
    print(f"Processing event {vendor_event_id}: {away_team} @ {home_team}")
    
    processed_markets = {}
    
    for bookmaker in event_odds.get("bookmakers", []):
        sportsbook = bookmaker.get("title", "").lower()
        
        for market in bookmaker.get("markets", []):
            market_key = market.get("key")
            base_market_key = get_base_market_key(market_key)
            
            # Skip if not in our defined markets
            if base_market_key not in GAME_MARKETS:
                continue
            # Skip alternate markets entirely
            if market_key.startswith("alternate_"):
                continue
            
            market_info = GAME_MARKETS[base_market_key]
            
            # Add bookmaker info to market data for processing
            market["bookmaker"] = sportsbook
            
            if base_market_key not in processed_markets:
                processed_markets[base_market_key] = process_market_odds(market, market_info, home_team, away_team)
            else:
                # Merge the lines data
                market_odds = process_market_odds(market, market_info, home_team, away_team)
                for line_key, line_data in market_odds["lines"].items():
                    if line_key not in processed_markets[base_market_key]["lines"]:
                        processed_markets[base_market_key]["lines"][line_key] = line_data
                    else:
                        # Merge sportsbook data for existing lines with standard-over-alternate precedence
                        existing_line = processed_markets[base_market_key]["lines"][line_key]
                        for sb_name, new_sb_entry in line_data["sportsbooks"].items():
                            existing_sb_entry = existing_line["sportsbooks"].get(sb_name)
                            if not existing_sb_entry:
                                # No existing sportsbook entry, just add
                                existing_line["sportsbooks"][sb_name] = new_sb_entry
                                continue

                            # Determine flags
                            existing_is_standard = existing_sb_entry.get("is_standard", False)
                            new_is_standard = new_sb_entry.get("is_standard", False)

                            # If we already have a standard entry and new is alternate, keep existing but merge nested selections
                            if existing_is_standard and not new_is_standard:
                                if market_info["market_type"] == "total":
                                    # Merge over/under without downgrading flag
                                    for side in ["over", "under"]:
                                        if side in new_sb_entry:
                                            existing_sb_entry[side] = new_sb_entry[side]
                                elif market_info["market_type"] == "2_way":
                                    # Merge home/away selections
                                    for team_key in ["home_team", "away_team"]:
                                        if team_key in new_sb_entry:
                                            existing_sb_entry[team_key] = new_sb_entry[team_key]
                                # Ensure flag stays True
                                existing_sb_entry["is_standard"] = True
                                continue

                            # Otherwise, favor the new entry (especially if it's standard), but always OR the flag
                            if market_info["market_type"] == "total":
                                merged = {**existing_sb_entry, **new_sb_entry}
                                merged["is_standard"] = existing_is_standard or new_is_standard
                                existing_line["sportsbooks"][sb_name] = merged
                            elif market_info["market_type"] == "2_way":
                                # Keep structure but update selections and flag
                                merged = dict(existing_sb_entry)
                                for team_key in ["home_team", "away_team"]:
                                    if team_key in new_sb_entry:
                                        merged[team_key] = new_sb_entry[team_key]
                                # Copy other top-level fields if present
                                for k in ["price", "link", "sid", "team"]:
                                    if k in new_sb_entry:
                                        merged[k] = new_sb_entry[k]
                                merged["is_standard"] = existing_is_standard or new_is_standard
                                existing_line["sportsbooks"][sb_name] = merged
                            else:
                                # Spreads: flat structure; merge and preserve True if any is standard
                                merged = {**existing_sb_entry, **new_sb_entry}
                                merged["is_standard"] = existing_is_standard or new_is_standard
                                existing_line["sportsbooks"][sb_name] = merged

                        # If this current market is a standard market (not alternate), enforce flag to True
                        if not market.get("key", "").startswith("alternate_"):
                            for sb_name in line_data["sportsbooks"].keys():
                                if sb_name in existing_line["sportsbooks"]:
                                    existing_line["sportsbooks"][sb_name]["is_standard"] = True
    
    # Add primary line detection for each market
    for market_key, market_data in processed_markets.items():
        market_data["primary_line"] = determine_primary_line(
            market_data["lines"],
            market_data["has_alternates"],
            market_data["market_type"]
        )
    
    return {
        "event_id": vendor_event_id,
        "sport_key": SPORT_KEY,
        "home_team": home_team,
        "away_team": away_team,
        "commence_time": commence_time,
        "last_update": datetime.now(timezone.utc).isoformat(),
        "markets": processed_markets
    }

def store_odds_in_redis(event_data):
    """Store processed odds in Redis with TTL"""
    if not redis_client:
        print("WARNING: No Redis client available, skipping storage")
        return
        
    event_id = event_data["event_id"]
    
    # Store each market separately
    for market_key, market_data in event_data["markets"].items():
        redis_key = f"odds:{REDIS_SPORT_KEY}:{event_id}:{market_key}"
        
        # Add event metadata to market data
        market_data.update({
            "event_id": event_id,
            "sport_key": event_data["sport_key"],
            "home_team": event_data["home_team"],
            "away_team": event_data["away_team"],
            "commence_time": event_data["commence_time"],
            "last_update": event_data["last_update"]
        })
        
        try:
            redis_client.setex(
                redis_key,
                REDIS_TTL,
                json.dumps(market_data)
            )
            print(f"✅ Stored Redis odds: {redis_key}")
        except Exception as e:
            print(f"❌ Redis storage error for {redis_key}: {e}")

def main():
    print("STARTING NFL game lines import...")
    
    # Fetch upcoming events
    events = fetch_nfl_events()
    print(f"FETCHED: {len(events)} total events from API")
    
    now = datetime.now(timezone.utc)
    print(f"CURRENT TIME: {now.isoformat()}")
    
    # Debug: Show first few events and their times
    if events:
        print("SAMPLE EVENTS:")
        for i, event in enumerate(events[:3]):
            commence_time = event.get("commence_time", "")
            print(f"  {i+1}. {event.get('away_team', '')} @ {event.get('home_team', '')} - {commence_time}")
    
    # Filter for events within next 7 days (more flexible during offseason)
    future_events = [
        e for e in events
        if now <= datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00")) <= now + timedelta(days=7)
    ]
    
    # If no events in next 7 days, process all available events (useful during offseason testing)
    if not future_events and events:
        print("⚠️ No events in next 7 days, processing all available events for testing...")
        future_events = events[:5]  # Limit to first 5 for testing
        
    print(f"TARGET: Processing {len(future_events)} upcoming events")
    
    success_count = 0
    
    for i, event in enumerate(future_events, 1):
        try:
            print(f"[{i}/{len(future_events)}] Processing event {event['id']}...")
            
            # Fetch odds for this event
            event_odds = fetch_odds_for_event(event["id"])
            
            # Process odds data
            processed_data = process_event_odds(event_odds)
            
            # Store in Redis
            store_odds_in_redis(processed_data)
            
            success_count += 1
            
        except Exception as e:
            print(f"WARNING: Failed to process event {event['id']}: {e}")
    
    print(f"COMPLETED! Processed {success_count}/{len(future_events)} events")

if __name__ == "__main__":
    main() 