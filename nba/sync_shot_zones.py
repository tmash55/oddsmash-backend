#!/usr/bin/env python3
"""
Sync Shot Zone Data from NBA.com

Fetches player shooting zones and team defensive shot zone data,
then upserts to database tables.

Tables:
  - nba_player_shot_zones: Player shooting breakdown by zone
  - nba_team_defense_shot_zones: Team defense (opponent shooting) by zone

Usage:
  python nba/sync_shot_zones.py
  python nba/sync_shot_zones.py --dry-run
  python nba/sync_shot_zones.py --season 2024-25
"""

import os
import sys
import time
import math
import argparse
from datetime import datetime, timezone
from typing import Dict, List, Any, Optional

import numpy as np

from dotenv import load_dotenv
from loguru import logger

# Load environment variables
load_dotenv("/opt/oddsmash/.env", override=False)
load_dotenv()

# NBA API imports
try:
    from nba_api.stats.endpoints import leaguedashplayershotlocations, leaguedashteamshotlocations
    from nba_api.stats.static import players
except ImportError:
    logger.error("nba_api not installed. Run: pip install nba_api")
    sys.exit(1)

# Supabase client
from supabase import Client, create_client
from postgrest.exceptions import APIError

# ============================================================================
# Configuration
# ============================================================================

DEFAULT_SEASON = "2025-26"
API_DELAY_SECONDS = 1.0  # Delay between API calls to avoid rate limiting

# Zones we track (with point values for scoring calculation)
ZONES = [
    ("Restricted Area", 2),
    ("In The Paint (Non-RA)", 2),
    ("Mid-Range", 2),
    ("Left Corner 3", 3),
    ("Right Corner 3", 3),
    ("Above the Break 3", 3),
]

# ============================================================================
# Supabase Client
# ============================================================================

_supabase_client: Optional[Client] = None


def get_supabase_client() -> Client:
    """Get or create Supabase client."""
    global _supabase_client
    if _supabase_client is None:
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
        
        _supabase_client = create_client(url, key)
        logger.info(f"Supabase client initialized: {url}")
    return _supabase_client


# ============================================================================
# Helper Functions
# ============================================================================

def to_python_type(val: Any) -> Any:
    """Convert numpy types to Python native types for JSON serialization."""
    if val is None:
        return None
    
    # Handle numpy types
    if isinstance(val, (np.integer, np.int64, np.int32)):
        return int(val)
    if isinstance(val, (np.floating, np.float64, np.float32)):
        f = float(val)
        # Handle NaN and Infinity
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    if hasattr(val, 'item'):  # other numpy scalar
        return val.item()
    
    # Handle regular Python floats with NaN/Inf
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val):
            return None
    
    return val


def to_int(val: Any) -> Optional[int]:
    """Convert value to int, handling floats and numpy types."""
    if val is None:
        return None
    try:
        return int(to_python_type(val))
    except (ValueError, TypeError):
        return None


def flatten_columns(df) -> None:
    """Flatten multi-level column names in-place."""
    if len(df.columns) > 0 and isinstance(df.columns[0], tuple):
        df.columns = ['_'.join(filter(None, map(str, col))).strip('_') for col in df.columns]


# ============================================================================
# Fetch Active Players
# ============================================================================

def fetch_active_player_ids() -> List[int]:
    """Get list of active player IDs from our database."""
    client = get_supabase_client()
    
    response = client.table("nba_players_hr") \
        .select("nba_player_id") \
        .eq("status", "active") \
        .not_.is_("sleeper_player_id", "null") \
        .execute()
    
    player_ids = [row["nba_player_id"] for row in response.data]
    logger.info(f"Found {len(player_ids)} active players in database")
    return player_ids


# ============================================================================
# Fetch Player Shot Zones
# ============================================================================

