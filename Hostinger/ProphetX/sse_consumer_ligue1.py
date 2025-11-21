#!/usr/bin/env python3
"""
France Ligue 1 SSE Consumer for OddsBlaze Push Feed (Granular Key Architecture)

Key Structure: odds:{sport}:{event_id}:{market}:{book}
Each key contains all selections for that event/market/book combination.

Usage:
    python sse_consumer_ligue1.py
    python sse_consumer_ligue1.py --flush-interval 10
    python sse_consumer_ligue1.py --dry-run --debug
"""

import os
import sys
import json
import time
import redis
import hashlib
import argparse
import logging
import threading
from datetime import datetime, timezone
from typing import Dict, Any, Optional, Set
from dotenv import load_dotenv

# SSE client - install with: pip install sseclient
import sseclient
import requests

# =============================================================================
# Configuration
# =============================================================================

load_dotenv()

SPORT = "soccer_ligue1"  # Internal sport name
LEAGUE = "france-ligue-1"  # OddsBlaze league slug

# SSE Stream URL
STREAM_BASE_URL = "https://stream.oddsblaze.com/"
ODDSBLAZE_STREAM_KEY = os.environ["ODDSBLAZE_STREAM_KEY"]

# Redis configuration (Upstash)
UPSTASH_URL = os.environ.get("UPSTASH_REDIS_REST_URL", "")
UPSTASH_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")

# Parse Upstash URL to get host
REDIS_HOST = UPSTASH_URL.replace("https://", "").split(":")[0] if UPSTASH_URL else "localhost"
REDIS_PORT = 6379
REDIS_PASSWORD = UPSTASH_TOKEN if UPSTASH_TOKEN else None

# Key patterns
KEY_PREFIX = f"odds:{SPORT}"
EVENTS_KEY_PREFIX = f"events:{SPORT}"
ACTIVE_EVENTS_KEY = f"active_events:{SPORT}"
UPDATE_CHANNEL = f"odds_updates:{SPORT}"

# Excluded sportsbooks (regional variants we don't need - reduces Redis usage)
EXCLUDED_BOOKS = {
    "betmgm-michigan", "betmgm-arizona", "betmgm-colorado", "betmgm-new-jersey",
    "betmgm-pennsylvania", "betmgm-virginia", "betmgm-west-virginia", "betmgm-indiana",
    "betmgm-iowa", "betmgm-louisiana", "betmgm-tennessee", "betmgm-wyoming",
    "hard-rock-indiana", "hard-rock-illinois", "hard-rock-arizona", "hard-rock-virginia",
    "hard-rock-tennessee", "hard-rock-ohio",
    "fanduel-michigan", "fanduel-arizona",
    "draftkings-michigan", "draftkings-arizona",
    "caesars-michigan", "caesars-arizona", "caesars-virginia",
}

# TTL settings (seconds)
KEY_TTL_PREGAME = 86400  # 24 hours for pregame
KEY_TTL_LIVE = 3600      # 1 hour for live events

# Flush settings
DEFAULT_FLUSH_INTERVAL = 10  # Seconds between Redis flushes

# Reconnection settings
INITIAL_RETRY_DELAY = 5
MAX_RETRY_DELAY = 60
RETRY_MULTIPLIER = 2

# Logging setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger(__name__)

# =============================================================================
# Market Mapping (OddsBlaze market names -> our internal names)
# =============================================================================

