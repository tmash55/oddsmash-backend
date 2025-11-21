#!/usr/bin/env python3
"""
NBA Players Sync - Fetch player data from NBA API and sync to nba_players_hr table.

Can be used to:
1. Look up specific missing players by ID
2. Sync all active players for a season
3. Add missing players found during box score ingestion

Usage:
    # Look up specific player
    python nba_players_sync.py --player-id 1642942

    # Sync all active players for current season
    python nba_players_sync.py --sync-all

    # Sync specific season
    python nba_players_sync.py --sync-all --season 2025-26
"""

import argparse
import os
import sys
from typing import Dict, List, Optional, Any

import pandas as pd
from dotenv import load_dotenv
from loguru import logger
from nba_api.stats.endpoints import CommonPlayerInfo, CommonAllPlayers
from supabase import Client, create_client

# ============================================================================
# Configuration
# ============================================================================

load_dotenv("/opt/oddsmash/.env", override=False)

logger.add(
    "/opt/oddsmash/logs/nba_players_sync.log",
    rotation="10 MB",
    retention="7 days",
    level="INFO",
)

# ============================================================================
# Supabase Client
# ============================================================================

_SB_CLIENT: Optional[Client] = None


def _supabase_creds() -> tuple[str, str]:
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
    return url, key


def supabase_client() -> Client:
    global _SB_CLIENT
    if _SB_CLIENT is None:
        url, key = _supabase_creds()
        _SB_CLIENT = create_client(url, key)
        logger.info(f"Supabase client initialized: {url}")
    return _SB_CLIENT


# ============================================================================
# NBA API Fetching
# ============================================================================

def fetch_player_info(player_id: int) -> Optional[Dict[str, Any]]:
    """
    Fetch detailed player information from NBA API.
    
    Returns dict with player data or None if not found.
    """
    try:
        logger.info(f"Fetching player info for ID: {player_id}")
        player_info = CommonPlayerInfo(player_id=player_id)
        df = player_info.get_data_frames()[0]
        
        if df.empty:
            logger.warning(f"No data found for player_id: {player_id}")
            return None
        
        row = df.iloc[0]
        
        # Extract player data
        player_data = {
            "player_id": int(player_id),
            "first_name": row.get("FIRST_NAME", ""),
            "last_name": row.get("LAST_NAME", ""),
            "display_name": f"{row.get('FIRST_NAME', '')} {row.get('LAST_NAME', '')}".strip(),
            "jersey_number": row.get("JERSEY", None),
            "position": row.get("POSITION", ""),
            "height": row.get("HEIGHT", ""),
            "weight": row.get("WEIGHT", ""),
            "birth_date": row.get("BIRTHDATE", None),
            "age": None,  # Calculate from birth_date if needed
            "experience": row.get("SEASON_EXP", None),
            "school": row.get("SCHOOL", ""),
            "country": row.get("COUNTRY", ""),
            "draft_year": row.get("DRAFT_YEAR", None),
            "draft_round": row.get("DRAFT_ROUND", None),
            "draft_number": row.get("DRAFT_NUMBER", None),
            "team_id": row.get("TEAM_ID", None),
            "team_name": row.get("TEAM_NAME", ""),
            "team_abbreviation": row.get("TEAM_ABBREVIATION", ""),
            "team_city": row.get("TEAM_CITY", ""),
            "is_active": True,  # If we can fetch them, they're likely active
        }
        
        # Clean up None/NaN values
        for key, value in player_data.items():
            if pd.isna(value):
                player_data[key] = None
        
        logger.info(f"✅ Found player: {player_data['display_name']} ({player_data['team_abbreviation']})")
        return player_data
        
    except Exception as exc:
        logger.error(f"Failed to fetch player {player_id}: {exc}")
        return None


def fetch_all_active_players(season: str = "2025-26") -> List[Dict[str, Any]]:
    """
    Fetch all active players for a given season.
    
    Returns list of player dicts.
    """
    try:
        logger.info(f"Fetching all active players for season {season}")
        all_players = CommonAllPlayers(season=season, is_only_current_season=1)
        df = all_players.get_data_frames()[0]
        
        if df.empty:
            logger.warning(f"No players found for season {season}")
            return []
        
        players = []
        for _, row in df.iterrows():
            player_data = {
                "player_id": int(row["PERSON_ID"]),
                "first_name": row.get("FIRST_NAME", ""),
                "last_name": row.get("LAST_NAME", ""),
                "display_name": row.get("DISPLAY_FIRST_LAST", ""),
                "jersey_number": None,  # Not in CommonAllPlayers
                "position": None,  # Not in CommonAllPlayers
                "height": None,
                "weight": None,
                "birth_date": None,
                "age": None,
                "experience": None,
                "school": None,
                "country": None,
                "draft_year": None,
                "draft_round": None,
                "draft_number": None,
                "team_id": row.get("TEAM_ID", None),
                "team_name": row.get("TEAM_NAME", ""),
                "team_abbreviation": row.get("TEAM_ABBREVIATION", ""),
                "team_city": row.get("TEAM_CITY", ""),
                "is_active": bool(row.get("IS_ACTIVE", 1)),
            }
            
            # Clean up None/NaN values
            for key, value in player_data.items():
                if pd.isna(value):
                    player_data[key] = None
            
            players.append(player_data)
        
        logger.info(f"✅ Found {len(players)} active players for season {season}")
        return players
        
    except Exception as exc:
        logger.error(f"Failed to fetch all players: {exc}")
        return []


