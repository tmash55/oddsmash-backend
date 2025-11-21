#!/usr/bin/env python3
"""
Sync NBA Play Type Data from NBA.com Synergy Stats

This script fetches:
1. Player offensive play type stats (Synergy)
2. Team defensive play type stats (Synergy)
3. Team FTA allowed (for Free Throws defense ranking)

Run daily at 6 AM ET to keep data fresh.

Usage:
    python nba/sync_play_types.py --season 2025-26
    python nba/sync_play_types.py --dry-run
    python nba/sync_play_types.py --players-only
    python nba/sync_play_types.py --teams-only
"""

import os
import sys
import time
import argparse
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from loguru import logger
from supabase import Client, create_client
from postgrest.exceptions import APIError
from dotenv import load_dotenv

# Load environment from VPS path (works on local too if file doesn't exist)
load_dotenv("/opt/oddsmash/.env", override=False)

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# NBA API imports
from nba_api.stats.endpoints import synergyplaytypes, leaguedashteamstats, playergamelog
from nba_api.stats.static import players as nba_players, teams as nba_teams
import numpy as np


def to_python_type(val):
    """Convert numpy types to native Python types for JSON serialization."""
    if val is None:
        return None
    if isinstance(val, (np.integer, np.int64, np.int32)):
        return int(val)
    if isinstance(val, (np.floating, np.float64, np.float32)):
        return float(val)
    if isinstance(val, np.ndarray):
        return val.tolist()
    return val

# ============================================================================
# Configuration
# ============================================================================

# Play types available in Synergy
SYNERGY_PLAY_TYPES = [
    "Isolation",
    "PRBallHandler",
    "PRRollman",
    "Postup",
    "Spotup",
    "Handoff",
    "Cut",
    "OffScreen",
    "Transition",
    "Putbacks",
    "Misc",
]

# Rate limiting - be nice to NBA.com
API_DELAY_SECONDS = 0.6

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
# Data Fetching Functions
# ============================================================================

def fetch_all_team_ids() -> List[int]:
    """Get all NBA team IDs."""
    teams = nba_teams.get_teams()
    return [t['id'] for t in teams]


def fetch_all_player_ids_from_db() -> List[int]:
    """Get active player IDs with sleeper_player_id from our database."""
    client = get_supabase_client()
    response = (
        client.table("nba_players_hr")
        .select("nba_player_id")
        .eq("status", "active")
        .not_.is_("sleeper_player_id", "null")
        .execute()
    )
    return [p["nba_player_id"] for p in response.data if p.get("nba_player_id")]


def fetch_all_players_play_type(
    play_type: str,
    season: str,
    player_ids_set: set,
) -> List[Dict[str, Any]]:
    """
    Fetch play type stats for ALL players in one API call, 
    then filter to only our players. Much faster than per-player calls.
    """
    results = []
    
    try:
        response = synergyplaytypes.SynergyPlayTypes(
            player_or_team_abbreviation="P",
            season=season,
            season_type_all_star="Regular Season",
            play_type_nullable=play_type,
            type_grouping_nullable="offensive",
        )
        
        df = response.get_data_frames()[0]
        
        if df.empty:
            return results
        
        # Filter to only our players
        for _, row in df.iterrows():
            player_id = to_python_type(row.get("PLAYER_ID"))
            if player_id not in player_ids_set:
                continue
            
            gp = to_python_type(row.get("GP", 0)) or 0
            pts = to_python_type(row.get("PTS", 0)) or 0
            
            results.append({
                "player_id": player_id,
                "season": season,
                "play_type": play_type,
                "games_played": gp,
                "possessions": to_python_type(row.get("POSS")),
                "points": pts,
                "points_per_game": round(pts / gp, 2) if gp > 0 else 0,
                "ppp": to_python_type(row.get("PPP")),
                "fg_pct": to_python_type(row.get("FG_PCT")),
                "efg_pct": to_python_type(row.get("EFG_PCT")),
                "percentile": to_python_type(row.get("PERCENTILE")),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            })
        
        logger.info(f"  → {play_type}: found {len(results)} of our players")
        
    except Exception as e:
        logger.warning(f"Error fetching {play_type}: {e}")
    
    return results