def fetch_all_player_shot_zones(season: str) -> List[Dict]:
    """Fetch shot zone data for all players."""
    logger.info(f"Fetching player shot zone data for season {season}...")
    
    try:
        response = leaguedashplayershotlocations.LeagueDashPlayerShotLocations(
            season=season,
            season_type_all_star="Regular Season",
            per_mode_detailed="Totals",  # Get totals, not per-game
        )
        
        df = response.get_data_frames()[0]
        flatten_columns(df)
        
        logger.info(f"  → Retrieved {len(df)} player records from NBA.com")
        
        # Get active player IDs to filter
        active_player_ids = set(fetch_active_player_ids())
        
        results = []
        
        for _, row in df.iterrows():
            player_id = to_python_type(row.get('PLAYER_ID'))
            
            # Only process active players in our database
            if player_id not in active_player_ids:
                continue
            
            # Calculate total points across all zones for pct_of_total
            total_points = 0
            zone_data = []
            
            for zone, pts_value in ZONES:
                fgm = to_int(row.get(f'{zone}_FGM', 0)) or 0
                fga = to_int(row.get(f'{zone}_FGA', 0)) or 0
                points = fgm * pts_value
                total_points += points
                
                zone_data.append({
                    'zone': zone,
                    'fgm': fgm,
                    'fga': fga,
                    'fg_pct': to_python_type(row.get(f'{zone}_FG_PCT', 0)) or 0,
                    'points': points,
                    'pts_value': pts_value,
                })
            
            # Now calculate pct_of_total for each zone
            for zd in zone_data:
                pct_of_total = round((zd['points'] / total_points * 100), 2) if total_points > 0 else 0
                fg_pct_val = to_python_type(zd['fg_pct'])
                
                results.append({
                    'player_id': int(player_id),
                    'season': season,
                    'zone': zd['zone'],
                    'fgm': int(zd['fgm']),
                    'fga': int(zd['fga']),
                    'fg_pct': round(fg_pct_val, 3) if fg_pct_val else None,
                    'points': int(zd['points']),
                    'pct_of_total': float(pct_of_total),
                    'updated_at': datetime.now(timezone.utc).isoformat(),
                })
        
        logger.info(f"  → Processed {len(results)} zone records for {len(results) // len(ZONES)} players")
        return results
        
    except Exception as e:
        logger.error(f"Error fetching player shot zones: {e}")
        import traceback
        traceback.print_exc()
        return []


# ============================================================================
# Fetch Team Defense Shot Zones
# ============================================================================

def fetch_all_team_defense_shot_zones(season: str) -> List[Dict]:
    """Fetch defensive shot zone data for all teams (what opponents shoot against them)."""
    logger.info(f"Fetching team defense shot zone data for season {season}...")
    
    try:
        # KEY: Use measure_type_simple='Opponent' to get what opponents shoot against the team
        response = leaguedashteamshotlocations.LeagueDashTeamShotLocations(
            season=season,
            season_type_all_star="Regular Season",
            per_mode_detailed="Totals",
            measure_type_simple="Opponent",  # This gets OPPONENT stats (defensive view)
        )
        
        df = response.get_data_frames()[0]
        flatten_columns(df)
        
        logger.info(f"  → Retrieved {len(df)} team records from NBA.com")
        
        results = []
        
        for zone, _ in ZONES:
            pct_col = f'{zone}_OPP_FG_PCT'
            fgm_col = f'{zone}_OPP_FGM'
            fga_col = f'{zone}_OPP_FGA'
            
            if pct_col not in df.columns:
                logger.warning(f"Column {pct_col} not found, skipping zone {zone}")
                continue
            
            # Sort by FG% allowed ascending (Rank 1 = best defense = lowest FG%)
            df_sorted = df.sort_values(pct_col, ascending=True).reset_index(drop=True)
            
            for rank_idx, row in df_sorted.iterrows():
                team_id = to_int(row.get('TEAM_ID'))
                rank = rank_idx + 1  # 1-indexed rank
                
                results.append({
                    'team_id': team_id,
                    'season': season,
                    'zone': zone,
                    'opp_fgm': to_int(row.get(fgm_col, 0)) or 0,
                    'opp_fga': to_int(row.get(fga_col, 0)) or 0,
                    'opp_fg_pct': round(to_python_type(row.get(pct_col, 0)) or 0, 3),
                    'rank': rank,
                    'updated_at': datetime.now(timezone.utc).isoformat(),
                })
        
        logger.info(f"  → Processed {len(results)} zone records for {len(df)} teams")
        return results
        
    except Exception as e:
        logger.error(f"Error fetching team defense shot zones: {e}")
        import traceback
        traceback.print_exc()
        return []