# ============================================================================
# Database Operations
# ============================================================================

def upsert_player(client: Client, player_data: Dict[str, Any]) -> bool:
    """
    Upsert a single player to nba_players_hr table.
    
    Returns True if successful, False otherwise.
    """
    try:
        logger.info(f"Upserting player {player_data['player_id']}: {player_data['display_name']}")
        
        client.table("nba_players_hr").upsert(
            player_data,
            on_conflict="player_id"
        ).execute()
        
        logger.info(f"✅ Successfully upserted player {player_data['player_id']}")
        return True
        
    except Exception as exc:
        logger.error(f"Failed to upsert player {player_data['player_id']}: {exc}")
        return False


def upsert_players_batch(client: Client, players: List[Dict[str, Any]], chunk_size: int = 100) -> Dict[str, int]:
    """
    Upsert multiple players in batches.
    
    Returns dict with counts: {'success': X, 'failed': Y}
    """
    stats = {"success": 0, "failed": 0}
    
    for i in range(0, len(players), chunk_size):
        chunk = players[i:i + chunk_size]
        try:
            client.table("nba_players_hr").upsert(
                chunk,
                on_conflict="player_id"
            ).execute()
            stats["success"] += len(chunk)
            logger.info(f"✅ Upserted batch {i//chunk_size + 1} ({len(chunk)} players)")
        except Exception as exc:
            stats["failed"] += len(chunk)
            logger.error(f"❌ Failed to upsert batch {i//chunk_size + 1}: {exc}")
    
    return stats


# ============================================================================
# Main Functions
# ============================================================================

def lookup_player(player_id: int, upsert: bool = True) -> None:
    """Look up a specific player and optionally add to database."""
    player_data = fetch_player_info(player_id)
    
    if not player_data:
        logger.error(f"Could not find player {player_id} in NBA API")
        return
    
    # Print player info
    logger.info("=" * 60)
    logger.info("Player Information:")
    logger.info(f"  ID: {player_data['player_id']}")
    logger.info(f"  Name: {player_data['display_name']}")
    logger.info(f"  Position: {player_data['position']}")
    logger.info(f"  Team: {player_data['team_abbreviation']} ({player_data['team_name']})")
    logger.info(f"  Height: {player_data['height']}")
    logger.info(f"  Weight: {player_data['weight']}")
    logger.info(f"  Experience: {player_data['experience']} years")
    logger.info(f"  School: {player_data['school']}")
    logger.info(f"  Draft: {player_data['draft_year']} Rd {player_data['draft_round']} Pick {player_data['draft_number']}")
    logger.info("=" * 60)
    
    if upsert:
        client = supabase_client()
        success = upsert_player(client, player_data)
        if success:
            logger.info(f"✅ Player {player_id} added to nba_players_hr table")
        else:
            logger.error(f"❌ Failed to add player {player_id} to database")


def sync_all_players(season: str = "2025-26") -> None:
    """Sync all active players for a season to database."""
    players = fetch_all_active_players(season)
    
    if not players:
        logger.error("No players found to sync")
        return
    
    logger.info(f"Syncing {len(players)} players to nba_players_hr table...")
    
    client = supabase_client()
    stats = upsert_players_batch(client, players)
    
    logger.info("=" * 60)
    logger.info("Sync Complete")
    logger.info(f"  Total players: {len(players)}")
    logger.info(f"  Successfully synced: {stats['success']}")
    logger.info(f"  Failed: {stats['failed']}")
    logger.info("=" * 60)


# ============================================================================
# CLI
# ============================================================================

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sync NBA players from API to nba_players_hr table.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Look up specific missing player
  python nba_players_sync.py --player-id 1642942

  # Look up player without adding to database
  python nba_players_sync.py --player-id 1642942 --no-upsert

  # Sync all active players for current season
  python nba_players_sync.py --sync-all

  # Sync all players for specific season
  python nba_players_sync.py --sync-all --season 2024-25
        """
    )
    
    parser.add_argument(
        "--player-id",
        type=int,
        help="Look up specific player by ID",
    )
    parser.add_argument(
        "--sync-all",
        action="store_true",
        help="Sync all active players for the season",
    )
    parser.add_argument(
        "--season",
        default="2025-26",
        help="Season to sync (default: 2025-26)",
    )
    parser.add_argument(
        "--no-upsert",
        action="store_true",
        help="Look up player info without adding to database",
    )
    
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    
    if args.player_id:
        # Look up specific player
        lookup_player(args.player_id, upsert=not args.no_upsert)
    elif args.sync_all:
        # Sync all active players
        sync_all_players(args.season)
    else:
        logger.error("Please specify --player-id or --sync-all")
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        logger.exception(f"Player sync failed: {exc}")
        sys.exit(1)









