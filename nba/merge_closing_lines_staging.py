#!/usr/bin/env python3
"""
Merge closing lines from staging table into nba_player_box_scores.

This script reads from nba_closing_lines_staging and updates the corresponding
closing_ln_*, closing_price_over_*, closing_price_under_* columns in
nba_player_box_scores using game_id and player_id as the join keys.

Usage:
    # Merge all staging lines (default)
    python merge_closing_lines_staging.py

    # Dry run first to see what would be updated
    python merge_closing_lines_staging.py --dry-run

    # Merge only specific game IDs
    python merge_closing_lines_staging.py --game-ids 0022500350,0022500351

    # Merge and then clear the staging table
    python merge_closing_lines_staging.py --clear-staging

    # Filter by date (games from staging captured on this date)
    python merge_closing_lines_staging.py --date 2025-12-09
"""

import argparse
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

from dotenv import load_dotenv
from loguru import logger
from supabase import Client, create_client

# ============================================================================
# Configuration
# ============================================================================

load_dotenv("/opt/oddsmash/.env", override=False)

logger.add(
    "/opt/oddsmash/logs/merge_closing_lines.log",
    rotation="10 MB",
    retention="7 days",
    level="INFO",
)

# Market to column mapping
MARKET_CONFIG = {
    "player_points": {
        "line": "closing_ln_player_points",
        "over": "closing_price_over_player_points",
        "under": "closing_price_under_player_points",
    },
    "player_rebounds": {
        "line": "closing_ln_player_rebounds",
        "over": "closing_price_over_player_rebounds",
        "under": "closing_price_under_player_rebounds",
    },
    "player_assists": {
        "line": "closing_ln_player_assists",
        "over": "closing_price_over_player_assists",
        "under": "closing_price_under_player_assists",
    },
    "player_threes_made": {
        "line": "closing_ln_player_threes_made",
        "over": "closing_price_over_player_threes_made",
        "under": "closing_price_under_player_threes_made",
    },
    "player_blocks": {
        "line": "closing_ln_player_blocks",
        "over": "closing_price_over_player_blocks",
        "under": "closing_price_under_player_blocks",
    },
    "player_steals": {
        "line": "closing_ln_player_steals",
        "over": "closing_price_over_player_steals",
        "under": "closing_price_under_player_steals",
    },
    "player_turnovers": {
        "line": "closing_ln_player_turnovers",
        "over": "closing_price_over_player_turnovers",
        "under": "closing_price_under_player_turnovers",
    },
    "player_points_rebounds_assists": {
        "line": "closing_ln_player_points_rebounds_assists",
        "over": "closing_price_over_player_points_rebounds_assists",
        "under": "closing_price_under_player_points_rebounds_assists",
    },
    "player_points_rebounds": {
        "line": "closing_ln_player_points_rebounds",
        "over": "closing_price_over_player_points_rebounds",
        "under": "closing_price_under_player_points_rebounds",
    },
    "player_points_assists": {
        "line": "closing_ln_player_points_assists",
        "over": "closing_price_over_player_points_assists",
        "under": "closing_price_under_player_points_assists",
    },
    "player_rebounds_assists": {
        "line": "closing_ln_player_rebounds_assists",
        "over": "closing_price_over_player_rebounds_assists",
        "under": "closing_price_under_player_rebounds_assists",
    },
    "player_blocks_steals": {
        "line": "closing_ln_player_blocks_steals",
        "over": "closing_price_over_player_blocks_steals",
        "under": "closing_price_under_player_blocks_steals",
    },
}


# ============================================================================
# Supabase Client
# ============================================================================

_SB_CLIENT: Optional[Client] = None


def get_supabase_client() -> Client:
    global _SB_CLIENT
    if _SB_CLIENT is None:
        url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
        key = (
            os.getenv("SUPABASE_SERVICE_ROLE_KEY")
            or os.getenv("SUPABASE_KEY")
            or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
        )
        if not url or not key:
            raise RuntimeError("SUPABASE_URL and SUPABASE_KEY must be set")
        _SB_CLIENT = create_client(url, key)
        logger.info(f"Supabase client initialized: {url}")
    return _SB_CLIENT


# ============================================================================
# Main Logic
# ============================================================================

