#!/usr/bin/env python3
"""
NBA Team Defense by Position Calculator

Calculates how each team defends against each position (PG, SG, SF, PF, C).
Sums all players at a position per game, then averages across games.

Pipeline: games → box_scores → team_defense_by_position → hit_rate_profiles

Usage:
    python calculate_team_defense_stats.py              # Calculate for current season
    python calculate_team_defense_stats.py --dry-run   # Preview without writing
    python calculate_team_defense_stats.py --season 2024-25  # Specific season
"""

import os
import sys
import argparse
from typing import Dict, List, Any, Optional
from datetime import datetime, timezone
from collections import defaultdict

import pandas as pd
from loguru import logger
from supabase import create_client, Client
from dotenv import load_dotenv

# Load environment
load_dotenv("/opt/oddsmash/.env", override=False)

# Positions to track
POSITIONS = ['PG', 'SG', 'SF', 'PF', 'C']


def get_supabase_client() -> Client:
    """Initialize Supabase client."""
    url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY") or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
    
    if not url or not key:
        logger.error(f"SUPABASE_URL found: {bool(url)}")
        logger.error(f"SUPABASE_KEY found: {bool(key)}")
        logger.error("Available env vars with SUPA: " + str([k for k in os.environ.keys() if 'SUPA' in k.upper()]))
        raise RuntimeError("Supabase credentials missing")
    
    logger.info(f"Supabase client initialized: {url[:50]}...")
    return create_client(url, key)


def fetch_all_box_scores(client: Client, season: str) -> pd.DataFrame:
    """
    Fetch all box scores for the season.
    """
    logger.info(f"Fetching box scores for season {season}...")
    
    all_data = []
    batch_size = 1000
    offset = 0
    
    while True:
        response = client.table("nba_player_box_scores") \
            .select("""
                game_id, game_date, player_id, team_id, opponent_team_id,
                pts, reb, ast, fg3m, blk, stl, tov,
                fgm, fga, fg3a, ftm, fta, oreb, dreb,
                minutes, dd2
            """) \
            .eq("season", season) \
            .neq("season_type", "Preseason") \
            .gt("minutes", 0) \
            .order("game_date", desc=True) \
            .range(offset, offset + batch_size - 1) \
            .execute()
        
        if not response.data:
            break
        
        all_data.extend(response.data)
        
        if len(response.data) < batch_size:
            break
        
        offset += batch_size
    
    logger.info(f"✅ Fetched {len(all_data)} box scores")
    return pd.DataFrame(all_data)