MARKET_MAP = {
    # Match Result (3-way Moneyline)
    "Full Time Result": "match_result_3way",
    "Match Result": "match_result_3way",
    "1x2": "match_result_3way",
    "Moneyline": "match_result_3way",
    "Moneyline 3-Way": "match_result_3way",
    "1st Half Moneyline 3-Way": "1h_moneyline_3way",
    "2nd Half Moneyline 3-Way": "2h_moneyline_3way",
    
    # Totals
    "Total Goals": "match_total_goals",
    "Over/Under": "match_total_goals",
    "Alternative Total Goals": "match_total_goals_alt",
    "1st Half Total Goals": "1h_total_goals",
    "2nd Half Total Goals": "2h_total_goals",
    "Home Team Total Goals": "home_team_total_goals",
    "Away Team Total Goals": "away_team_total_goals",
    
    # Both Teams to Score
    "Both Teams To Score": "both_teams_to_score",
    "BTTS": "both_teams_to_score",
    "1st Half Both Teams To Score": "1h_both_teams_to_score",
    
    # Double Chance
    "Double Chance": "double_chance",
    
    # Draw No Bet
    "Draw No Bet": "draw_no_bet",
    "1st Half Draw No Bet": "1h_draw_no_bet",
    
    # Correct Score
    "Correct Score": "correct_score",

    # Handicaps
    "Handicap": "match_handicap",
    "1st Half Handicap": "1h_handicap",
    
    # Half Time / Full Time
    "Half Time / Full Time": "ht_ft",
    "HT/FT": "ht_ft",

    # Team To Score Order (3-way)
    "First Team To Score 3-Way": "first_team_to_score_3way",
    "Second Team To Score 3-Way": "second_team_to_score_3way",
    "Third Team To Score 3-Way": "third_team_to_score_3way",
    "Fourth Team To Score 3-Way": "fourth_team_to_score_3way",
    "Fifth Team To Score 3-Way": "fifth_team_to_score_3way",
    "Last Team To Score 3-Way": "last_team_to_score_3way",
    "1st Half First Team To Score 3-Way": "1h_first_team_to_score_3way",
    "2nd Half First Team To Score 3-Way": "2h_first_team_to_score_3way",
    
    # Goalscorers
    "Anytime Goalscorer": "player_anytime_goal",
    "First Goalscorer": "player_first_goal",
    "Last Goalscorer": "player_last_goal",
    "Player To Score 2+ Goals": "player_2_goals",
    "Player To Score Hat Trick": "player_hat_trick",
    
    # Assists
    "Player To Assist": "player_anytime_assist",
    "Anytime Assist": "player_anytime_assist",
    
    # Shots
    "Player Shots On Target": "player_shots_on_target",
    "Player Shots": "player_shots",
    
    # Cards
    "Player To Be Booked": "player_card",
    "Player To Be Sent Off": "player_red_card",
    
    # Corners
    "Total Corners": "match_corners",
    "Corner Match Bet": "match_corners_hcp",
    "1st Half Total Corners Odd/Even": "1h_total_corners_odd_even",
    "2nd Half Total Corners Odd/Even": "2h_total_corners_odd_even",
    
    # Half Markets
    "Half Time Result": "half_time_result",
    "First Half Goals": "half_time_goals",
    "Goal In Both Halves": "goal_in_both_halves",
}

# =============================================================================
# Utility Functions
# =============================================================================

def american_to_decimal(american: str) -> float:
    """Convert American odds to decimal odds."""
    try:
        odds = int(american.replace("+", ""))
        if odds > 0:
            return round(1 + (odds / 100), 4)
        else:
            return round(1 + (100 / abs(odds)), 4)
    except (ValueError, TypeError):
        return 0.0


def normalize_market(raw_market: str) -> str:
    """
    Normalize OddsBlaze market name to our internal format.
    If market is in MARKET_MAP, use the normalized name.
    Otherwise, create a normalized key from the raw market name.
    """
    if raw_market in MARKET_MAP:
        return MARKET_MAP[raw_market]
    
    normalized = raw_market.lower().replace(" ", "_").replace("-", "_")
    normalized = "".join(c for c in normalized if c.isalnum() or c == "_")
    return normalized


def normalize_book(raw_book: str) -> str:
    """Normalize sportsbook name to lowercase."""
    return raw_book.lower().replace(" ", "-").replace("_", "-")


def make_selection_key(player_name: str, side: str, line: float) -> str:
    """Create a selection key for hash field: player|side|line"""
    # Normalize player name: lowercase, replace spaces with underscores
    normalized_name = player_name.lower().replace(" ", "_").replace(".", "").replace("'", "").replace("-", "_")
    return f"{normalized_name}|{side}|{line}"


def make_redis_key(event_id: str, market: str, book: str) -> str:
    """Create Redis key: odds:{sport}:{event_id}:{market}:{book}"""
    return f"{KEY_PREFIX}:{event_id}:{market}:{book}"


def compute_checksum(data: dict) -> str:
    """Compute MD5 checksum for change detection."""
    return hashlib.md5(json.dumps(data, sort_keys=True).encode()).hexdigest()


# =============================================================================
# State Manager - Granular Key Architecture
# =============================================================================