def fetch_staging_lines(
    client: Client,
    game_ids: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Fetch all lines from the staging table with pagination.
    
    Optionally filter by specific game_ids.
    """
    all_rows = []
    page_size = 1000
    offset = 0
    
    while True:
    query = client.table("nba_closing_lines_staging").select("*")
    
    if game_ids:
        query = query.in_("game_id", game_ids)
    
        response = query.range(offset, offset + page_size - 1).execute()
        rows = response.data or []
        
        if not rows:
            break
            
        all_rows.extend(rows)
        logger.debug(f"Fetched {len(rows)} rows (offset {offset})")
        
        if len(rows) < page_size:
            break
            
        offset += page_size
    
    logger.info(f"Fetched {len(all_rows)} total rows from nba_closing_lines_staging")
    return all_rows


def group_lines_by_player_game(
    staging_lines: List[Dict[str, Any]]
) -> Dict[tuple, Dict[str, Dict[str, Any]]]:
    """
    Group staging lines by (game_id, player_id) and then by market.
    
    Returns: {(game_id, player_id): {market: {line, over_price, under_price}}}
    """
    grouped = defaultdict(dict)
    
    for row in staging_lines:
        game_id = row.get("game_id")
        player_id = row.get("player_id")
        market = row.get("market")
        
        if not game_id or not player_id or not market:
            continue
        
        key = (int(game_id), int(player_id))
        grouped[key][market] = {
            "line": row.get("line"),
            "over_price": row.get("over_price"),
            "under_price": row.get("under_price"),
        }
    
    return dict(grouped)


def build_update_payload(markets: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """
    Build the update payload for a single box score row.
    
    Translates market names to column names using MARKET_CONFIG.
    """
    payload = {}
    
    for market, values in markets.items():
        config = MARKET_CONFIG.get(market)
        if not config:
            logger.warning(f"Unknown market: {market}")
            continue
        
        line = values.get("line")
        over_price = values.get("over_price")
        under_price = values.get("under_price")
        
        if line is not None:
            payload[config["line"]] = line
        if over_price is not None:
            payload[config["over"]] = over_price
        if under_price is not None:
            payload[config["under"]] = under_price
    
    return payload


def update_box_score(
    client: Client,
    game_id: int,
    player_id: int,
    payload: Dict[str, Any],
    dry_run: bool = False,
) -> bool:
    """
    Update a single box score row with closing line data.
    """
    if not payload:
        return False
    
    if dry_run:
        logger.info(f"[DRY RUN] Would update game={game_id}, player={player_id} with {len(payload)} fields")
        return True
    
    try:
        client.table("nba_player_box_scores") \
            .update(payload) \
            .eq("game_id", game_id) \
            .eq("player_id", player_id) \
            .execute()
        return True
    except Exception as exc:
        logger.error(f"Failed to update game={game_id}, player={player_id}: {exc}")
        return False


def clear_staging_table(
    client: Client,
    game_ids: Optional[List[str]] = None,
    dry_run: bool = False,
) -> int:
    """
    Clear rows from the staging table.
    
    If game_ids provided, only clears those. Otherwise clears all.
    """
    if dry_run:
        logger.info("[DRY RUN] Would clear staging table")
        return 0
    
    try:
        if game_ids:
            result = client.table("nba_closing_lines_staging") \
                .delete() \
                .in_("game_id", game_ids) \
                .execute()
        else:
            # Delete all - need to use a condition that matches all rows
            result = client.table("nba_closing_lines_staging") \
                .delete() \
                .neq("game_id", "IMPOSSIBLE_VALUE_THAT_WONT_MATCH") \
                .execute()
        
        deleted = len(result.data) if result.data else 0
        logger.info(f"Cleared {deleted} rows from staging table")
        return deleted
    except Exception as exc:
        logger.error(f"Failed to clear staging table: {exc}")
        return 0


def merge_staging_to_boxscores(
    game_ids: Optional[List[str]] = None,
    dry_run: bool = False,
    clear_staging: bool = False,
) -> Dict[str, int]:
    """
    Main function to merge staging lines into box scores.
    """
    client = get_supabase_client()
    
    stats = {
        "staging_rows": 0,
        "players_updated": 0,
        "markets_updated": 0,
        "errors": 0,
        "staging_cleared": 0,
    }
    
    # Fetch staging data
    staging_lines = fetch_staging_lines(client, game_ids)
    stats["staging_rows"] = len(staging_lines)
    
    if not staging_lines:
        logger.info("No staging lines to merge")
        return stats
    
    # Group by player/game
    grouped = group_lines_by_player_game(staging_lines)
    logger.info(f"Found {len(grouped)} unique player/game combinations")
    
    # Process each player/game
    for (game_id, player_id), markets in grouped.items():
        payload = build_update_payload(markets)
        
        if payload:
            success = update_box_score(client, game_id, player_id, payload, dry_run)
            if success:
                stats["players_updated"] += 1
                stats["markets_updated"] += len(payload)
            else:
                stats["errors"] += 1
    
    # Optionally clear staging
    if clear_staging and not dry_run:
        processed_game_ids = list(set(gid for gid, _ in grouped.keys()))
        stats["staging_cleared"] = clear_staging_table(client, processed_game_ids, dry_run)
    
    return stats


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Merge closing lines from staging table into box scores.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Merge all staging lines
  python merge_closing_lines_staging.py

  # Dry run first
  python merge_closing_lines_staging.py --dry-run

  # Merge specific games
  python merge_closing_lines_staging.py --game-ids 0022500350,0022500351

  # Merge and clear staging after
  python merge_closing_lines_staging.py --clear-staging
        """
    )
    parser.add_argument(
        "--game-ids",
        help="Comma-separated list of game IDs to process (default: all)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be updated without making changes",
    )
    parser.add_argument(
        "--clear-staging",
        action="store_true",
        help="Clear processed rows from staging table after merge",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    
    game_ids = None
    if args.game_ids:
        game_ids = [gid.strip() for gid in args.game_ids.split(",")]
    
    logger.info("=" * 60)
    logger.info("Merge Closing Lines from Staging")
    logger.info(f"Game IDs: {game_ids or 'all'}")
    logger.info(f"Dry Run: {args.dry_run}")
    logger.info(f"Clear Staging: {args.clear_staging}")
    logger.info("=" * 60)
    
    stats = merge_staging_to_boxscores(
        game_ids=game_ids,
        dry_run=args.dry_run,
        clear_staging=args.clear_staging,
    )
    
    logger.info("=" * 60)
    logger.info("MERGE SUMMARY")
    logger.info(f"  Staging rows processed: {stats['staging_rows']}")
    logger.info(f"  Players updated: {stats['players_updated']}")
    logger.info(f"  Market fields updated: {stats['markets_updated']}")
    logger.info(f"  Errors: {stats['errors']}")
    if args.clear_staging:
        logger.info(f"  Staging rows cleared: {stats['staging_cleared']}")
    logger.info("=" * 60)
    
    if stats["errors"] > 0:
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        logger.exception(f"Merge failed: {exc}")
        sys.exit(1)

