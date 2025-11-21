#!/usr/bin/env python3
"""
Sync OddsBlaze Event IDs to nba_games_hr table.

Fetches schedule data from OddsBlaze API and matches events to existing NBA games
using team abbreviations + game date. Updates odds_event_id in nba_games_hr.

This enables accurate mapping from Redis odds (which contain event_id) to the
correct game_id, fixing issues where hit rate profiles were assigned to wrong games.

Requires ODDSBLAZE_API_KEY environment variable (loaded from .env).

Usage:
    python sync_odds_event_ids.py --dry-run
    python sync_odds_event_ids.py
    python sync_odds_event_ids.py --start-date 2025-12-05 --end-date 2026-04-13
"""

import argparse
import os
import sys
from datetime import datetime, date, timedelta, timezone
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv
from loguru import logger
from supabase import Client, create_client

# Eastern timezone for converting OddsBlaze UTC dates to local game dates
EASTERN_TZ = ZoneInfo("America/New_York")

# OddsBlaze uses different abbreviations than NBA standard for some teams
# Map OddsBlaze abbreviation → NBA standard abbreviation
TEAM_ABBR_MAP = {
    "BCE": "BOS",  # Boston Celtics
    "UJA": "UTA",  # Utah Jazz
    # Add more mappings here if discovered
}

# ============================================================================
# Configuration
# ============================================================================

load_dotenv("/opt/oddsmash/.env", override=False)

logger.add(
    "/opt/oddsmash/logs/odds_event_sync.log",
    rotation="10 MB",
    retention="30 days",
    level="INFO",
)

# OddsBlaze API Configuration
ODDSBLAZE_SCHEDULE_URL = "https://api.oddsblaze.com/v2/schedule/nba.json"
ODDSBLAZE_API_KEY = os.environ.get("ODDSBLAZE_API_KEY")
if not ODDSBLAZE_API_KEY:
    raise RuntimeError("ODDSBLAZE_API_KEY not set in environment")

# NBA 2025-26 Regular Season End Date (approximate)
DEFAULT_END_DATE = "2026-04-13"

# ============================================================================
# Supabase Client
# ============================================================================

_SB_CLIENT: Optional[Client] = None


def _supabase_creds() -> Tuple[str, str]:
    url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
    key = (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        or os.getenv("SUPABASE_KEY")
        or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
    )
    if not url or not key:
        raise RuntimeError(
            "Supabase creds missing. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY "
            "in /opt/oddsmash/.env"
        )
    if "ANON" in key or "anon" in key or len(key) < 100:
        logger.warning("Using ANON key for Supabase writes; prefer SUPABASE_SERVICE_ROLE_KEY.")
    return url, key


def supabase_client() -> Client:
    global _SB_CLIENT
    if _SB_CLIENT is None:
        url, key = _supabase_creds()
        _SB_CLIENT = create_client(url, key)
        logger.info(f"Supabase client initialized: {url}")
    return _SB_CLIENT


# ============================================================================
# OddsBlaze Schedule API
# ============================================================================


def fetch_schedule(start_date: str, end_date: str) -> List[Dict]:
    """
    Fetch schedule data from OddsBlaze API.
    
    Args:
        start_date: Start date in YYYY-MM-DD format
        end_date: End date in YYYY-MM-DD format
        
    Returns:
        List of event objects
    """
    # OddsBlaze uses format: date=2025-12-01-2025-12-30
    date_range = f"{start_date}-{end_date}"
    
    url = f"{ODDSBLAZE_SCHEDULE_URL}?key={ODDSBLAZE_API_KEY}&date={date_range}"
    
    logger.info(f"Fetching OddsBlaze schedule for {start_date} to {end_date}...")
    
    try:
        response = requests.get(url, timeout=60)
        response.raise_for_status()
        data = response.json()
        
        events = data.get("events", [])
        logger.info(f"✅ Fetched {len(events)} events (updated: {data.get('updated', 'N/A')})")
        return events
        
    except requests.exceptions.RequestException as exc:
        logger.error(f"Failed to fetch schedule: {exc}")
        raise


