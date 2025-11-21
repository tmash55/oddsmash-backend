#!/usr/bin/env python3
"""
Sync NBA player injury status from Sleeper API to nba_players_hr table.

This script:
1. Fetches all NBA players from Sleeper API (https://api.sleeper.app/v1/players/nba)
2. Matches players by sleeper_player_id
3. Updates injury_status and injury_notes fields in nba_players_hr

Usage:
    python sync_injury_status.py              # Update all players
    python sync_injury_status.py --dry-run    # Preview changes without updating
"""

import os
import sys
import time
import argparse
from typing import Dict, List, Optional, Any
from datetime import datetime

import requests
from loguru import logger
from supabase import create_client, Client
from postgrest.exceptions import APIError
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv("/opt/oddsmash/.env", override=False)


# ============================================================
# CONFIGURATION
# ============================================================

SLEEPER_API_URL = "https://api.sleeper.app/v1/players/nba"

# Map Sleeper injury_status to our nba_injury_status enum
# Our enum: 'available', 'questionable', 'doubtful', 'out', 'day_to_day'
INJURY_STATUS_MAP = {
    "Out": "out",
    "Questionable": "questionable",
    "Doubtful": "doubtful",
    "Day-To-Day": "day_to_day",
    "Day To Day": "day_to_day",
    "GTD": "questionable",  # Game-Time Decision
    "IR": "out",  # Injured Reserve
    "Probable": "questionable",
    # None/null means available
}


# ============================================================
# SUPABASE CLIENT
# ============================================================

_SB_CLIENT: Optional[Client] = None


def _supabase_creds() -> tuple[str, str]:
    """Load Supabase credentials from environment."""
    url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
    key = (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        or os.getenv("SUPABASE_KEY")
        or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
    )
    if not url or not key:
        raise RuntimeError(
            "Supabase creds missing. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY "
            "in /opt/oddsmash/.env (NEXT_PUBLIC_* fallbacks allowed for dev)."
        )
    if key == os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY") and not (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY")
    ):
        logger.warning(
            "Using ANON key for Supabase writes; prefer SUPABASE_SERVICE_ROLE_KEY."
        )
    return url, key


def supabase_client() -> Client:
    """Initialize and return Supabase client (lazy initialization)."""
    global _SB_CLIENT
    if _SB_CLIENT is None:
        url, key = _supabase_creds()
        _SB_CLIENT = create_client(url, key)
        logger.info(f"Supabase client initialized: {url}")
    return _SB_CLIENT


# ============================================================
# SLEEPER API
# ============================================================

def fetch_sleeper_players() -> Dict[str, Any]:
    """
    Fetch all NBA players from Sleeper API.
    
    Returns:
        Dictionary with player_id as keys and player data as values
    """
    logger.info(f"Fetching NBA players from Sleeper API: {SLEEPER_API_URL}")
    
    try:
        response = requests.get(SLEEPER_API_URL, timeout=30)
        response.raise_for_status()
        players = response.json()
        
        logger.info(f"✅ Fetched {len(players)} players from Sleeper API")
        return players
    
    except requests.exceptions.RequestException as exc:
        logger.error(f"Failed to fetch Sleeper players: {exc}")
        raise