# ============================================================================
# Upsert Functions
# ============================================================================

def upsert_player_shot_zones(records: List[Dict], dry_run: bool = False) -> int:
    """Upsert player shot zone records to database."""
    if not records:
        logger.info("No player shot zone records to upsert")
        return 0
    
    if dry_run:
        logger.info(f"[DRY RUN] Would upsert {len(records)} player shot zone records")
        return len(records)
    
    client = get_supabase_client()
    
    try:
        # Batch upsert in chunks
        batch_size = 500
        total_upserted = 0
        
        for i in range(0, len(records), batch_size):
            batch = records[i:i + batch_size]
            client.table("nba_player_shot_zones") \
                .upsert(batch, on_conflict="player_id,season,zone") \
                .execute()
            total_upserted += len(batch)
            logger.info(f"  → Upserted batch {i // batch_size + 1}: {len(batch)} records")
        
        logger.info(f"✅ Upserted {total_upserted} player shot zone records")
        return total_upserted
        
    except APIError as e:
        logger.error(f"❌ Failed to upsert player shot zones: {e}")
        return 0


def upsert_team_defense_shot_zones(records: List[Dict], dry_run: bool = False) -> int:
    """Upsert team defense shot zone records to database."""
    if not records:
        logger.info("No team defense shot zone records to upsert")
        return 0
    
    if dry_run:
        logger.info(f"[DRY RUN] Would upsert {len(records)} team defense shot zone records")
        return len(records)
    
    client = get_supabase_client()
    
    try:
        client.table("nba_team_defense_shot_zones") \
            .upsert(records, on_conflict="team_id,season,zone") \
            .execute()
        
        logger.info(f"✅ Upserted {len(records)} team defense shot zone records")
        return len(records)
        
    except APIError as e:
        logger.error(f"❌ Failed to upsert team defense shot zones: {e}")
        return 0


# ============================================================================
# Main Sync Function
# ============================================================================

def sync_all_shot_zones(season: str, dry_run: bool = False) -> Dict[str, int]:
    """Main function to sync all shot zone data."""
    logger.info(f"{'='*60}")
    logger.info(f"Starting Shot Zone Sync for Season {season}")
    logger.info(f"{'='*60}")
    
    results = {
        'player_zones': 0,
        'team_defense_zones': 0,
    }
    
    # 1. Fetch and upsert team defense shot zones first
    logger.info("\n📊 Step 1: Team Defense Shot Zones")
    team_defense_records = fetch_all_team_defense_shot_zones(season)
    time.sleep(API_DELAY_SECONDS)
    results['team_defense_zones'] = upsert_team_defense_shot_zones(team_defense_records, dry_run)
    
    # 2. Fetch and upsert player shot zones
    logger.info("\n📊 Step 2: Player Shot Zones")
    player_records = fetch_all_player_shot_zones(season)
    results['player_zones'] = upsert_player_shot_zones(player_records, dry_run)
    
    # Summary
    logger.info(f"\n{'='*60}")
    logger.info("✅ Shot Zone Sync Complete!")
    logger.info(f"  Team Defense Zones: {results['team_defense_zones']} records")
    logger.info(f"  Player Shot Zones: {results['player_zones']} records")
    logger.info(f"{'='*60}")
    
    return results


# ============================================================================
# CLI
# ============================================================================

def parse_args():
    parser = argparse.ArgumentParser(description="Sync NBA shot zone data")
    parser.add_argument(
        "--season",
        type=str,
        default=DEFAULT_SEASON,
        help=f"NBA season (default: {DEFAULT_SEASON})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run without writing to database",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    
    # Configure logging
    logger.remove()
    logger.add(sys.stderr, level=args.log_level)
    
    if args.dry_run:
        logger.info("🔍 DRY RUN MODE - No database changes will be made")
    
    try:
        sync_all_shot_zones(args.season, args.dry_run)
    except Exception as e:
        logger.error(f"❌ Sync failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()

