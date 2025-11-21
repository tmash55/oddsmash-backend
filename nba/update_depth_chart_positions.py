#!/usr/bin/env python3
"""
Update nba_players_hr.depth_chart_pos from Sleeper API.

Fetches all NBA players from Sleeper API and updates the depth_chart_pos
field for players that have a sleeper_player_id in our database.

Usage:
    python update_depth_chart_positions.py              # Update all
    python update_depth_chart_positions.py --dry-run   # Preview changes
"""

import os
import sys
import argparse
import requests
from typing import Dict, Any, Optional
from datetime import datetime, timezone

from loguru import logger
from supabase import create_client, Client
from dotenv import load_dotenv

# Load environment
load_dotenv("/opt/oddsmash/.env", override=False)

# Sleeper API
SLEEPER_API_URL = "https://api.sleeper.app/v1/players/nba"


def get_supabase_client() -> Client:
    """Initialize Supabase client."""
    url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY") or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
    
    if not url or not key:
        raise RuntimeError("Supabase credentials missing")
    
    return create_client(url, key)


def fetch_sleeper_players() -> Dict[str, Any]:
    """
    Fetch all NBA players from Sleeper API.
    
    Returns dict: player_id -> player data
    """
    logger.info(f"Fetching players from Sleeper API: {SLEEPER_API_URL}")
    
    try:
        response = requests.get(SLEEPER_API_URL, timeout=60)  # Increased timeout
        response.raise_for_status()
        
        players = response.json()
        logger.info(f"✅ Fetched {len(players)} players from Sleeper")
        
        # Debug: Show some sample keys and data structure
        sample_keys = list(players.keys())[:5]
        logger.debug(f"Sample Sleeper player IDs (keys): {sample_keys}")
        
        # Count players with depth_chart_position
        with_pos = sum(1 for p in players.values() if p.get("depth_chart_position"))
        logger.info(f"   Players with depth_chart_position: {with_pos}")
        
        return players
    except requests.RequestException as e:
        logger.error(f"Failed to fetch from Sleeper API: {e}")
        raise


def get_players_with_sleeper_id(client: Client) -> list:
    """
    Get all players from our database that have a sleeper_player_id.
    """
    logger.info("Fetching players with sleeper_player_id from database...")
    
    all_players = []
    batch_size = 1000
    offset = 0
    
    while True:
        response = client.table("nba_players_hr") \
            .select("nba_player_id, sleeper_player_id, name, position, depth_chart_pos") \
            .not_.is_("sleeper_player_id", "null") \
            .neq("sleeper_player_id", "") \
            .range(offset, offset + batch_size - 1) \
            .execute()
        
        if not response.data:
            break
        
        all_players.extend(response.data)
        
        if len(response.data) < batch_size:
            break
        
        offset += batch_size
    
    logger.info(f"✅ Found {len(all_players)} players with sleeper_player_id")
    
    # Debug: Show sample sleeper_player_ids from DB
    if all_players:
        sample_ids = [
            {"name": p["name"], "sleeper_id": p["sleeper_player_id"], "type": type(p["sleeper_player_id"]).__name__}
            for p in all_players[:5]
        ]
        logger.debug(f"Sample DB sleeper_player_ids: {sample_ids}")
    
    return all_players