def fetch_all_players_free_throws_from_db(
    player_ids: List[int],
    season: str,
    player_gp_map: Dict[int, int],
) -> List[Dict]:
    """
    Fetch free throw stats for all players from our nba_player_box_scores table.
    
    IMPORTANT: We only use the OLDEST N games to match Synergy's data lag.
    Synergy is typically 1-2 games behind, so if Synergy shows GP=19,
    we skip the newest 2 games and only sum FT from the oldest 19.
    """
    client = get_supabase_client()
    
    # Fetch all box scores with game_date for ordering
    logger.info(f"Fetching FT data from nba_player_box_scores for season {season}...")
    
    try:
        response = (
            client.table("nba_player_box_scores")
            .select("player_id, ftm, fta, game_date")
            .eq("season", season)
            .neq("season_type", "Preseason")  # Exclude preseason games
            .in_("player_id", player_ids)
            .execute()
        )
        
        if not response.data:
            logger.warning("No box score data found")
            return []
        
        # Group games by player
        from collections import defaultdict
        player_games = defaultdict(list)
        
        for row in response.data:
            pid = row["player_id"]
            player_games[pid].append({
                "ftm": row.get("ftm") or 0,
                "fta": row.get("fta") or 0,
                "game_date": row.get("game_date"),
            })
        
        # Sort each player's games by date ASCENDING (oldest first)
        for pid in player_games:
            player_games[pid].sort(key=lambda x: x["game_date"] or "")
        
        results = []
        for player_id, games in player_games.items():
            # Get Synergy GP to determine how many games to include
            synergy_gp = player_gp_map.get(player_id, 0)
            
            # Only take the OLDEST N games to match Synergy lag
            # (games are already sorted oldest first)
            if synergy_gp > 0 and synergy_gp < len(games):
                games_to_use = games[:synergy_gp]  # Take oldest N games
            else:
                games_to_use = games
            
            gp = len(games_to_use)
            if gp == 0:
                continue
            
            # Sum FTM/FTA from only the games we're using
            total_ftm = sum(g["ftm"] for g in games_to_use)
            total_fta = sum(g["fta"] for g in games_to_use)
            
            results.append({
                "player_id": player_id,
                "season": season,
                "play_type": "FreeThrows",
                "games_played": gp,
                "possessions": total_fta,
                "points": total_ftm,
                "points_per_game": round(total_ftm / gp, 2) if gp > 0 else 0,
                "ppp": round(total_ftm / total_fta, 3) if total_fta > 0 else 0,
                "fg_pct": round(total_ftm / total_fta, 3) if total_fta > 0 else 0,
                "efg_pct": None,
                "percentile": None,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            })
        
        logger.info(f"  → FreeThrows: found {len(results)} players from box scores (using oldest games to match Synergy)")
        return results
        
    except Exception as e:
        logger.error(f"Error fetching FT from database: {e}")
        return []


