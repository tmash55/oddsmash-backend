#!/usr/bin/env python3
"""
Sync Odds Player IDs to nba_players_hr table.

Fetches player data from OddsBlaze API and matches to existing NBA players
using fuzzy name matching + team abbreviation. Updates odds_player_id and
related fields in nba_players_hr.

Requires ODDSBLAZE_API_KEY environment variable (loaded from .env).

Usage:
    python sync_odds_player_ids.py --dry-run
    python sync_odds_player_ids.py
    python sync_odds_player_ids.py --min-score 90
"""

import argparse
import os
import sys
from collections import defaultdict
from datetime import datetime
from typing import Dict, List, Optional, Set, Tuple

import requests
from dotenv import load_dotenv
from loguru import logger
from rapidfuzz import fuzz, process
from supabase import Client, create_client

# ============================================================================
# Configuration
# ============================================================================

load_dotenv("/opt/oddsmash/.env", override=False)

logger.add(
    "/opt/oddsmash/logs/odds_player_sync.log",
    rotation="10 MB",
    retention="30 days",
    level="INFO",
)

# OddsBlaze API Configuration (matches ingestor pattern)
ODDS_API_URL = os.getenv("ODDSBLAZE_API_URL", "https://odds.oddsblaze.com/")
ODDSBLAZE_API_KEY = os.environ.get("ODDSBLAZE_API_KEY")
if not ODDSBLAZE_API_KEY:
    raise RuntimeError("ODDSBLAZE_API_KEY not set in environment")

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
# Odds API
# ============================================================================


def fetch_odds_data(sportsbook: str = "fanduel-yourway", league: str = "nba") -> dict:
    """Fetch odds data from OddsBlaze API."""
    params = {
        "key": ODDSBLAZE_API_KEY,
        "sportsbook": sportsbook,
        "league": league,
    }
    
    logger.info(f"Fetching odds data from {ODDS_API_URL}")
    try:
        response = requests.get(ODDS_API_URL, params=params, timeout=30)
        response.raise_for_status()
        data = response.json()
        logger.info(f"✅ Fetched odds data updated at: {data.get('updated', 'N/A')}")
        return data
    except requests.exceptions.RequestException as exc:
        logger.error(f"Failed to fetch odds data: {exc}")
        raise


def extract_unique_players(odds_data: dict) -> List[Dict]:
    """
    Extract unique players from odds data.
    
    Returns list of player objects with:
    - odds_player_id
    - name
    - position
    - number
    - odds_team_id
    - odds_team_name
    - odds_team_abbr
    """
    players_dict = {}  # Use dict to dedupe by player ID
    
    events = odds_data.get("events", [])
    logger.info(f"Processing {len(events)} events")
    
    for event in events:
        odds = event.get("odds", [])
        for odd in odds:
            player = odd.get("player")
            if not player:
                continue
            
            player_id = player.get("id")
            if not player_id or player_id in players_dict:
                continue
            
            team = player.get("team", {})
            
            players_dict[player_id] = {
                "odds_player_id": player_id,
                "name": player.get("name", "").strip(),
                "position": player.get("position", ""),
                "number": player.get("number", ""),
                "odds_team_id": team.get("id", ""),
                "odds_team_name": team.get("name", ""),
                "odds_team_abbr": team.get("abbreviation", ""),
            }
    
    players = list(players_dict.values())
    logger.info(f"Extracted {len(players)} unique players from odds data")
    return players


# ============================================================================
# NBA Players Database
# ============================================================================


def load_nba_players(client: Client) -> List[Dict]:
    """Load all NBA players from nba_players_hr table."""
    logger.info("Loading NBA players from database...")
    
    try:
        # Fetch ALL players (Supabase default limit is 1000, we need to override)
        # Only load active players to speed up matching
        response = client.table("nba_players_hr").select(
            "id, nba_player_id, name, first_name, last_name, team_id, odds_player_id, status"
        ).eq("status", "active").limit(5000).execute()
        
        players = response.data
        logger.info(f"Loaded {len(players)} active NBA players from database")
        
        # Also fetch team abbreviations for matching
        teams_response = client.table("nba_teams").select("team_id, abbreviation").execute()
        team_abbr_map = {t["team_id"]: t["abbreviation"] for t in teams_response.data}
        
        logger.debug(f"Loaded {len(team_abbr_map)} team abbreviations")
        
        # Add team abbreviation to each player
        for player in players:
            team_id = player.get("team_id")
            player["team_abbr"] = team_abbr_map.get(team_id, "") if team_id else ""
        
        # Count how many have team abbreviations
        players_with_teams = sum(1 for p in players if p.get("team_abbr"))
        logger.info(f"{players_with_teams}/{len(players)} players have team abbreviations")
        
        return players
    except Exception as exc:
        logger.error(f"Failed to load NBA players: {exc}")
        raise


# ============================================================================
# Fuzzy Matching
# ============================================================================