def parse_events(events: List[Dict]) -> List[Dict]:
    """
    Parse OddsBlaze events into a normalized format.
    
    Returns list of dicts with:
    - odds_event_id
    - home_abbr
    - away_abbr
    - game_date (YYYY-MM-DD in Eastern time)
    - game_datetime (full ISO string)
    
    Note: OddsBlaze returns dates in UTC. We convert to Eastern time to match
    our nba_games_hr table which stores dates in local (Eastern) time.
    
    Example: A 7:30 PM ET game on Dec 5th shows as "2025-12-06T00:30:00.000Z" in UTC,
    but we need to match it to game_date = "2025-12-05" in our database.
    """
    parsed = []
    
    for event in events:
        event_id = event.get("id")
        if not event_id:
            continue
            
        teams = event.get("teams", {})
        home = teams.get("home", {})
        away = teams.get("away", {})
        
        # Get abbreviations and normalize using mapping
        home_abbr_raw = home.get("abbreviation", "").upper()
        away_abbr_raw = away.get("abbreviation", "").upper()
        
        # Apply team abbreviation mapping (OddsBlaze → NBA standard)
        home_abbr = TEAM_ABBR_MAP.get(home_abbr_raw, home_abbr_raw)
        away_abbr = TEAM_ABBR_MAP.get(away_abbr_raw, away_abbr_raw)
        
        # Parse date - OddsBlaze returns ISO format like "2025-12-06T00:30:00.000Z"
        event_date_str = event.get("date", "")
        if not event_date_str:
            continue
        
        # Convert UTC to Eastern time to get the actual local game date
        try:
            # Parse the UTC datetime
            if event_date_str.endswith("Z"):
                utc_dt = datetime.fromisoformat(event_date_str.replace("Z", "+00:00"))
            else:
                utc_dt = datetime.fromisoformat(event_date_str)
            
            # Ensure it's UTC
            if utc_dt.tzinfo is None:
                utc_dt = utc_dt.replace(tzinfo=timezone.utc)
            
            # Convert to Eastern time
            eastern_dt = utc_dt.astimezone(EASTERN_TZ)
            
            # Extract the date in Eastern time
            game_date = eastern_dt.date().isoformat()
            
        except (ValueError, TypeError) as exc:
            logger.warning(f"Failed to parse date '{event_date_str}': {exc}")
            # Fallback to just taking the date portion (might be wrong for late games)
            game_date = event_date_str[:10]
        
        parsed.append({
            "odds_event_id": event_id,
            "home_abbr": home_abbr,
            "away_abbr": away_abbr,
            "game_date": game_date,
            "game_datetime": event_date_str,
        })
    
    logger.info(f"Parsed {len(parsed)} events with valid data")
    
    # Debug: show first few date conversions
    if parsed:
        logger.debug("Sample date conversions (UTC → Eastern):")
        for event in parsed[:3]:
            logger.debug(f"  {event['away_abbr']} @ {event['home_abbr']}: {event['game_datetime']} → {event['game_date']}")
    
    return parsed


# ============================================================================
# Game Matching
# ============================================================================


def load_games_for_date_range(
    client: Client,
    start_date: str,
    end_date: str
) -> List[Dict]:
    """
    Load games from nba_games_hr for the given date range.
    """
    logger.info(f"Loading games from {start_date} to {end_date}...")
    
    # Supabase has a default limit, so we need to fetch in batches if needed
    all_games = []
    batch_size = 1000
    offset = 0
    
    while True:
        response = client.table("nba_games_hr") \
            .select("game_id, game_date, home_team_tricode, away_team_tricode, odds_event_id") \
            .gte("game_date", start_date) \
            .lte("game_date", end_date) \
            .range(offset, offset + batch_size - 1) \
            .execute()
        
        if not response.data:
            break
            
        all_games.extend(response.data)
        
        if len(response.data) < batch_size:
            break
            
        offset += batch_size
    
    logger.info(f"Loaded {len(all_games)} games from database")
    
    # Count games already with odds_event_id
    already_mapped = sum(1 for g in all_games if g.get("odds_event_id"))
    logger.info(f"  → {already_mapped} already have odds_event_id")
    
    return all_games


def match_events_to_games(
    events: List[Dict],
    games: List[Dict]
) -> List[Tuple[Dict, Dict]]:
    """
    Match OddsBlaze events to NBA games.
    
    Returns list of (event, game) tuples that were successfully matched.
    """
    # Build lookup: (home_abbr, away_abbr, game_date) -> game
    games_lookup = {}
    for game in games:
        home = (game.get("home_team_tricode") or "").upper()
        away = (game.get("away_team_tricode") or "").upper()
        date = game.get("game_date", "")
        
        if home and away and date:
            key = (home, away, date)
            games_lookup[key] = game
    
    logger.info(f"Built lookup with {len(games_lookup)} unique game keys")
    
    matches = []
    unmatched = []
    already_set = []
    
    for event in events:
        home = event["home_abbr"]
        away = event["away_abbr"]
        date = event["game_date"]
        
        key = (home, away, date)
        game = games_lookup.get(key)
        
        if not game:
            unmatched.append(event)
            continue
        
        # Check if already has this event_id
        existing_event_id = game.get("odds_event_id")
        if existing_event_id == event["odds_event_id"]:
            already_set.append((event, game))
            continue
        
        matches.append((event, game))
    
    logger.info(f"Matching results:")
    logger.info(f"  ✅ New matches: {len(matches)}")
    logger.info(f"  ⏭️  Already set: {len(already_set)}")
    logger.info(f"  ❌ Unmatched: {len(unmatched)}")
    
    # Show first few unmatched for debugging
    if unmatched:
        logger.warning(f"First 10 unmatched events:")
        for event in unmatched[:10]:
            logger.warning(f"  ❌ {event['away_abbr']} @ {event['home_abbr']} on {event['game_date']}")
    
    return matches