def update_depth_chart_positions(
    client: Client,
    sleeper_players: Dict[str, Any],
    db_players: list,
    dry_run: bool = False
) -> Dict[str, int]:
    """
    Update depth_chart_pos for players in our database.
    
    Returns stats dict with counts.
    """
    stats = {
        "total": len(db_players),
        "updated": 0,
        "skipped_no_match": 0,
        "skipped_no_position": 0,
        "skipped_same": 0,
        "failed": 0,
    }
    
    updates = []
    no_match_samples = []  # Track some unmatched for debugging
    
    for db_player in db_players:
        # Handle both string and integer sleeper_player_id
        raw_sleeper_id = db_player["sleeper_player_id"]
        sleeper_id = str(raw_sleeper_id).strip() if raw_sleeper_id else ""
        
        # Skip empty strings
        if not sleeper_id:
            stats["skipped_no_match"] += 1
            continue
        
        # Find in Sleeper data (try both string key and check player_id field)
        sleeper_data = sleeper_players.get(sleeper_id)
        
        # If not found, try without leading zeros or other variations
        if not sleeper_data:
            # Some IDs might have different formats
            sleeper_id_int = sleeper_id.lstrip('0') if sleeper_id else None
            if sleeper_id_int:
                sleeper_data = sleeper_players.get(sleeper_id_int)
        
        # DEBUG: Track specific players
        is_debug_player = sleeper_id in ["2281", "2144"]
        if is_debug_player:
            logger.info(f"🔍 DEBUG Player 2281 ({db_player['name']}):")
            logger.info(f"   sleeper_data found: {sleeper_data is not None}")
            if sleeper_data:
                logger.info(f"   sleeper depth_chart_position: {sleeper_data.get('depth_chart_position')}")
            logger.info(f"   db depth_chart_pos: {db_player.get('depth_chart_pos')}")
        
        if not sleeper_data:
            stats["skipped_no_match"] += 1
            # Track first 10 unmatched for debugging
            if len(no_match_samples) < 10:
                no_match_samples.append({
                    "name": db_player["name"],
                    "sleeper_id": raw_sleeper_id,
                    "sleeper_id_str": sleeper_id,
                })
            continue
        
        depth_chart_pos = sleeper_data.get("depth_chart_position")
        
        if not depth_chart_pos:
            stats["skipped_no_position"] += 1
            if is_debug_player:
                logger.info(f"   ❌ Skipped: no depth_chart_position in Sleeper")
            continue
        
        # Check if already same
        current_pos = db_player.get("depth_chart_pos")
        if current_pos == depth_chart_pos:
            stats["skipped_same"] += 1
            if is_debug_player:
                logger.info(f"   ⏭️ Skipped: already same ({current_pos})")
            continue
        
        if is_debug_player:
            logger.info(f"   ✅ Will update: {current_pos} → {depth_chart_pos}")
        
        updates.append({
            "nba_player_id": db_player["nba_player_id"],
            "name": db_player["name"],
            "old_pos": current_pos,
            "new_pos": depth_chart_pos,
        })
    
    # Debug: Show unmatched samples
    if no_match_samples:
        logger.warning(f"\n⚠️ Sample unmatched players (first {len(no_match_samples)}):")
        for sample in no_match_samples:
            logger.warning(f"   {sample['name']}: sleeper_id={sample['sleeper_id']} (str: '{sample['sleeper_id_str']}')")
    
    logger.info(f"\n📊 Analysis:")
    logger.info(f"   Total players with sleeper_id: {stats['total']}")
    logger.info(f"   To update: {len(updates)}")
    logger.info(f"   No match in Sleeper: {stats['skipped_no_match']}")
    logger.info(f"   No depth_chart_position: {stats['skipped_no_position']}")
    logger.info(f"   Already same: {stats['skipped_same']}")
    
    if not updates:
        logger.info("No updates needed!")
        return stats
    
    # Show sample updates
    logger.info(f"\n📝 Sample updates (first 10):")
    for update in updates[:10]:
        logger.info(f"   {update['name']}: {update['old_pos']} → {update['new_pos']}")
    
    if dry_run:
        logger.info(f"\n[DRY RUN] Would update {len(updates)} players")
        stats["updated"] = len(updates)
        return stats
    
    # Perform updates in batches
    logger.info(f"\n📤 Updating {len(updates)} players...")
    
    batch_size = 100
    for i in range(0, len(updates), batch_size):
        batch = updates[i:i + batch_size]
        
        for update in batch:
            try:
                client.table("nba_players_hr") \
                    .update({"depth_chart_pos": update["new_pos"]}) \
                    .eq("nba_player_id", update["nba_player_id"]) \
                    .execute()
                stats["updated"] += 1
            except Exception as e:
                logger.error(f"Failed to update {update['name']}: {e}")
                stats["failed"] += 1
        
        logger.info(f"   Processed {min(i + batch_size, len(updates))}/{len(updates)}")
    
    return stats


def main():
    parser = argparse.ArgumentParser(description="Update depth chart positions from Sleeper API")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without updating")
    args = parser.parse_args()
    
    logger.info("=" * 70)
    logger.info("Update Depth Chart Positions from Sleeper API")
    logger.info("=" * 70)
    logger.info(f"Mode: {'DRY RUN' if args.dry_run else 'LIVE UPDATE'}")
    logger.info(f"Time: {datetime.now(timezone.utc).isoformat()}")
    logger.info("=" * 70)
    
    # Initialize
    client = get_supabase_client()
    
    # Fetch Sleeper data
    sleeper_players = fetch_sleeper_players()
    
    # Get our players with sleeper IDs
    db_players = get_players_with_sleeper_id(client)
    
    # Update
    stats = update_depth_chart_positions(
        client,
        sleeper_players,
        db_players,
        dry_run=args.dry_run
    )
    
    # Summary
    logger.info("\n" + "=" * 70)
    logger.info("SUMMARY")
    logger.info("=" * 70)
    logger.info(f"Total players processed: {stats['total']}")
    logger.info(f"  ✅ Updated: {stats['updated']}")
    logger.info(f"  ⏭️  Skipped (no match): {stats['skipped_no_match']}")
    logger.info(f"  ⏭️  Skipped (no position): {stats['skipped_no_position']}")
    logger.info(f"  ⏭️  Skipped (same value): {stats['skipped_same']}")
    logger.info(f"  ❌ Failed: {stats['failed']}")
    logger.info("=" * 70)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.warning("\n⚠️  Interrupted by user")
        sys.exit(1)
    except Exception as exc:
        logger.exception(f"❌ Failed: {exc}")
        sys.exit(1)