def fetch_team_defense_play_types(season: str) -> List[Dict[str, Any]]:
    """Fetch defensive play type stats for all teams."""
    results = []
    team_ids = fetch_all_team_ids()
    
    for play_type in SYNERGY_PLAY_TYPES:
        logger.info(f"Fetching {play_type} defense for all teams...")
        
        try:
            response = synergyplaytypes.SynergyPlayTypes(
                player_or_team_abbreviation="T",
                season=season,
                season_type_all_star="Regular Season",
                play_type_nullable=play_type,
                type_grouping_nullable="defensive",
            )
            
            df = response.get_data_frames()[0]
            
            if df.empty:
                logger.warning(f"No data for {play_type} defense")
                time.sleep(API_DELAY_SECONDS)
                continue
            
            # Calculate PPP rank (1 = best defense = lowest PPP allowed)
            df_sorted = df.sort_values('PPP', ascending=True).reset_index(drop=True)
            df_sorted['ppp_rank'] = df_sorted.index + 1
            
            for team_id in team_ids:
                team_data = df_sorted[df_sorted['TEAM_ID'] == team_id]
                
                if not team_data.empty:
                    row = team_data.iloc[0]
                    results.append({
                        "team_id": to_python_type(team_id),
                        "season": season,
                        "play_type": play_type,
                        "games_played": to_python_type(row.get("GP")),
                        "possessions": to_python_type(row.get("POSS")),
                        "points_allowed": to_python_type(row.get("PTS")),
                        "ppp_allowed": to_python_type(row.get("PPP")),
                        "fg_pct_allowed": to_python_type(row.get("FG_PCT")),
                        "efg_pct_allowed": to_python_type(row.get("EFG_PCT")),
                        "percentile": to_python_type(row.get("PERCENTILE")),
                        "ppp_rank": to_python_type(row.get("ppp_rank", 0)),
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    })
            
            time.sleep(API_DELAY_SECONDS)
            
        except Exception as e:
            logger.error(f"Error fetching {play_type} defense: {e}")
            time.sleep(API_DELAY_SECONDS)
    
    return results


def fetch_team_fta_defense(season: str) -> List[Dict[str, Any]]:
    """Fetch FTA allowed stats for all teams."""
    logger.info("Fetching team FTA allowed stats...")
    
    try:
        response = leaguedashteamstats.LeagueDashTeamStats(
            season=season,
            season_type_all_star="Regular Season",
            measure_type_detailed_defense="Opponent",
        )
        
        df = response.get_data_frames()[0]
        
        if df.empty:
            logger.warning("No FTA defense data found")
            return []
        
        # Calculate FTA per game first (fairer comparison across different GP)
        df['fta_per_game'] = df['OPP_FTA'] / df['GP']
        
        # Rank by FTA PER GAME (least = rank 1 = best defense = hardest matchup)
        # Rank 1 = allows fewest FTA/game = best at preventing fouls
        # Rank 30 = allows most FTA/game = worst at preventing fouls = easiest matchup
        df_sorted = df.sort_values('fta_per_game', ascending=True).reset_index(drop=True)
        df_sorted['fta_rank'] = df_sorted.index + 1
        
        results = []
        for _, row in df_sorted.iterrows():
            gp = to_python_type(row.get('GP', 1)) or 1
            fta = to_python_type(row.get('OPP_FTA', 0)) or 0
            
            results.append({
                "team_id": to_python_type(row['TEAM_ID']),
                "season": season,
                "games_played": int(gp),
                "fta_allowed": int(fta),  # Must be int, not float
                "fta_per_game": round(fta / gp, 2),
                "fta_rank": to_python_type(row['fta_rank']),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            })
        
        return results
        
    except Exception as e:
        logger.error(f"Error fetching FTA defense: {e}")
        return []


# ============================================================================
# Database Upsert Functions
# ============================================================================

def upsert_player_play_types(data: List[Dict], dry_run: bool = False) -> int:
    """Upsert player play type data to database."""
    if not data:
        return 0
    
    if dry_run:
        logger.info(f"[DRY RUN] Would upsert {len(data)} player play type records")
        return len(data)
    
    client = get_supabase_client()
    
    try:
        client.table("nba_player_play_types").upsert(
            data,
            on_conflict="player_id,season,play_type"
        ).execute()
        logger.info(f"✅ Upserted {len(data)} player play type records")
        return len(data)
    except APIError as e:
        logger.error(f"❌ Failed to upsert player play types: {e}")
        return 0


