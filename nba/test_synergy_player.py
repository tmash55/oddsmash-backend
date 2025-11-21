#!/usr/bin/env python3
"""
Test script for NBA Synergy Play Type data - Player Offense

This fetches play type breakdown for a specific player.
Shows how a player scores: isolation, P&R, transition, etc.

Usage:
    python test_synergy_player.py
    python test_synergy_player.py --player-id 203507
    python test_synergy_player.py --player-name "Giannis Antetokounmpo"
"""

import argparse
import time
import pandas as pd
from nba_api.stats.endpoints import SynergyPlayTypes
from nba_api.stats.static import players

# All offensive play types
PLAY_TYPES = [
    "Transition",
    "Isolation", 
    "PRBallHandler",   # Pick & Roll Ball Handler
    "PRRollman",       # Pick & Roll Roll Man
    "Postup",
    "Spotup",
    "Handoff",
    "Cut",
    "OffScreen",
    "OffRebound",      # Putbacks
    "Misc"
]

PLAY_TYPE_DISPLAY = {
    "Transition": "Transition",
    "Isolation": "Isolation",
    "PRBallHandler": "PNR Ball Handler",
    "PRRollman": "PNR Roll Man",
    "Postup": "Post Up",
    "Spotup": "Spot Up",
    "Handoff": "Handoff",
    "Cut": "Cut",
    "OffScreen": "Off Screen",
    "OffRebound": "Putbacks",
    "Misc": "Other"
}


def find_player_id(player_name: str) -> int:
    """Find player ID by name."""
    all_players = players.get_active_players()
    for p in all_players:
        if player_name.lower() in p['full_name'].lower():
            print(f"Found: {p['full_name']} (ID: {p['id']})")
            return p['id']
    raise ValueError(f"Player not found: {player_name}")


def fetch_player_play_types(player_id: int, season: str = "2024-25") -> pd.DataFrame:
    """
    Fetch offensive play type breakdown for a player.
    
    Returns DataFrame with all play types and their stats.
    """
    all_data = []
    
    print(f"\n🏀 Fetching play type data for player {player_id}...")
    print("-" * 60)
    
    for play_type in PLAY_TYPES:
        try:
            print(f"  Fetching {play_type}...", end=" ")
            
            synergy = SynergyPlayTypes(
                league_id="00",
                season=season,
                season_type_all_star="Regular Season",
                play_type_nullable=play_type,
                type_grouping_nullable="offensive",
                player_or_team_abbreviation="P",  # Player level
            )
            
            df = synergy.get_data_frames()[0]
            
            # Filter to specific player
            player_df = df[df['PLAYER_ID'] == player_id]
            
            if not player_df.empty:
                player_df = player_df.copy()
                player_df['PLAY_TYPE'] = play_type
                player_df['PLAY_TYPE_DISPLAY'] = PLAY_TYPE_DISPLAY.get(play_type, play_type)
                all_data.append(player_df)
                print(f"✅ Found {len(player_df)} rows")
            else:
                print(f"⚠️ No data")
            
            time.sleep(0.6)  # Rate limit
            
        except Exception as e:
            print(f"❌ Error: {e}")
            continue
    
    if all_data:
        return pd.concat(all_data, ignore_index=True)
    return pd.DataFrame()