class GranularStateManager:
    """
    Manages odds state with granular keys:
    odds:{sport}:{event_id}:{market}:{book}
    
    Each key contains all selections for that event/market/book.
    Buffers updates and flushes to Redis in batches.
    """
    
    def __init__(self):
        # In-memory state: redis_key -> {selection_key: selection_data}
        self.keys: Dict[str, Dict[str, dict]] = {}
        
        # Checksums for change detection: redis_key -> checksum
        self.checksums: Dict[str, str] = {}
        
        # Dirty keys that need to be written
        self.dirty_keys: Set[str] = set()
        
        # Event metadata: event_id -> {is_live, teams, date}
        self.events: Dict[str, dict] = {}
        
        # Dirty events that need metadata written
        self.dirty_events: Set[str] = set()
        
        # Event checksums for change detection
        self.event_checksums: Dict[str, str] = {}
        
        # Reverse lookup: odd_id -> (redis_key, selection_key, player_name, market, event_id, book)
        self.odd_id_lookup: Dict[str, tuple] = {}
        
        # Lock for thread safety
        self.lock = threading.Lock()
        
        # Stats
        self.total_flushes = 0
        self.total_commands = 0
        self.total_keys = 0
    
    def update_selection(
        self,
        event_id: str,
        market: str,
        book: str,
        selection_key: str,
        selection_data: dict,
        event_meta: dict
    ) -> bool:
        """
        Update a single selection within an event/market/book key.
        Returns True if the key was marked dirty.
        """
        redis_key = make_redis_key(event_id, market, book)
        
        with self.lock:
            # Initialize key if needed
            if redis_key not in self.keys:
                self.keys[redis_key] = {}
            
            # Update selection
            self.keys[redis_key][selection_key] = selection_data
            
            # Store/update event metadata
            existing_event = self.events.get(event_id, {})
            if existing_event != event_meta:
                self.events[event_id] = event_meta
                self.dirty_events.add(event_id)
            
            # Mark as dirty
            self.dirty_keys.add(redis_key)
            
            return True
    
    def remove_selection(
        self,
        event_id: str,
        market: str,
        book: str,
        selection_key: str
    ) -> bool:
        """
        Remove a selection from the key (called when locked=true).
        Returns True if something was removed.
        """
        redis_key = make_redis_key(event_id, market, book)
        removed = False
        
        with self.lock:
            if redis_key in self.keys and selection_key in self.keys[redis_key]:
                del self.keys[redis_key][selection_key]
                self.dirty_keys.add(redis_key)
                removed = True
        
        return removed
    
    def register_odd_id(self, odd_id: str, event_id: str, market: str, book: str, selection_key: str, player_name: str):
        """Register an odd ID for reverse lookup."""
        if not odd_id:
            return
        redis_key = make_redis_key(event_id, market, book)
        with self.lock:
            self.odd_id_lookup[odd_id] = (redis_key, selection_key, player_name, market, event_id, book)
    
    def remove_by_odd_id(self, odd_id: str) -> bool:
        """Remove a selection by its odd ID (used when locked=true arrives with minimal data)."""
        if not odd_id:
            return False
        with self.lock:
            if odd_id not in self.odd_id_lookup:
                return False
            redis_key, selection_key, player_name, market, event_id, book = self.odd_id_lookup[odd_id]
            removed = False
            if redis_key in self.keys and selection_key in self.keys[redis_key]:
                del self.keys[redis_key][selection_key]
                self.dirty_keys.add(redis_key)
                removed = True
                logger.debug(f"Removed locked selection: {selection_key}")
            del self.odd_id_lookup[odd_id]
            return removed
    
    def clear_stale_player_lines(self, event_id: str, market: str, book: str, player_name: str, side: str, new_line: float) -> int:
        """Clear OLD main line when NEW main line arrives (preserves alternate lines)."""
        redis_key = make_redis_key(event_id, market, book)
        removed = 0
        player_lower = player_name.lower().replace(" ", "_").replace(".", "").replace("'", "")
        side_lower = side.lower()
        with self.lock:
            if redis_key not in self.keys:
                return 0
            keys_to_remove = []
            for sel_key in list(self.keys[redis_key].keys()):
                parts = sel_key.split("|")
                if len(parts) >= 3:
                    sel_player, sel_side = parts[0], parts[1]
                    try:
                        sel_line = float(parts[2])
                    except ValueError:
                        continue
                    if sel_player == player_lower and sel_side == side_lower and sel_line != new_line:
                        # Only remove if ALSO marked as main=true (preserve alternates)
                        selection_data = self.keys[redis_key].get(sel_key, {})
                        if selection_data.get("main", False):
                            keys_to_remove.append(sel_key)
            for sel_key in keys_to_remove:
                del self.keys[redis_key][sel_key]
                removed += 1
                logger.debug(f"Removed old main line: {sel_key} → new main is {new_line}")
            if removed > 0:
                self.dirty_keys.add(redis_key)
        return removed
    
    def clear_all_book_keys(self, book: str) -> int:
        """
        Clear ALL keys for a specific sportsbook across ALL events.
        Called when receiving a league-wide "locked" event from the vendor.
        """
        cleared = 0
        suffix = f":{book}"
        
        with self.lock:
            keys_to_clear = [k for k in self.keys.keys() if k.endswith(suffix)]
            
            for redis_key in keys_to_clear:
                if self.keys[redis_key]:
                    for odd_id in list(self.odd_id_lookup.keys()):
                        lookup_data = self.odd_id_lookup.get(odd_id)
                        if lookup_data and lookup_data[0] == redis_key:
                            del self.odd_id_lookup[odd_id]
                    
                    self.keys[redis_key] = {}
                    self.dirty_keys.add(redis_key)
                    cleared += 1
        
        return cleared
    
    def clear_book_event_markets(self, event_id: str, book: str) -> int:
        """
        Clear ALL selections for a specific book/event combination.
        Called before processing a snapshot event to ensure stale lines are removed.
        
        This handles the case where a line MOVES (e.g., 8.5 → 10.5) but the vendor
        doesn't send locked=true for the old line.
        
        Returns number of keys cleared.
        """
        cleared = 0
        prefix = f"odds:{SPORT}:{event_id}:"
        suffix = f":{book}"
        
        with self.lock:
            keys_to_clear = [
                k for k in self.keys.keys()
                if k.startswith(prefix) and k.endswith(suffix)
            ]
            
            for redis_key in keys_to_clear:
                if self.keys[redis_key]:
                    self.keys[redis_key] = {}
                    self.dirty_keys.add(redis_key)
                    cleared += 1
        
        return cleared
    
    def flush_to_redis(self, redis_client: redis.Redis, dry_run: bool = False) -> int:
        """
        Flush all dirty keys and events to Redis.
        Only writes keys that have actually changed (checksum comparison).
        Returns number of commands executed.
        """
        with self.lock:
            if not self.dirty_keys and not self.dirty_events:
                return 0
            
            keys_to_flush = list(self.dirty_keys)
            events_to_flush = list(self.dirty_events)
            self.dirty_keys.clear()
            self.dirty_events.clear()
        
        if dry_run:
            logger.info(f"[DRY-RUN] Would flush {len(keys_to_flush)} keys, {len(events_to_flush)} events")
            return 0
        
        try:
            pipe = redis_client.pipeline(transaction=False)
            commands = 0
            keys_written = 0
            events_written = 0
            updated_keys = []
            
            # ===== Flush odds keys =====
            for redis_key in keys_to_flush:
                key_data = self.keys.get(redis_key, {})
                if not key_data:
                    continue
                
                # Compute checksum
                new_checksum = compute_checksum(key_data)
                
                # Skip if unchanged
                if self.checksums.get(redis_key) == new_checksum:
                    continue
                
                # Determine TTL based on event status
                event_id = redis_key.split(":")[2]  # odds:nba:EVENT_ID:market:book
                event_meta = self.events.get(event_id, {})
                ttl = KEY_TTL_LIVE if event_meta.get("is_live") else KEY_TTL_PREGAME
                
                # Write entire hash as JSON (more efficient than HSET per field)
                pipe.setex(redis_key, ttl, json.dumps(key_data))
                commands += 1
                keys_written += 1
                
                # Update checksum
                self.checksums[redis_key] = new_checksum
                updated_keys.append(redis_key)
            
            # ===== Flush event metadata =====
            for event_id in events_to_flush:
                event_meta = self.events.get(event_id, {})
                if not event_meta:
                    continue
                
                # Compute checksum
                new_checksum = compute_checksum(event_meta)
                
                # Skip if unchanged
                if self.event_checksums.get(event_id) == new_checksum:
                    continue
                
                # Create event key: events:nba:{event_id}
                event_key = f"{EVENTS_KEY_PREFIX}:{event_id}"
                ttl = KEY_TTL_LIVE if event_meta.get("is_live") else KEY_TTL_PREGAME
                
                # Write event metadata
                pipe.setex(event_key, ttl, json.dumps(event_meta))
                commands += 1
                events_written += 1
                
                # Add to active events index
                pipe.sadd(ACTIVE_EVENTS_KEY, event_id)
                commands += 1
                
                # Update checksum
                self.event_checksums[event_id] = new_checksum
            
            # Set TTL on active events key (reset on each flush)
            if events_written > 0:
                pipe.expire(ACTIVE_EVENTS_KEY, KEY_TTL_PREGAME)
                commands += 1
            
            # Publish update notification
            if updated_keys:
                update_msg = json.dumps({
                    "type": "update",
                    "keys": updated_keys[:50],  # Limit message size
                    "count": len(updated_keys),
                    "events_updated": events_written,
                    "timestamp": datetime.now(timezone.utc).isoformat()
                })
                pipe.publish(UPDATE_CHANNEL, update_msg)
                commands += 1
            
            # Execute pipeline
            pipe.execute()
            
            self.total_flushes += 1
            self.total_commands += commands
            self.total_keys = len(self.keys)
            
            if events_written > 0:
                logger.debug(f"📅 Wrote {events_written} event metadata records")
            
            return commands
            
        except Exception as e:
            logger.error(f"Redis flush error: {e}")
            # Re-add to dirty set for next attempt
            with self.lock:
                self.dirty_keys.update(keys_to_flush)
                self.dirty_events.update(events_to_flush)
            return 0
    
    def cleanup_stale_live_selections(self, max_age_seconds: int = 180) -> int:
        """
        Remove stale selections from LIVE games only.
        
        ONLY affects live games - pregame odds are NOT touched.
        """
        now = datetime.now(timezone.utc)
        removed = 0
        
        with self.lock:
            for redis_key, selections in list(self.keys.items()):
                parts = redis_key.split(":")
                if len(parts) < 3:
                    continue
                event_id = parts[2]
                
                event_meta = self.events.get(event_id, {})
                if not event_meta.get("is_live"):
                    continue
                
                stale_keys = []
                for sel_key, sel_data in list(selections.items()):
                    updated_str = sel_data.get("updated", "")
                    if not updated_str:
                        continue
                    
                    try:
                        updated_time = datetime.fromisoformat(updated_str.replace("Z", "+00:00"))
                        age_seconds = (now - updated_time).total_seconds()
                        
                        if age_seconds > max_age_seconds:
                            stale_keys.append(sel_key)
                    except (ValueError, TypeError):
                        continue
                
                for sel_key in stale_keys:
                    del self.keys[redis_key][sel_key]
                    removed += 1
                    
                    for odd_id in list(self.odd_id_lookup.keys()):
                        lookup_data = self.odd_id_lookup.get(odd_id)
                        if lookup_data and lookup_data[0] == redis_key and lookup_data[1] == sel_key:
                            del self.odd_id_lookup[odd_id]
                            break
                
                if stale_keys:
                    self.dirty_keys.add(redis_key)
        
        if removed > 0:
            logger.info(f"🧹 Cleaned up {removed} stale selections from live games")
        
        return removed
    
    def get_stats(self) -> dict:
        """Get current state statistics."""
        with self.lock:
            return {
                "total_keys": len(self.keys),
                "pending_keys": len(self.dirty_keys),
                "total_events": len(self.events),
                "total_flushes": self.total_flushes,
                "total_commands": self.total_commands,
            }