# ============================================================================
# Database Updates
# ============================================================================


def update_games_with_event_ids(
    client: Client,
    matches: List[Tuple[Dict, Dict]],
    dry_run: bool = False
) -> int:
    """
    Update nba_games_hr with odds_event_id for matched games.
    
    Returns count of successfully updated games.
    """
    if not matches:
        logger.info("No games to update.")
        return 0
    
    if dry_run:
        logger.info(f"[DRY RUN] Would update {len(matches)} games:")
        for event, game in matches[:10]:
            logger.info(f"  → Game {game['game_id']} ({event['away_abbr']} @ {event['home_abbr']}): {event['odds_event_id'][:8]}...")
        if len(matches) > 10:
            logger.info(f"  ... and {len(matches) - 10} more")
        return len(matches)
    
    success = 0
    failed = 0
    
    for event, game in matches:
        try:
            client.table("nba_games_hr") \
                .update({"odds_event_id": event["odds_event_id"]}) \
                .eq("game_id", game["game_id"]) \
                .execute()
            
            success += 1
            logger.debug(f"✅ Updated game {game['game_id']}: {event['odds_event_id'][:8]}...")
            
        except Exception as exc:
            failed += 1
            logger.error(f"❌ Failed to update game {game['game_id']}: {exc}")
    
    logger.info(f"Update complete: {success} success, {failed} failed")
    return success


# ============================================================================
# Main Logic
# ============================================================================


def sync_odds_event_ids(
    start_date: str,
    end_date: str,
    dry_run: bool = False
) -> None:
    """Main sync logic."""
    logger.info("=" * 70)
    logger.info("OddsBlaze Event ID Sync")
    logger.info("=" * 70)
    logger.info(f"Date Range: {start_date} to {end_date}")
    logger.info(f"Dry Run: {dry_run}")
    logger.info("=" * 70)
    
    # Fetch OddsBlaze schedule
    events = fetch_schedule(start_date, end_date)
    if not events:
        logger.warning("No events returned from OddsBlaze; aborting.")
        return
    
    # Parse events
    parsed_events = parse_events(events)
    if not parsed_events:
        logger.warning("No valid events after parsing; aborting.")
        return
    
    # Load games from database
    client = supabase_client()
    games = load_games_for_date_range(client, start_date, end_date)
    if not games:
        logger.warning("No games found in database for date range; aborting.")
        return
    
    # Match events to games
    matches = match_events_to_games(parsed_events, games)
    
    # Update database
    updated = update_games_with_event_ids(client, matches, dry_run)
    
    # Summary
    logger.info("=" * 70)
    logger.info("📊 SYNC SUMMARY")
    logger.info("=" * 70)
    logger.info(f"OddsBlaze events fetched: {len(events)}")
    logger.info(f"Valid events parsed: {len(parsed_events)}")
    logger.info(f"Games in database: {len(games)}")
    logger.info(f"Games updated with event_id: {updated}")
    logger.info("=" * 70)
    
    if dry_run:
        logger.info("✅ DRY RUN COMPLETE - No changes made to database")
    else:
        logger.info("✅ SYNC COMPLETE")
    
    logger.info("=" * 70)


# ============================================================================
# CLI
# ============================================================================


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sync OddsBlaze event IDs to nba_games_hr table",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Dry run for rest of season (recommended first)
  python sync_odds_event_ids.py --dry-run

  # Sync from Dec 5, 2025 to end of regular season
  python sync_odds_event_ids.py --start-date 2025-12-05 --end-date 2026-04-13

  # Sync just one week
  python sync_odds_event_ids.py --start-date 2025-12-05 --end-date 2025-12-12

Note: Requires ODDSBLAZE_API_KEY in environment (.env file)
        """
    )
    parser.add_argument(
        "--start-date",
        type=str,
        default=date.today().isoformat(),
        help="Start date in YYYY-MM-DD format (default: today)",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        default=DEFAULT_END_DATE,
        help=f"End date in YYYY-MM-DD format (default: {DEFAULT_END_DATE})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Don't actually update database, just show what would be updated",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    
    # Validate dates
    try:
        start = datetime.strptime(args.start_date, "%Y-%m-%d")
        end = datetime.strptime(args.end_date, "%Y-%m-%d")
        if end < start:
            logger.error("End date must be after start date")
            sys.exit(1)
    except ValueError as exc:
        logger.error(f"Invalid date format: {exc}")
        sys.exit(1)
    
    try:
        sync_odds_event_ids(
            start_date=args.start_date,
            end_date=args.end_date,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        logger.exception(f"Sync failed: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()