def display_results(df: pd.DataFrame, player_name: str = "Player"):
    """Display play type breakdown in a nice format like betting sites."""
    if df.empty:
        print("\n❌ No data found!")
        return
    
    print(f"\n{'=' * 70}")
    print(f"📊 PLAY TYPE ANALYSIS - {player_name}")
    print(f"{'=' * 70}")
    
    # Calculate derived stats
    result = df.copy()
    
    # Get games played (use first row, should be same for all)
    gp = result['GP'].iloc[0] if 'GP' in result.columns else 1
    
    # Calculate Points Per Game for each play type
    if 'PTS' in result.columns:
        result['PPG'] = (result['PTS'] / gp).round(1)
    
    # Calculate % of total points (not possessions)
    total_pts = result['PTS'].sum() if 'PTS' in result.columns else 1
    if 'PTS' in result.columns:
        result['PCT_OF_PTS'] = ((result['PTS'] / total_pts) * 100).round(0).astype(int)
    
    # Create display column: "6.1 (18%)"
    if 'PPG' in result.columns and 'PCT_OF_PTS' in result.columns:
        result['PTS_DISPLAY'] = result['PPG'].astype(str) + ' (' + result['PCT_OF_PTS'].astype(str) + '%)'
    
    # Sort by points (most to least)
    result = result.sort_values('PTS', ascending=False)
    
    # Display columns
    print(f"\n{'Play Type':<20} {'Points/Game':<15} {'PPP':<8} {'FG%':<8} {'Pctl':<6}")
    print("-" * 60)
    
    for _, row in result.iterrows():
        play_type = row.get('PLAY_TYPE_DISPLAY', row.get('PLAY_TYPE', '?'))
        pts_display = row.get('PTS_DISPLAY', '?')
        ppp = f"{row.get('PPP', 0):.2f}" if pd.notna(row.get('PPP')) else '?'
        fg_pct = f"{row.get('FG_PCT', 0)*100:.0f}%" if pd.notna(row.get('FG_PCT')) else '?'
        pctl = f"{row.get('PERCENTILE', 0):.0f}" if pd.notna(row.get('PERCENTILE')) else '?'
        
        print(f"{play_type:<20} {pts_display:<15} {ppp:<8} {fg_pct:<8} {pctl:<6}")
    
    # Summary
    print(f"\n{'=' * 70}")
    total_ppg = total_pts / gp if gp > 0 else 0
    print(f"📈 Total from Play Types: {total_ppg:.1f} PPG ({gp} games)")
    print(f"   (Note: May not equal total PPG due to free throws, etc.)")
    
    # Best efficiency
    if 'PPP' in result.columns:
        best_eff = result.loc[result['PPP'].idxmax()]
        print(f"\n💎 Most Efficient: {best_eff.get('PLAY_TYPE_DISPLAY', '?')} ({best_eff.get('PPP', 0):.2f} PPP)")
    
    # Most used
    if 'PTS' in result.columns:
        most_used = result.iloc[0]  # Already sorted by PTS
        print(f"🎯 Most Used: {most_used.get('PLAY_TYPE_DISPLAY', '?')} ({most_used.get('PCT_OF_PTS', 0)}% of points)")
    
    print(f"{'=' * 70}")
    
    return result


def main():
    parser = argparse.ArgumentParser(description="Fetch NBA player play type data")
    parser.add_argument("--player-id", type=int, help="NBA player ID")
    parser.add_argument("--player-name", type=str, help="Player name to search")
    parser.add_argument("--season", type=str, default="2025-26", help="Season (e.g., 2025-26)")
    args = parser.parse_args()
    
    # Default to Giannis if no player specified
    if args.player_id:
        player_id = args.player_id
        player_name = f"Player {player_id}"
    elif args.player_name:
        player_id = find_player_id(args.player_name)
        player_name = args.player_name
    else:
        # Default: Giannis Antetokounmpo
        player_id = 203507
        player_name = "Giannis Antetokounmpo"
        print(f"No player specified, defaulting to {player_name}")
    
    # Fetch data
    df = fetch_player_play_types(player_id, args.season)
    
    # Display results
    result = display_results(df, player_name)
    
    # Save to CSV with calculated fields
    if result is not None and not result.empty:
        output_file = f"play_types_player_{player_id}.csv"
        result.to_csv(output_file, index=False)
        print(f"\n💾 Saved to {output_file}")
        
        # Also print the key data in a format for debugging
        print(f"\n📋 Quick Copy Format:")
        for _, row in result.iterrows():
            pt = row.get('PLAY_TYPE_DISPLAY', '?')
            ppg = row.get('PPG', 0)
            pct = row.get('PCT_OF_PTS', 0)
            print(f"  {pt}: {ppg} ({pct}%)")


if __name__ == "__main__":
    main()