def extract_injury_data(sleeper_players: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Extract injury-related data from Sleeper players.
    
    Args:
        sleeper_players: Raw Sleeper API response
    
    Returns:
        List of dicts with sleeper_player_id, injury_status, injury_notes
    """
    injury_data = []
    
    for sleeper_id, player_data in sleeper_players.items():
        # Skip if sport is not NBA (shouldn't happen but just in case)
        if player_data.get("sport") != "nba":
            continue
        
        sleeper_status = player_data.get("injury_status")  # e.g., "Out", "Questionable", None
        sleeper_notes = player_data.get("injury_notes")    # e.g., "Strain", "Knee", None
        sleeper_body_part = player_data.get("injury_body_part")  # e.g., "Hamstring", None
        
        # Map Sleeper status to our enum
        if sleeper_status:
            our_status = INJURY_STATUS_MAP.get(sleeper_status)
            if not our_status:
                logger.warning(f"Unknown Sleeper injury status '{sleeper_status}' for player {player_data.get('full_name', sleeper_id)}")
                our_status = "questionable"  # Default fallback
        else:
            our_status = "available"
        
        # Combine injury_notes and injury_body_part if both exist
        our_notes = None
        if sleeper_notes and sleeper_body_part:
            our_notes = f"{sleeper_body_part} - {sleeper_notes}"
        elif sleeper_body_part:
            our_notes = sleeper_body_part
        elif sleeper_notes:
            our_notes = sleeper_notes
        
        injury_data.append({
            "sleeper_player_id": sleeper_id,
            "injury_status": our_status,
            "injury_notes": our_notes,
            "player_name": player_data.get("full_name", "Unknown"),  # For logging
        })
    
    logger.info(f"📊 Extracted injury data for {len(injury_data)} Sleeper players")
    
    # Count how many have injury status != available
    injured_count = sum(1 for p in injury_data if p["injury_status"] != "available")
    logger.info(f"   - {injured_count} players with injury status (not available)")
    logger.info(f"   - {len(injury_data) - injured_count} players available")
    
    return injury_data


# ============================================================
# DATABASE OPERATIONS
# ============================================================

def load_nba_players_with_sleeper_id(client: Client) -> List[Dict[str, Any]]:
    """
    Load all players from nba_players_hr that have a sleeper_player_id.
    
    Returns:
        List of player records from database
    """
    logger.info("Loading players with sleeper_player_id from nba_players_hr...")
    
    response = client.table("nba_players_hr") \
        .select("id,sleeper_player_id,name,injury_status,injury_notes") \
        .not_.is_("sleeper_player_id", "null") \
        .limit(10000) \
        .execute()
    
    players = response.data
    logger.info(f"✅ Loaded {len(players)} players with sleeper_player_id from database")
    
    return players


def update_player_injury_status(
    client: Client,
    db_player: Dict[str, Any],
    new_injury_status: str,
    new_injury_notes: Optional[str],
    dry_run: bool = False
) -> bool:
    """
    Update a single player's injury status and notes.
    
    Args:
        client: Supabase client
        db_player: Player record from database
        new_injury_status: New injury status value
        new_injury_notes: New injury notes value (can be None)
        dry_run: If True, only log what would be updated
    
    Returns:
        True if update succeeded (or would succeed in dry run)
    """
    update_data = {
        "injury_status": new_injury_status,
        "injury_notes": new_injury_notes,
        "updated_at": datetime.utcnow().isoformat(),
    }
    
    if not dry_run:
        try:
            client.table("nba_players_hr") \
                .update(update_data) \
                .eq("id", db_player["id"]) \
                .execute()
            return True
        except APIError as exc:
            logger.error(f"Failed to update player {db_player['name']}: {exc}")
            return False
    else:
        # Dry run - just log what would be updated
        return True


# ============================================================
# SYNC LOGIC
# ============================================================

def sync_injury_status(client: Client, dry_run: bool = False) -> Dict[str, int]:
    """
    Main sync logic: fetch Sleeper data and update database.
    
    Args:
        client: Supabase client
        dry_run: If True, preview changes without updating
    
    Returns:
        Dictionary with counts of updated, unchanged, and unmatched players
    """
    # Step 1: Fetch Sleeper data
    sleeper_data = fetch_sleeper_players()
    injury_data = extract_injury_data(sleeper_data)
    
    # Create lookup by sleeper_player_id
    sleeper_lookup = {
        item["sleeper_player_id"]: item 
        for item in injury_data
    }
    
    # Step 2: Load database players with sleeper_player_id
    db_players = load_nba_players_with_sleeper_id(client)
    
    # Step 3: Match and update
    logger.info("=" * 60)
    logger.info("Starting injury status sync...")
    logger.info("=" * 60)
    
    updated_count = 0
    unchanged_count = 0
    not_in_sleeper_count = 0
    
    updated_players = []
    unchanged_players = []
    not_in_sleeper_players = []
    
    for db_player in db_players:
        sleeper_id = db_player["sleeper_player_id"]
        
        # Find matching Sleeper data
        sleeper_injury = sleeper_lookup.get(sleeper_id)
        
        if not sleeper_injury:
            # Player in our DB but not in Sleeper response
            not_in_sleeper_count += 1
            not_in_sleeper_players.append(f"  ❓ {db_player['name']} (sleeper_id: {sleeper_id})")
            continue
        
        # Check if status or notes changed
        current_status = db_player.get("injury_status") or "available"
        current_notes = db_player.get("injury_notes")
        
        new_status = sleeper_injury["injury_status"]
        new_notes = sleeper_injury["injury_notes"]
        
        if current_status == new_status and current_notes == new_notes:
            # No change needed
            unchanged_count += 1
            unchanged_players.append(f"  ⏭️  {db_player['name']} - {current_status}")
            continue
        
        # Update needed
        if dry_run:
            logger.info(
                f"🔄 [DRY RUN] Would update '{db_player['name']}': "
                f"{current_status} → {new_status}, "
                f"notes: {current_notes or 'None'} → {new_notes or 'None'}"
            )
        else:
            logger.info(
                f"✏️  Updating '{db_player['name']}': "
                f"{current_status} → {new_status}, "
                f"notes: {current_notes or 'None'} → {new_notes or 'None'}"
            )
        
        if update_player_injury_status(client, db_player, new_status, new_notes, dry_run):
            updated_count += 1
            updated_players.append(
                f"  ✅ {db_player['name']}: {current_status} → {new_status}"
                + (f" ({new_notes})" if new_notes else "")
            )
        
        # Small delay to avoid hammering the database
        if not dry_run:
            time.sleep(0.1)
    
    # Step 4: Summary
    logger.info("=" * 60)
    logger.info("INJURY STATUS SYNC SUMMARY")
    logger.info("=" * 60)
    logger.info(f"Total players in DB with sleeper_player_id: {len(db_players)}")
    logger.info(f"  ✅ Updated:    {updated_count}")
    logger.info(f"  ⏭️  Unchanged:  {unchanged_count}")
    logger.info(f"  ❓ Not found in Sleeper: {not_in_sleeper_count}")
    logger.info("=" * 60)
    
    # Detailed lists
    if updated_players:
        logger.info("\n📝 UPDATED PLAYERS:")
        for line in updated_players[:20]:  # Show first 20
            logger.info(line)
        if len(updated_players) > 20:
            logger.info(f"  ... and {len(updated_players) - 20} more")
    
    if unchanged_players and len(unchanged_players) <= 10:
        logger.info("\n⏭️  UNCHANGED PLAYERS (sample):")
        for line in unchanged_players[:10]:
            logger.info(line)
        if len(unchanged_players) > 10:
            logger.info(f"  ... and {len(unchanged_players) - 10} more")
    
    if not_in_sleeper_players:
        logger.info("\n❓ PLAYERS NOT FOUND IN SLEEPER (might be retired/inactive):")
        for line in not_in_sleeper_players[:10]:
            logger.info(line)
        if len(not_in_sleeper_players) > 10:
            logger.info(f"  ... and {len(not_in_sleeper_players) - 10} more")
    
    return {
        "updated": updated_count,
        "unchanged": unchanged_count,
        "not_in_sleeper": not_in_sleeper_count,
    }


# ============================================================
# CLI
# ============================================================

def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="Sync NBA player injury status from Sleeper API to nba_players_hr"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview changes without actually updating the database",
    )
    return parser.parse_args()


def main() -> None:
    """Main entry point."""
    args = parse_args()
    
    logger.info("=" * 60)
    logger.info("NBA Injury Status Sync (Sleeper → Supabase)")
    logger.info("=" * 60)
    logger.info(f"Mode: {'DRY RUN' if args.dry_run else 'LIVE UPDATE'}")
    logger.info(f"Time: {datetime.utcnow().isoformat()}")
    logger.info("=" * 60)
    
    # Initialize Supabase
    client = supabase_client()
    
    # Run sync
    results = sync_injury_status(client, dry_run=args.dry_run)
    
    # Final summary
    logger.info("\n" + "=" * 60)
    if args.dry_run:
        logger.info("✅ Dry run completed - no changes made")
    else:
        logger.info(f"✅ Sync completed - {results['updated']} players updated")
    logger.info("=" * 60)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.warning("\n⚠️  Sync interrupted by user")
        sys.exit(1)
    except Exception as exc:
        logger.exception(f"❌ Sync failed: {exc}")
        sys.exit(1)