def normalize_name(name: str) -> str:
    """Normalize player name for matching."""
    if not name:
        return ""
    # Remove Jr., Sr., III, IV, etc.
    name = name.replace(" Jr.", "").replace(" Sr.", "").replace(" III", "").replace(" II", "").replace(" IV", "")
    # Remove periods and extra spaces
    name = name.replace(".", "").strip()
    # Handle special characters (like ë → e)
    import unicodedata
    name = unicodedata.normalize('NFKD', name).encode('ASCII', 'ignore').decode('ASCII')
    # Convert to lowercase
    return name.lower()


def find_best_match(
    odds_player: Dict,
    nba_players: List[Dict],
    min_score: int = 85
) -> Tuple[Optional[Dict], int, str]:
    """
    Find best matching NBA player for an odds player.
    
    Returns:
        (matched_player, score, match_type)
        match_type can be: "exact", "fuzzy", "fuzzy+team", "none"
    """
    odds_name = normalize_name(odds_player["name"])
    odds_team = odds_player["odds_team_abbr"]
    
    # First try: Exact name match
    for nba_player in nba_players:
        nba_name = normalize_name(nba_player.get("name", ""))
        if odds_name == nba_name:
            logger.debug(f"Exact match: {odds_player['name']} = {nba_player['name']}")
            return nba_player, 100, "exact"
    
    # Second try: Fuzzy match on name
    nba_names = [normalize_name(p.get("name", "")) for p in nba_players]
    
    # Get top 5 fuzzy matches
    matches = process.extract(
        odds_name,
        nba_names,
        scorer=fuzz.ratio,
        limit=5
    )
    
    if not matches or matches[0][1] < min_score:
        return None, 0, "none"
    
    # Check if top match is same team (if we have team info)
    best_match_idx = nba_names.index(matches[0][0])
    best_player = nba_players[best_match_idx]
    best_score = matches[0][1]
    
    # If team matches, boost confidence
    if odds_team and best_player.get("team_abbr") == odds_team:
        logger.debug(f"Fuzzy+Team match: {odds_player['name']} -> {best_player['name']} (team: {odds_team}, score: {best_score})")
        return best_player, best_score, "fuzzy+team"
    
    # Check if any of top 5 matches have matching team
    for match_name, score, _ in matches:  # rapidfuzz returns (match, score, index)
        if score < min_score:
            break
        idx = nba_names.index(match_name)
        player = nba_players[idx]
        if odds_team and player.get("team_abbr") == odds_team:
            logger.debug(f"Fuzzy+Team match (not top): {odds_player['name']} -> {player['name']} (team: {odds_team}, score: {score})")
            return player, score, "fuzzy+team"
    
    # Return best fuzzy match even without team confirmation
    logger.debug(f"Fuzzy match: {odds_player['name']} -> {best_player['name']} (score: {best_score})")
    return best_player, best_score, "fuzzy"


# ============================================================================
# Database Updates
# ============================================================================


def update_player_odds_ids(
    client: Client,
    nba_player_id: str,
    nba_player_name: str,
    odds_data: Dict,
    dry_run: bool = False
) -> bool:
    """Update NBA player record with odds IDs."""
    update_data = {
        "odds_player_id": odds_data["odds_player_id"],
        "odds_team_id": odds_data["odds_team_id"],
        "odds_team_name": odds_data["odds_team_name"],
        "odds_team_abbr": odds_data["odds_team_abbr"],
    }
    
    if dry_run:
        logger.info(f"[DRY RUN] Would update '{nba_player_name}' → odds_id: {odds_data['odds_player_id'][:8]}...")
        return True
    
    try:
        client.table("nba_players_hr").update(update_data).eq("id", nba_player_id).execute()
        logger.success(f"✅ Updated '{nba_player_name}' → odds_id: {odds_data['odds_player_id'][:8]}... (team: {odds_data['odds_team_abbr']})")
        return True
    except Exception as exc:
        logger.error(f"❌ Failed to update '{nba_player_name}': {exc}")
        return False


# ============================================================================
# Main Logic
# ============================================================================