# =============================================================================
# SSE Consumer
# =============================================================================

class Ligue1SSEConsumer:
    def __init__(self, state: GranularStateManager, dry_run: bool = False):
        self.state = state
        self.dry_run = dry_run
        self.stats = {
            "snapshots": 0,
            "odds_updates": 0,
            "locks": 0,
            "pings": 0,
            "errors": 0,
            "selections_processed": 0,
            "selections_stored": 0,
            "selections_skipped": 0,
            "selections_removed": 0,
        }
        self.last_ping = None
        self.connected_at = None
        
    def handle_connected(self, data: str):
        """Handle connection confirmation."""
        logger.info(f"✅ Connected to SSE stream: {data}")
        
    def handle_ping(self, data: str):
        """Handle keep-alive ping."""
        self.last_ping = data
        self.stats["pings"] += 1
    
    def handle_snapshot(self, data: dict):
        """
        Handle initial snapshot from a sportsbook.
        
        IMPORTANT: For each event in the snapshot, we CLEAR all existing data
        for this book first, then add the new data. This handles the case where
        lines move (e.g., 8.5 → 10.5) but the vendor doesn't send locked=true
        for the old line.
        """
        self.stats["snapshots"] += 1
        
        book = normalize_book(data.get("sportsbook", {}).get("id", ""))
        
        # Skip excluded regional book variants
        if book in EXCLUDED_BOOKS:
            return
        
        league = data.get("league", {}).get("id", "")
        events = data.get("events", [])
        
        logger.info(f"📸 Snapshot: {book}/{league} - {len(events)} events")
        
        stored = 0
        cleared = 0
        for event in events:
            event_id = event.get("id", "")
            if event_id:
                # Clear existing data for this book/event BEFORE adding new data
                cleared += self.state.clear_book_event_markets(event_id, book)
            stored += self._process_event(event, book)
        
        if cleared > 0:
            logger.debug(f"   → Cleared {cleared} stale market keys before repopulating")
        logger.debug(f"   → {stored} selections stored")
        
    def handle_odds(self, data: dict):
        """Handle odds delta update."""
        self.stats["odds_updates"] += 1
        
        book = normalize_book(data.get("sportsbook", {}).get("id", ""))
        
        # Skip excluded regional book variants
        if book in EXCLUDED_BOOKS:
            return
        
        events = data.get("events", [])
        
        for event in events:
            self._process_event(event, book)
    
    def handle_locked(self, data: dict):
        """Handle league-wide lock - clear ALL odds for this sportsbook."""
        self.stats["locks"] += 1
        book = normalize_book(data.get("sportsbook", {}).get("id", ""))
        league = data.get("league", {}).get("id", "")
        
        if not book:
            logger.warning(f"🔒 LEAGUE LOCK received but no sportsbook specified: {data}")
            return
        
        cleared = self.state.clear_all_book_keys(book)
        logger.warning(f"🔒 LEAGUE LOCK: {book} - Cleared {cleared} keys for {league}")
    
    def _process_event(self, event: dict, book: str) -> int:
        """Process all odds for a single event from one book."""
        event_id = event.get("id", "")
        teams = event.get("teams", {})
        game_date = event.get("date", "")
        is_live = event.get("live", False)
        odds_list = event.get("odds", [])
        
        home_team = teams.get("home", {})
        away_team = teams.get("away", {})
        
        # Event metadata - comprehensive for frontend use
        event_meta = {
            "event_id": event_id,
            "is_live": is_live,
            "commence_time": game_date,  # ISO 8601 format
            "home_team_id": home_team.get("id", ""),
            "home_team": home_team.get("abbreviation", "") or home_team.get("name", "")[:3].upper(),
            "home_team_name": home_team.get("name", ""),
            "away_team_id": away_team.get("id", ""),
            "away_team": away_team.get("abbreviation", "") or away_team.get("name", "")[:3].upper(),
            "away_team_name": away_team.get("name", ""),
            "updated": datetime.now(timezone.utc).isoformat(),
        }
        
        stored = 0
        
        for odd in odds_list:
            try:
                if self._process_odd(odd, event_id, book, event_meta):
                    stored += 1
                    self.stats["selections_stored"] += 1
                else:
                    self.stats["selections_skipped"] += 1
                self.stats["selections_processed"] += 1
            except Exception as e:
                self.stats["errors"] += 1
                logger.error(f"Error processing odd: {e}")
        
        return stored
    
    def _process_odd(
        self,
        odd: dict,
        event_id: str,
        book: str,
        event_meta: dict
    ) -> bool:
        """
        Process a single odd/selection.
        Returns True if stored/removed, False if skipped.
        
        When locked=true, the selection is REMOVED (vendor confirms this means odds are gone).
        """
        odd_id = odd.get("id", "")
        
        # Handle locked=true FIRST - before trying to parse selection data
        if odd.get("locked"):
            if odd_id:
                removed = self.state.remove_by_odd_id(odd_id)
                if removed:
                    self.stats["selections_removed"] += 1
                    return True
        
        # Get market - now accepts ALL markets
        raw_market = odd.get("market", "")
        if not raw_market:
            return False
        
        market = normalize_market(raw_market)
        
        # Get selection details
        selection = odd.get("selection", {})
        player_info = odd.get("player", {})
        
        player_name = selection.get("name") or player_info.get("name", "")
        selection_side = selection.get("side", "").lower() if selection.get("side") else ""
        side = selection_side
        line = selection.get("line")
        price = odd.get("price", "")

        # Fallback to selection/team names if player field is empty.
        if not player_name:
            team_info = selection.get("team") or {}
            player_name = team_info.get("name") or selection.get("name") or odd.get("name", "")

        is_three_way_market = market.endswith("_3way") or market.endswith("_3_way")
        is_moneyline_style_market = is_three_way_market or market in {
            "match_result_3way",
            "full_time_result",
            "1x2",
            "draw_no_bet",
            "1h_draw_no_bet",
            "double_chance",
            "first_team_to_score_3way",
            "second_team_to_score_3way",
            "third_team_to_score_3way",
            "fourth_team_to_score_3way",
            "fifth_team_to_score_3way",
            "last_team_to_score_3way",
            "1h_first_team_to_score_3way",
            "2h_first_team_to_score_3way",
        }
        is_yes_no_market = market in {
            "both_teams_to_score",
            "btts",
            "1h_both_teams_to_score",
            "goal_in_both_halves",
        }
        is_odd_even_market = market.endswith("_odd_even")

        # Match result / moneyline-style markets.
        if is_moneyline_style_market:
            if not player_name:
                if selection_side in ("home", "home_team"):
                    player_name = event_meta.get("home_team_name") or event_meta.get("home_team") or "home"
                elif selection_side in ("away", "away_team"):
                    player_name = event_meta.get("away_team_name") or event_meta.get("away_team") or "away"
                elif selection_side in ("draw", "tie"):
                    player_name = "draw"
                elif selection_side:
                    player_name = selection_side
            side = "ml"
            if line is None:
                line = 0

        # Game-level yes/no markets.
        if is_yes_no_market and (player_name or "").lower() in ("yes", "no"):
            if not side:
                side = player_name.lower()
            player_name = market
            if line is None:
                line = 0.5

        # Odd/even markets.
        if is_odd_even_market and (player_name or "").lower() in ("odd", "even"):
            if not side:
                side = player_name.lower()
            player_name = market
            if line is None:
                line = 0.5

        # Total markets.
        if market in (
            "match_total_goals",
            "total_goals",
            "1h_total_goals",
            "2h_total_goals",
            "home_team_total_goals",
            "away_team_total_goals",
        ):
            if not player_name:
                player_name = market

        # Player props (Goalscorer, Cards, Shots, etc.).
        if market.startswith("player_") and not side:
            side = "yes" if line is None else "over"
            if line is None:
                line = 0.5

        # Generic fallbacks for books that omit side on spreads/totals.
        if not side and player_name and line is not None:
            side = "spread" if "handicap" in market else "over"
        if side and not player_name:
            player_name = market
        if not side and player_name and line is None:
            side = "ml"
            line = 0
        if line is None and side in ("yes", "no", "odd", "even"):
            line = 0.5
        
        # Final validation
        if not player_name or line is None or not side:
            return False
        
        # Build selection key: player|side|line
        selection_key = make_selection_key(player_name, side, line)
        
        # Handle locked selections - REMOVE them from the key
        # Vendor confirms: locked=true means odds are no longer available
        if odd.get("locked"):
            removed = self.state.remove_selection(
                event_id=event_id,
                market=market,
                book=book,
                selection_key=selection_key
            )
            if removed:
                self.stats["selections_removed"] += 1
            return removed
        
        # Build selection data (only for non-locked odds)
        is_main = odd.get("main", False)
        
        selection_data = {
            "odd_id": odd_id,
            "player": player_name,
            "player_id": player_info.get("id", ""),
            "position": player_info.get("position", ""),
            "jersey_number": player_info.get("number", ""),
            "team": player_info.get("team", {}).get("name", ""),
            "team_name": player_info.get("team", {}).get("name", ""),
            "side": side,
            "line": line,
            "price": price,
            "price_decimal": american_to_decimal(price),
            "main": is_main,
            "locked": False,
            "link": odd.get("links", {}).get("desktop", ""),
            "mobile_link": odd.get("links", {}).get("mobile"),
            "sgp": odd.get("sgp"),
            "limits": odd.get("limits"),
            "raw_market": raw_market,
            "updated": datetime.now(timezone.utc).isoformat()
        }
        
        # Store in state
        self.state.update_selection(
            event_id=event_id,
            market=market,
            book=book,
            selection_key=selection_key,
            selection_data=selection_data,
            event_meta=event_meta
        )
        
        # Register odd ID for reverse lookup
        if odd_id:
            self.state.register_odd_id(odd_id, event_id, market, book, selection_key, player_name)
        
        return True