def upsert_team_defense_play_types(data: List[Dict], dry_run: bool = False) -> int:
    """Upsert team defense play type data to database."""
    if not data:
        return 0
    
    if dry_run:
        logger.info(f"[DRY RUN] Would upsert {len(data)} team defense play type records")
        return len(data)
    
    client = get_supabase_client()
    
    try:
        client.table("nba_team_defense_play_types").upsert(
            data,
            on_conflict="team_id,season,play_type"
        ).execute()
        logger.info(f"✅ Upserted {len(data)} team defense play type records")
        return len(data)
    except APIError as e:
        logger.error(f"❌ Failed to upsert team defense play types: {e}")
        return 0


def upsert_team_fta_defense(data: List[Dict], dry_run: bool = False) -> int:
    """Upsert team FTA defense data to database."""
    if not data:
        return 0
    
    if dry_run:
        logger.info(f"[DRY RUN] Would upsert {len(data)} team FTA defense records")
        return len(data)
    
    client = get_supabase_client()
    
    try:
        client.table("nba_team_fta_defense").upsert(
            data,
            on_conflict="team_id,season"
        ).execute()
        logger.info(f"✅ Upserted {len(data)} team FTA defense records")
        return len(data)
    except APIError as e:
        logger.error(f"❌ Failed to upsert team FTA defense: {e}")
        return 0


# ============================================================================
# Main Sync Functions
# ============================================================================

def sync_team_defense(season: str, dry_run: bool = False) -> Dict[str, int]:
    """Sync all team defensive data."""
    logger.info("=" * 60)
    logger.info("Syncing Team Defense Play Types")
    logger.info("=" * 60)
    
    # Synergy play types
    defense_data = fetch_team_defense_play_types(season)
    defense_count = upsert_team_defense_play_types(defense_data, dry_run)
    
    # FTA defense
    fta_data = fetch_team_fta_defense(season)
    fta_count = upsert_team_fta_defense(fta_data, dry_run)
    
    return {
        "defense_play_types": defense_count,
        "fta_defense": fta_count,
    }


def sync_player_offense(season: str, dry_run: bool = False) -> Dict[str, int]:
    """
    Sync all player offensive play type data.
    
    OPTIMIZED: Fetches ALL players per play type in 11 API calls,
    instead of 11 calls per player. ~1 minute instead of ~65 minutes.
    """
    logger.info("=" * 60)
    logger.info("Syncing Player Offensive Play Types (Batch Mode)")
    logger.info("=" * 60)
    
    player_ids = fetch_all_player_ids_from_db()
    player_ids_set = set(player_ids)
    logger.info(f"Found {len(player_ids)} active players in database")
    
    all_data = []
    
    # Fetch each play type (gets ALL players in one call)
    for play_type in SYNERGY_PLAY_TYPES:
        logger.info(f"Fetching {play_type} for all players...")
        play_type_data = fetch_all_players_play_type(play_type, season, player_ids_set)
        all_data.extend(play_type_data)
        time.sleep(API_DELAY_SECONDS)
    
    logger.info(f"Synergy data: {len(all_data)} total records")
    
    # Group by player to calculate pct_of_total and add Free Throws
    from collections import defaultdict
    player_data_map = defaultdict(list)
    for record in all_data:
        player_data_map[record['player_id']].append(record)
    
    # Build GP map for FT scaling
    player_gp_map = {}
    for player_id, records in player_data_map.items():
        max_gp = max((r.get('games_played', 0) or 0) for r in records) if records else 0
        player_gp_map[player_id] = max_gp
    
    # Fetch Free Throws from our database (much faster than NBA API!)
    ft_records = fetch_all_players_free_throws_from_db(
        list(player_data_map.keys()),
        season,
        player_gp_map,
    )
    
    # Calculate pct_of_total and recalculate pts_per_game using MAX games_played
    # (This matches how the test script calculates it - all play types use same GP)
    for player_id, records in player_data_map.items():
        # Find matching FT record
        ft_record = next((ft for ft in ft_records if ft['player_id'] == player_id), None)
        
        # Get max games_played across all play types (like test script)
        max_gp = max((r.get('games_played', 0) or 0) for r in records) if records else 0
        
        # Calculate total points (including FT)
        total_pts = sum((r.get('points', 0) or 0) for r in records)
        if ft_record:
            total_pts += ft_record.get('points', 0) or 0
        
        # Update pct_of_total AND recalculate pts_per_game using max GP
        for r in records:
            pts = r.get('points', 0) or 0
            r['pct_of_total'] = round(100 * pts / total_pts, 2) if total_pts > 0 else 0
            # Recalculate PPG using max GP (consistent with test script)
            r['points_per_game'] = round(pts / max_gp, 2) if max_gp > 0 else 0
        
        if ft_record:
            ft_pts = ft_record.get('points', 0) or 0
            ft_record['pct_of_total'] = round(100 * ft_pts / total_pts, 2) if total_pts > 0 else 0
            # Also recalculate FT PPG using max GP
            ft_record['points_per_game'] = round(ft_pts / max_gp, 2) if max_gp > 0 else 0
            ft_record['games_played'] = max_gp  # Update GP to match
    
    # Combine all data
    all_data.extend(ft_records)
    
    logger.info(f"Total records to upsert: {len(all_data)}")
    
    # Upsert all at once (or in batches if too large)
    count = 0
    batch_size = 1000
    for i in range(0, len(all_data), batch_size):
        batch = all_data[i:i + batch_size]
        count += upsert_player_play_types(batch, dry_run)
    
    return {
        "players_processed": len(player_data_map),
        "records_upserted": count,
    }