def fetch_players_with_positions(client: Client) -> Dict[int, str]:
    """
    Fetch all players and their positions.
    Returns dict: player_id -> position (PG, SG, SF, PF, C)
    """
    logger.info("Fetching player positions...")
    
    all_players = []
    batch_size = 1000
    offset = 0
    
    while True:
        response = client.table("nba_players_hr") \
            .select("nba_player_id, name, depth_chart_pos, position, sleeper_player_id, status") \
            .range(offset, offset + batch_size - 1) \
            .execute()
        
        if not response.data:
            break
        
        all_players.extend(response.data)
        
        if len(response.data) < batch_size:
            break
        
        offset += batch_size
    
    # Build player -> position mapping
    # Prefer depth_chart_pos, fallback to position
    player_positions = {}
    missing_depth_chart = []
    generic_position = []
    
    for player in all_players:
        player_id = player["nba_player_id"]
        depth_pos = player.get("depth_chart_pos")
        fallback_pos = player.get("position")
        name = player.get("name", "Unknown")
        sleeper_id = player.get("sleeper_player_id")
        status = player.get("status", "")
        is_active = str(status).lower() == "active"
        
        # Track players missing depth_chart_pos
        if not depth_pos and is_active:
            missing_depth_chart.append({
                "nba_id": player_id,
                "name": name,
                "sleeper_id": sleeper_id,
                "fallback_pos": fallback_pos
            })
        
        # Use depth_chart_pos if available, else fallback
        pos = depth_pos or fallback_pos
        
        # Normalize position
        if pos:
            pos = str(pos).upper()
            # Track generic positions (G, F, GF, FC)
            if pos not in POSITIONS and pos in ['G', 'F', 'GF', 'FC'] and is_active:
                generic_position.append({
                    "nba_id": player_id,
                    "name": name,
                    "sleeper_id": sleeper_id,
                    "position": pos
                })
            # Only keep specific positions
            if pos in POSITIONS:
                player_positions[player_id] = pos
    
    logger.info(f"✅ Loaded positions for {len(player_positions)} players")
    
    # Log players missing depth_chart_pos
    if missing_depth_chart:
        logger.warning(f"⚠️ {len(missing_depth_chart)} active players missing depth_chart_pos:")
        for p in missing_depth_chart[:20]:  # Show first 20
            logger.warning(f"   - {p['name']} (nba_id: {p['nba_id']}, sleeper_id: {p['sleeper_id']}, fallback: {p['fallback_pos']})")
        if len(missing_depth_chart) > 20:
            logger.warning(f"   ... and {len(missing_depth_chart) - 20} more")
    
    # Log players with generic positions
    if generic_position:
        logger.warning(f"⚠️ {len(generic_position)} active players have generic positions (not PG/SG/SF/PF/C):")
        for p in generic_position[:20]:  # Show first 20
            logger.warning(f"   - {p['name']} (nba_id: {p['nba_id']}, sleeper_id: {p['sleeper_id']}, pos: {p['position']})")
        if len(generic_position) > 20:
            logger.warning(f"   ... and {len(generic_position) - 20} more")
    
    return player_positions


def fetch_teams(client: Client) -> Dict[int, Dict]:
    """Fetch all teams."""
    response = client.table("nba_teams") \
        .select("team_id, abbreviation, name") \
        .execute()
    
    return {t["team_id"]: t for t in response.data}


def calculate_game_position_totals(
    box_scores: pd.DataFrame,
    player_positions: Dict[int, str],
    client: Client = None
) -> pd.DataFrame:
    """
    For each game, sum all players at each position.
    
    Returns DataFrame with columns:
        game_id, game_date, team_id (defending team), position, 
        total_pts, total_reb, total_ast, etc.
    """
    logger.info("Calculating position totals per game...")
    
    # Add position to box scores
    box_scores = box_scores.copy()
    box_scores["position"] = box_scores["player_id"].map(player_positions)
    
    # Track excluded box scores
    excluded = box_scores[~box_scores["position"].isin(POSITIONS)]
    excluded_player_ids = excluded["player_id"].unique()
    
    if len(excluded_player_ids) > 0:
        logger.warning(f"⚠️ {len(excluded)} box scores excluded ({len(excluded_player_ids)} unique players without valid position)")
        
        # Get player details for the excluded ones if client available
        if client:
            try:
                response = client.table("nba_players_hr") \
                    .select("nba_player_id, name, depth_chart_pos, position, sleeper_player_id") \
                    .in_("nba_player_id", list(excluded_player_ids)[:50]) \
                    .execute()
                
                logger.warning("   Players excluded from calculations:")
                for p in response.data[:15]:
                    logger.warning(f"   - {p['name']} (nba_id: {p['nba_player_id']}, sleeper_id: {p['sleeper_player_id']}, "
                                   f"depth_chart: {p['depth_chart_pos']}, pos: {p['position']})")
                if len(response.data) > 15:
                    logger.warning(f"   ... and {len(excluded_player_ids) - 15} more players")
            except Exception as e:
                logger.warning(f"   Could not fetch excluded player details: {e}")
    
    # Filter to only players with valid positions
    box_scores = box_scores[box_scores["position"].isin(POSITIONS)]
    
    logger.info(f"  {len(box_scores)} box scores have valid positions")
    
    # Group by: opponent_team_id (defending team), game_id, game_date, position
    # Sum all stats
    grouped = box_scores.groupby(
        ["opponent_team_id", "game_id", "game_date", "position"],
        as_index=False
    ).agg({
        "pts": "sum",
        "reb": "sum",
        "ast": "sum",
        "fg3m": "sum",
        "blk": "sum",
        "stl": "sum",
        "tov": "sum",
        "fgm": "sum",
        "fga": "sum",
        "fg3a": "sum",
        "ftm": "sum",
        "fta": "sum",
        "oreb": "sum",
        "dreb": "sum",
        "minutes": "sum",
        "dd2": "sum",
        "player_id": "count",  # Number of players at this position
    })
    
    # Rename columns
    grouped = grouped.rename(columns={
        "opponent_team_id": "team_id",  # This is the DEFENDING team
        "player_id": "player_count",
    })
    
    # Add combo stats
    grouped["pra"] = grouped["pts"] + grouped["reb"] + grouped["ast"]
    grouped["pr"] = grouped["pts"] + grouped["reb"]
    grouped["pa"] = grouped["pts"] + grouped["ast"]
    grouped["ra"] = grouped["reb"] + grouped["ast"]
    grouped["bs"] = grouped["blk"] + grouped["stl"]
    
    logger.info(f"✅ Calculated {len(grouped)} game-position totals")
    return grouped