# =============================================================================
# Main SSE Connection Loop
# =============================================================================

def run_sse_consumer(dry_run: bool = False, flush_interval: int = DEFAULT_FLUSH_INTERVAL, debug: bool = False):
    """Main SSE consumer loop."""
    if debug:
        logging.getLogger().setLevel(logging.DEBUG)
        logger.debug("Debug logging enabled")
    
    stream_url = f"{STREAM_BASE_URL}?key={ODDSBLAZE_STREAM_KEY}&league={LEAGUE}"
    
    logger.info("=" * 60)
    logger.info(f"⚽ France Ligue 1 SSE Consumer (Granular Keys)")
    logger.info(f"   Key format: odds:{SPORT}:{{event_id}}:{{market}}:{{book}}")
    logger.info(f"   Stream: {STREAM_BASE_URL}?key=***&league={LEAGUE}")
    logger.info(f"   Flush interval: {flush_interval}s")
    logger.info(f"   Dry run: {dry_run}")
    logger.info("=" * 60)
    
    # Initialize state manager
    state = GranularStateManager()
    
    # Initialize Redis client
    redis_client = None
    if not dry_run:
        try:
            redis_client = redis.Redis(
                host=REDIS_HOST,
                port=REDIS_PORT,
                password=REDIS_PASSWORD,
                ssl=True,
                decode_responses=True
            )
            redis_client.ping()
            logger.info("✅ Redis connection successful")
        except Exception as e:
            logger.error(f"❌ Failed to connect to Redis: {e}")
            sys.exit(1)
    
    # Initialize consumer
    consumer = Ligue1SSEConsumer(state, dry_run=dry_run)
    
    retry_delay = INITIAL_RETRY_DELAY
    last_flush = time.time()
    last_cleanup = time.time()
    CLEANUP_INTERVAL = 60  # Run stale cleanup every 60 seconds
    STALE_AGE_SECONDS = 180  # Remove live selections older than 3 minutes
    
    try:
        while True:
            try:
                logger.info(f"🔌 Connecting to SSE stream...")
                
                response = requests.get(
                    stream_url,
                    stream=True,
                    headers={
                        "Accept": "text/event-stream",
                        "Cache-Control": "no-cache",
                    },
                    timeout=(10, None)
                )
                response.raise_for_status()
                
                client = sseclient.SSEClient(response)
                retry_delay = INITIAL_RETRY_DELAY
                
                for event in client.events():
                    try:
                        event_type = event.event
                        event_data = event.data
                        
                        if event_type == "connected":
                            consumer.handle_connected(event_data)
                        elif event_type == "ping":
                            consumer.handle_ping(event_data)
                        elif event_type == "snapshot":
                            data = json.loads(event_data)
                            consumer.handle_snapshot(data)
                        elif event_type == "odds":
                            data = json.loads(event_data)
                            consumer.handle_odds(data)
                        elif event_type == "locked":
                            data = json.loads(event_data)
                            consumer.handle_locked(data)
                            
                        # Flush check
                        now = time.time()
                        
                        # Periodic stale cleanup (only for live games)
                        if now - last_cleanup >= CLEANUP_INTERVAL:
                            state.cleanup_stale_live_selections(STALE_AGE_SECONDS)
                            last_cleanup = now
                        
                        if now - last_flush >= flush_interval:
                            commands = state.flush_to_redis(redis_client, dry_run)
                            if commands > 0:
                                logger.info(f"⚡ Flushed {commands} commands")
                            last_flush = now
                            
                    except json.JSONDecodeError as e:
                        logger.error(f"JSON decode error: {e}")
                        consumer.stats["errors"] += 1
                    except Exception as e:
                        logger.error(f"Error processing event: {e}")
                        consumer.stats["errors"] += 1
                        
            except requests.exceptions.RequestException as e:
                logger.error(f"❌ Connection error: {e}")
                
            except Exception as e:
                logger.error(f"❌ Unexpected error: {e}")
            
            logger.info(f"⏳ Reconnecting in {retry_delay}s...")
            time.sleep(retry_delay)
            retry_delay = min(retry_delay * RETRY_MULTIPLIER, MAX_RETRY_DELAY)
            
    except KeyboardInterrupt:
        logger.info("\n⏹️  Shutting down...")
        if not dry_run and redis_client:
            commands = state.flush_to_redis(redis_client, dry_run)
            logger.info(f"💾 Final flush: {commands} commands")


def main():
    parser = argparse.ArgumentParser(description=f"{SPORT.upper()} SSE Consumer")
    parser.add_argument(
        "--flush-interval",
        type=int,
        default=DEFAULT_FLUSH_INTERVAL,
        help=f"Seconds between Redis flushes (default: {DEFAULT_FLUSH_INTERVAL})"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Process events without writing to Redis"
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging"
    )
    
    args = parser.parse_args()
    
    logger.info(f"⚽ Starting {SPORT.upper()} SSE Consumer")
    logger.info(f"   Flush interval: {args.flush_interval}s")
    logger.info(f"   Dry run: {args.dry_run}")
    
    run_sse_consumer(
        flush_interval=args.flush_interval,
        dry_run=args.dry_run,
        debug=args.debug
    )


if __name__ == "__main__":
    main()