def sync_all(season: str, dry_run: bool = False):
    """Run full sync of all play type data."""
    start_time = datetime.now()
    
    logger.info("=" * 70)
    logger.info("NBA Play Type Sync - Full Run")
    logger.info("=" * 70)
    logger.info(f"Season: {season}")
    logger.info(f"Dry Run: {dry_run}")
    logger.info(f"Started: {start_time.isoformat()}")
    logger.info("=" * 70)
    
    # Sync teams first (faster)
    team_results = sync_team_defense(season, dry_run)
    
    # Sync players (slower)
    player_results = sync_player_offense(season, dry_run)
    
    end_time = datetime.now()
    duration = end_time - start_time
    
    logger.info("=" * 70)
    logger.info("SYNC COMPLETE")
    logger.info("=" * 70)
    logger.info(f"Team Defense Records: {team_results['defense_play_types']}")
    logger.info(f"Team FTA Records: {team_results['fta_defense']}")
    logger.info(f"Players Processed: {player_results['players_processed']}")
    logger.info(f"Player Records: {player_results['records_upserted']}")
    logger.info(f"Duration: {duration}")
    logger.info("=" * 70)


# ============================================================================
# CLI
# ============================================================================

def parse_args():
    parser = argparse.ArgumentParser(description="Sync NBA play type data")
    parser.add_argument("--season", default="2025-26", help="NBA season (e.g., 2025-26)")
    parser.add_argument("--dry-run", action="store_true", help="Don't write to database")
    parser.add_argument("--teams-only", action="store_true", help="Only sync team defense data")
    parser.add_argument("--players-only", action="store_true", help="Only sync player offense data")
    parser.add_argument("--log-level", default="INFO", help="Log level (DEBUG, INFO, WARNING, ERROR)")
    return parser.parse_args()


def main():
    args = parse_args()
    
    # Configure logging
    logger.remove()
    logger.add(sys.stderr, level=args.log_level.upper())
    
    if args.teams_only:
        sync_team_defense(args.season, args.dry_run)
    elif args.players_only:
        sync_player_offense(args.season, args.dry_run)
    else:
        sync_all(args.season, args.dry_run)


if __name__ == "__main__":
    main()