def sync_odds_players(min_score: int = 85, dry_run: bool = False) -> None:
    """Main sync logic."""
    logger.info("=" * 60)
    logger.info("Odds Player ID Sync")
    logger.info(f"Min Match Score: {min_score}")
    logger.info(f"Dry Run: {dry_run}")
    logger.info("=" * 60)
    
    # Fetch odds data
    odds_data = fetch_odds_data()
    odds_players = extract_unique_players(odds_data)
    
    if not odds_players:
        logger.warning("No players found in odds data; aborting.")
        return
    
    # Load NBA players
    client = supabase_client()
    nba_players = load_nba_players(client)
    
    # Match players
    results = {
        "exact": [],
        "fuzzy": [],
        "fuzzy+team": [],
        "none": [],
        "already_matched": [],
    }
    
    for idx, odds_player in enumerate(odds_players, 1):
        odds_name = odds_player["name"]
        odds_team = odds_player["odds_team_abbr"]
        
        logger.debug(f"[{idx}/{len(odds_players)}] Processing: {odds_name} ({odds_team})")
        
        # Check if already matched
        existing = next(
            (p for p in nba_players if p.get("odds_player_id") == odds_player["odds_player_id"]),
            None
        )
        if existing:
            logger.info(f"⏭️  Skipped '{odds_name}' - already has odds_player_id (matched to: {existing['name']})")
            results["already_matched"].append({
                "odds_name": odds_name,
                "nba_name": existing["name"],
                "team": odds_team,
            })
            continue
        
        # Find match (higher threshold for fuzzy matches without team)
        match, score, match_type = find_best_match(odds_player, nba_players, min_score)
        
        # Skip fuzzy matches without team confirmation if score is low
        if match_type == "fuzzy" and score < 95:
            logger.warning(f"⚠️  Skipped '{odds_name}' - fuzzy match too uncertain (score: {score:.1f}, would match: {match['name']})")
            results["none"].append({
                "name": odds_name,
                "team": odds_team,
                "position": odds_player["position"],
                "reason": f"Fuzzy match too uncertain (score: {score:.1f}, matched: {match['name']})"
            })
            continue
        
        if match_type == "none":
            logger.warning(f"❌ No match found for '{odds_name}' ({odds_team})")
            results["none"].append({
                "name": odds_name,
                "team": odds_team,
                "position": odds_player["position"],
            })
            continue
        
        # Update database
        logger.info(f"🔄 Matching '{odds_name}' → '{match['name']}' ({match_type}, score: {score:.1f})")
        success = update_player_odds_ids(client, match["id"], match["name"], odds_player, dry_run)
        
        if success:
            results[match_type].append({
                "odds_name": odds_name,
                "nba_name": match["name"],
                "team": odds_team,
                "score": score,
            })
    
    # Calculate totals
    total_updated = len(results['exact']) + len(results['fuzzy+team']) + len(results['fuzzy'])
    total_skipped = len(results['already_matched'])
    total_failed = len(results['none'])
    
    # Report results
    logger.info("=" * 60)
    logger.info("📊 SYNC RESULTS SUMMARY")
    logger.info("=" * 60)
    logger.info(f"Total odds players processed: {len(odds_players)}")
    logger.info(f"Total NBA players in database: {len(nba_players)}")
    logger.info("")
    logger.info(f"✅ Successfully updated: {total_updated}")
    logger.info(f"   - Exact name matches: {len(results['exact'])}")
    logger.info(f"   - Fuzzy + team matches: {len(results['fuzzy+team'])}")
    logger.info(f"   - Fuzzy matches (no team): {len(results['fuzzy'])}")
    logger.info(f"⏭️  Skipped (already matched): {total_skipped}")
    logger.info(f"❌ Failed to match: {total_failed}")
    logger.info("")
    
    # Show exact matches if verbose
    if results["exact"]:
        logger.debug(f"Exact matches ({len(results['exact'])}):")
        for match in results["exact"][:10]:
            logger.debug(f"  ✓ {match['odds_name']} ({match['team']})")
    
    # Show already matched
    if results["already_matched"]:
        logger.info(f"Already matched players ({len(results['already_matched'])}):")
        for match in results["already_matched"][:5]:
            logger.info(f"  ⏭️  {match['odds_name']} → {match['nba_name']} (team: {match['team']})")
        if len(results["already_matched"]) > 5:
            logger.info(f"  ... and {len(results['already_matched']) - 5} more")
    
    # Show fuzzy matches for review
    if results["fuzzy"]:
        logger.warning(f"Fuzzy matches without team confirmation ({len(results['fuzzy'])}) - REVIEW THESE:")
        for match in results["fuzzy"]:
            logger.warning(f"  ⚠️  {match['odds_name']} → {match['nba_name']} (score: {match['score']:.1f})")
    
    # Show unmatched players
    if results["none"]:
        logger.warning(f"Unmatched players ({len(results['none'])} total) - first 20:")
        for player in results["none"][:20]:
            reason = player.get("reason", "")
            if reason:
                logger.warning(f"  ❌ {player['name']} ({player['team']}, {player['position']}) - {reason}")
            else:
                logger.warning(f"  ❌ {player['name']} ({player['team']}, {player['position']})")
        if len(results["none"]) > 20:
            logger.warning(f"  ... and {len(results['none']) - 20} more unmatched")
    
    logger.info("=" * 60)
    if dry_run:
        logger.info("✅ DRY RUN COMPLETE - No changes made to database")
    else:
        logger.info("✅ SYNC COMPLETE")
        if total_updated > 0:
            logger.info(f"   {total_updated} players now have odds_player_id")
        if total_failed > 0:
            logger.info(f"   {total_failed} players still need manual matching")
    logger.info("=" * 60)


# ============================================================================
# CLI
# ============================================================================


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sync odds player IDs to nba_players_hr table",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Dry run (recommended first)
  python sync_odds_player_ids.py --dry-run

  # Actual sync
  python sync_odds_player_ids.py

  # More strict matching (90% threshold)
  python sync_odds_player_ids.py --min-score 90

Note: Requires ODDSBLAZE_API_KEY in environment (.env file)
        """
    )
    parser.add_argument(
        "--min-score",
        type=int,
        default=85,
        help="Minimum fuzzy match score (0-100, default: 85)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Don't actually update database, just show what would be updated",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    
    try:
        sync_odds_players(
            min_score=args.min_score,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        logger.exception(f"Sync failed: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()