def calculate_team_defense_stats(
    game_position_totals: pd.DataFrame,
    teams: Dict[int, Dict],
    season: str
) -> List[Dict[str, Any]]:
    """
    Calculate average stats for each team/position combination.
    Also calculates Last 5 game averages.
    """
    logger.info("Calculating team defense stats...")
    
    results = []
    
    for team_id, team_data in game_position_totals.groupby("team_id"):
        team_info = teams.get(team_id, {})
        team_abbr = team_info.get("abbreviation", "???")
        team_name = team_info.get("name", "Unknown")
        
        for position in POSITIONS:
            pos_data = team_data[team_data["position"] == position].copy()
            
            if len(pos_data) < 1:
                continue
            
            # Sort by date for L5 calculations
            pos_data = pos_data.sort_values("game_date", ascending=False)
            
            # All games stats
            games = len(pos_data)
            
            # Calculate averages
            stats = {
                "team_id": team_id,
                "team_abbr": team_abbr,
                "team_name": team_name,
                "position": position,
                "season": season,
                "games": games,
                
                # Scoring
                "pts_avg": round(pos_data["pts"].mean(), 1),
                "pts_min": int(pos_data["pts"].min()) if pd.notna(pos_data["pts"].min()) else 0,
                "pts_max": int(pos_data["pts"].max()) if pd.notna(pos_data["pts"].max()) else 0,
                
                # Shooting
                "fgm_avg": round(pos_data["fgm"].mean(), 1),
                "fga_avg": round(pos_data["fga"].mean(), 1),
                "fg_pct": round(pos_data["fgm"].sum() / pos_data["fga"].sum(), 3) if pos_data["fga"].sum() > 0 else None,
                
                "fg3m_avg": round(pos_data["fg3m"].mean(), 1),
                "fg3a_avg": round(pos_data["fg3a"].mean(), 1),
                "fg3_pct": round(pos_data["fg3m"].sum() / pos_data["fg3a"].sum(), 3) if pos_data["fg3a"].sum() > 0 else None,
                
                "ftm_avg": round(pos_data["ftm"].mean(), 1),
                "fta_avg": round(pos_data["fta"].mean(), 1),
                "ft_pct": round(pos_data["ftm"].sum() / pos_data["fta"].sum(), 3) if pos_data["fta"].sum() > 0 else None,
                
                # Rebounds
                "oreb_avg": round(pos_data["oreb"].mean(), 1),
                "dreb_avg": round(pos_data["dreb"].mean(), 1),
                "reb_avg": round(pos_data["reb"].mean(), 1),
                "reb_min": int(pos_data["reb"].min()),
                "reb_max": int(pos_data["reb"].max()),
                
                # Playmaking & Other
                "ast_avg": round(pos_data["ast"].mean(), 1),
                "ast_min": int(pos_data["ast"].min()),
                "ast_max": int(pos_data["ast"].max()),
                
                "stl_avg": round(pos_data["stl"].mean(), 1),
                "blk_avg": round(pos_data["blk"].mean(), 1),
                "tov_avg": round(pos_data["tov"].mean(), 1),
                
                # Combos
                "pra_avg": round(pos_data["pra"].mean(), 1),
                "pr_avg": round(pos_data["pr"].mean(), 1),
                "pa_avg": round(pos_data["pa"].mean(), 1),
                "ra_avg": round(pos_data["ra"].mean(), 1),
                "bs_avg": round(pos_data["bs"].mean(), 1),
                
                # Double-doubles
                "dd2_total": int(pos_data["dd2"].fillna(0).sum()),
                "dd2_pct": round(pos_data["dd2"].fillna(0).sum() / games, 3) if games > 0 else None,
                
                # Minutes
                "minutes_avg": round(pos_data["minutes"].mean(), 1),
                
                # Metadata
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            
            # Trending stats: L5, L10, L15, L20
            for window, prefix in [(5, "l5"), (10, "l10"), (15, "l15"), (20, "l20")]:
                if len(pos_data) >= window:
                    window_data = pos_data.head(window)
                    stats[f"{prefix}_pts_avg"] = round(window_data["pts"].mean(), 1)
                    stats[f"{prefix}_reb_avg"] = round(window_data["reb"].mean(), 1)
                    stats[f"{prefix}_ast_avg"] = round(window_data["ast"].mean(), 1)
                    stats[f"{prefix}_fg3m_avg"] = round(window_data["fg3m"].mean(), 1)
                    stats[f"{prefix}_stl_avg"] = round(window_data["stl"].mean(), 1)
                    stats[f"{prefix}_blk_avg"] = round(window_data["blk"].mean(), 1)
                    stats[f"{prefix}_tov_avg"] = round(window_data["tov"].mean(), 1)
                    stats[f"{prefix}_pra_avg"] = round(window_data["pra"].mean(), 1)
                    stats[f"{prefix}_pr_avg"] = round(window_data["pr"].mean(), 1)
                    stats[f"{prefix}_pa_avg"] = round(window_data["pa"].mean(), 1)
                    stats[f"{prefix}_ra_avg"] = round(window_data["ra"].mean(), 1)
                    stats[f"{prefix}_bs_avg"] = round(window_data["bs"].mean(), 1)
                else:
                    # Not enough games for this window
                    for stat_name in ["pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pra", "pr", "pa", "ra", "bs"]:
                        stats[f"{prefix}_{stat_name}_avg"] = None
            
            results.append(stats)
    
    logger.info(f"✅ Calculated stats for {len(results)} team/position combinations")
    return results


def calculate_rankings(stats: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Calculate rankings for each position.
    Rank 1 = allows least (best defense) = hardest matchup
    Rank 30 = allows most (worst defense) = easiest matchup
    """
    logger.info("Calculating rankings...")
    
    df = pd.DataFrame(stats)
    
    for position in POSITIONS:
        pos_mask = df["position"] == position
        
        # Core stats - rank ascending (least allowed = rank 1 = best defense)
        df.loc[pos_mask, "pts_rank"] = df.loc[pos_mask, "pts_avg"].rank(ascending=True, method="min")
        df.loc[pos_mask, "reb_rank"] = df.loc[pos_mask, "reb_avg"].rank(ascending=True, method="min")
        df.loc[pos_mask, "ast_rank"] = df.loc[pos_mask, "ast_avg"].rank(ascending=True, method="min")
        
        # Additional single stats
        df.loc[pos_mask, "fg3m_rank"] = df.loc[pos_mask, "fg3m_avg"].rank(ascending=True, method="min")
        df.loc[pos_mask, "stl_rank"] = df.loc[pos_mask, "stl_avg"].rank(ascending=True, method="min")
        df.loc[pos_mask, "blk_rank"] = df.loc[pos_mask, "blk_avg"].rank(ascending=True, method="min")
        df.loc[pos_mask, "tov_rank"] = df.loc[pos_mask, "tov_avg"].rank(ascending=True, method="min")
        
        # Combo stats
        df.loc[pos_mask, "pra_rank"] = df.loc[pos_mask, "pra_avg"].rank(ascending=True, method="min")
        df.loc[pos_mask, "pr_rank"] = df.loc[pos_mask, "pr_avg"].rank(ascending=True, method="min")
        df.loc[pos_mask, "pa_rank"] = df.loc[pos_mask, "pa_avg"].rank(ascending=True, method="min")
        df.loc[pos_mask, "ra_rank"] = df.loc[pos_mask, "ra_avg"].rank(ascending=True, method="min")
        df.loc[pos_mask, "bs_rank"] = df.loc[pos_mask, "bs_avg"].rank(ascending=True, method="min")
        
        # Shooting volume stats
        df.loc[pos_mask, "fgm_rank"] = df.loc[pos_mask, "fgm_avg"].rank(ascending=True, method="min")
        df.loc[pos_mask, "fga_rank"] = df.loc[pos_mask, "fga_avg"].rank(ascending=True, method="min")
        df.loc[pos_mask, "fg3a_rank"] = df.loc[pos_mask, "fg3a_avg"].rank(ascending=True, method="min")
        df.loc[pos_mask, "ftm_rank"] = df.loc[pos_mask, "ftm_avg"].rank(ascending=True, method="min")
        df.loc[pos_mask, "fta_rank"] = df.loc[pos_mask, "fta_avg"].rank(ascending=True, method="min")
        
        # Shooting efficiency (higher % allowed = worse defense = higher rank number)
        df.loc[pos_mask, "fg_pct_rank"] = df.loc[pos_mask, "fg_pct"].rank(ascending=True, method="min", na_option="bottom")
        df.loc[pos_mask, "fg3_pct_rank"] = df.loc[pos_mask, "fg3_pct"].rank(ascending=True, method="min", na_option="bottom")
        df.loc[pos_mask, "ft_pct_rank"] = df.loc[pos_mask, "ft_pct"].rank(ascending=True, method="min", na_option="bottom")
        
        # Rebounding breakdown
        df.loc[pos_mask, "oreb_rank"] = df.loc[pos_mask, "oreb_avg"].rank(ascending=True, method="min")
        df.loc[pos_mask, "dreb_rank"] = df.loc[pos_mask, "dreb_avg"].rank(ascending=True, method="min")
        
        # Minutes & Double-doubles
        df.loc[pos_mask, "minutes_rank"] = df.loc[pos_mask, "minutes_avg"].rank(ascending=True, method="min")
        df.loc[pos_mask, "dd2_pct_rank"] = df.loc[pos_mask, "dd2_pct"].rank(ascending=True, method="min", na_option="bottom")
        
        # Trending ranks (L5, L10, L15, L20)
        # Rank 1 = allows least = best defense = hardest matchup
        trending_stats = ["pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pra", "pr", "pa", "ra", "bs"]
        for window in ["l5", "l10", "l15", "l20"]:
            for stat in trending_stats:
                avg_col = f"{window}_{stat}_avg"
                rank_col = f"{window}_{stat}_rank"
                if avg_col in df.columns:
                    df.loc[pos_mask, rank_col] = df.loc[pos_mask, avg_col].rank(
                        ascending=True, method="min", na_option="bottom"
                    )
    
    # Convert rank columns to integers
    rank_cols = [
        # Core
        "pts_rank", "reb_rank", "ast_rank",
        # Single stats
        "fg3m_rank", "stl_rank", "blk_rank", "tov_rank",
        # Combos
        "pra_rank", "pr_rank", "pa_rank", "ra_rank", "bs_rank",
        # Shooting volume
        "fgm_rank", "fga_rank", "fg3a_rank", "ftm_rank", "fta_rank",
        # Shooting efficiency
        "fg_pct_rank", "fg3_pct_rank", "ft_pct_rank",
        # Rebounds breakdown
        "oreb_rank", "dreb_rank",
        # Other
        "minutes_rank", "dd2_pct_rank"
    ]
    
    # Add trending rank columns
    for window in ["l5", "l10", "l15", "l20"]:
        for stat in ["pts", "reb", "ast", "fg3m", "stl", "blk", "tov", "pra", "pr", "pa", "ra", "bs"]:
            rank_cols.append(f"{window}_{stat}_rank")
    
    for col in rank_cols:
        if col in df.columns:
            df[col] = df[col].fillna(0).astype(int)
    
    return df.to_dict("records")


def upsert_team_defense_stats(
    client: Client,
    stats: List[Dict[str, Any]],
    dry_run: bool = False
) -> int:
    """Upsert stats to database."""
    if dry_run:
        logger.info(f"[DRY RUN] Would upsert {len(stats)} records")
        return len(stats)
    
    if not stats:
        return 0
    
    logger.info(f"Upserting {len(stats)} team defense records...")
    
    # Upsert in batches
    batch_size = 100
    success = 0
    
    for i in range(0, len(stats), batch_size):
        batch = stats[i:i + batch_size]
        
        try:
            client.table("nba_team_defense_by_position") \
                .upsert(batch, on_conflict="team_id,position,season") \
                .execute()
            success += len(batch)
        except Exception as e:
            logger.error(f"Failed to upsert batch: {e}")
    
    logger.info(f"✅ Upserted {success} records")
    return success


def main():
    parser = argparse.ArgumentParser(description="Calculate team defense by position stats")
    parser.add_argument("--season", default="2025-26", help="Season (e.g., 2025-26)")
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing")
    args = parser.parse_args()
    
    logger.info("=" * 70)
    logger.info("NBA Team Defense by Position Calculator")
    logger.info("=" * 70)
    logger.info(f"Season: {args.season}")
    logger.info(f"Mode: {'DRY RUN' if args.dry_run else 'LIVE UPDATE'}")
    logger.info(f"Time: {datetime.now(timezone.utc).isoformat()}")
    logger.info("=" * 70)
    
    # Initialize
    client = get_supabase_client()
    
    # Fetch data
    box_scores = fetch_all_box_scores(client, args.season)
    if box_scores.empty:
        logger.warning("No box scores found!")
        return
    
    player_positions = fetch_players_with_positions(client)
    teams = fetch_teams(client)
    
    # Calculate game-level position totals
    game_position_totals = calculate_game_position_totals(box_scores, player_positions, client)
    
    # Calculate team defense stats
    stats = calculate_team_defense_stats(game_position_totals, teams, args.season)
    
    # Calculate rankings
    stats = calculate_rankings(stats)
    
    # Show sample
    logger.info("\n📊 Sample results:")
    for stat in stats[:5]:
        logger.info(f"  {stat['team_abbr']} vs {stat['position']}: "
                   f"{stat['pts_avg']} PPG (rank {stat.get('pts_rank', '?')}), "
                   f"{stat['games']} games")
    
    # Upsert
    success = upsert_team_defense_stats(client, stats, args.dry_run)
    
    # Summary
    logger.info("\n" + "=" * 70)
    logger.info("SUMMARY")
    logger.info("=" * 70)
    logger.info(f"Total records: {len(stats)}")
    logger.info(f"Teams: {len(set(s['team_id'] for s in stats))}")
    logger.info(f"Positions: {POSITIONS}")
    logger.info(f"Upserted: {success}")
    logger.info("=" * 70)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.warning("\n⚠️ Interrupted by user")
        sys.exit(1)
    except Exception as exc:
        logger.exception(f"❌ Failed: {exc}")
        sys.exit(1)

