#!/usr/bin/env python3
"""
Test script for NBA Synergy Play Type data - Team Defense

This fetches how well each team defends against specific play types.
Shows which teams are best/worst at defending isolation, P&R, etc.

Usage:
    python test_synergy_team_defense.py
    python test_synergy_team_defense.py --play-type Isolation
    python test_synergy_team_defense.py --team-id 1610612749
"""

import argparse
import time
import pandas as pd
from nba_api.stats.endpoints import SynergyPlayTypes
from nba_api.stats.static import teams

# All play types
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


def get_team_name(team_id: int) -> str:
    """Get team name from ID."""
    all_teams = teams.get_teams()
    for t in all_teams:
        if t['id'] == team_id:
            return t['full_name']
    return f"Team {team_id}"


def fetch_team_defense_by_play_type(play_type: str, season: str = "2024-25") -> pd.DataFrame:
    """
    Fetch defensive stats for all teams against a specific play type.
    
    Lower PPP allowed = better defense.
    """
    try:
        print(f"\n🛡️ Fetching team defense vs {play_type}...")
        
        synergy = SynergyPlayTypes(
            league_id="00",
            season=season,
            season_type_all_star="Regular Season",
            play_type_nullable=play_type,
            type_grouping_nullable="defensive",  # DEFENSIVE stats
            player_or_team_abbreviation="T",     # Team level
        )
        
        df = synergy.get_data_frames()[0]
        df['PLAY_TYPE'] = play_type
        df['PLAY_TYPE_DISPLAY'] = PLAY_TYPE_DISPLAY.get(play_type, play_type)
        
        print(f"✅ Got data for {len(df)} teams")
        return df
        
    except Exception as e:
        print(f"❌ Error fetching {play_type}: {e}")
        return pd.DataFrame()


def fetch_all_play_type_defense(season: str = "2024-25") -> pd.DataFrame:
    """Fetch defensive stats for all play types."""
    all_data = []
    
    print(f"\n{'=' * 70}")
    print(f"🛡️ FETCHING TEAM DEFENSE DATA FOR ALL PLAY TYPES")
    print(f"{'=' * 70}")
    
    for play_type in PLAY_TYPES:
        df = fetch_team_defense_by_play_type(play_type, season)
        if not df.empty:
            all_data.append(df)
        time.sleep(0.6)  # Rate limit
    
    if all_data:
        return pd.concat(all_data, ignore_index=True)
    return pd.DataFrame()


def display_play_type_rankings(df: pd.DataFrame, play_type: str):
    """Display team rankings for a specific play type (defensive)."""
    if df.empty:
        print("\n❌ No data found!")
        return
    
    # Filter to play type
    pt_df = df[df['PLAY_TYPE'] == play_type].copy()
    
    if pt_df.empty:
        print(f"\n❌ No data for {play_type}")
        return
    
    print(f"\n{'=' * 70}")
    print(f"🛡️ TEAM DEFENSE vs {PLAY_TYPE_DISPLAY.get(play_type, play_type).upper()}")
    print(f"   (Lower PPP = Better Defense)")
    print(f"{'=' * 70}")
    
    # Sort by PPP (points per possession allowed) - lower is better
    if 'PPP' in pt_df.columns:
        pt_df = pt_df.sort_values('PPP', ascending=True)
        pt_df['RANK'] = range(1, len(pt_df) + 1)
    
    # Key columns
    display_cols = ['RANK', 'TEAM_ABBREVIATION', 'POSS', 'PTS', 'PPP', 'FG_PCT', 'PERCENTILE']
    available_cols = [c for c in display_cols if c in pt_df.columns]
    
    result = pt_df[available_cols].copy()
    
    # Rename
    rename_map = {
        'RANK': 'Rank',
        'TEAM_ABBREVIATION': 'Team',
        'POSS': 'Poss',
        'PTS': 'Pts Allowed',
        'PPP': 'PPP',
        'FG_PCT': 'Opp FG%',
        'PERCENTILE': 'Pctl',
    }
    result = result.rename(columns=rename_map)
    
    # Format
    if 'Opp FG%' in result.columns:
        result['Opp FG%'] = (result['Opp FG%'] * 100).round(1).astype(str) + '%'
    if 'PPP' in result.columns:
        result['PPP'] = result['PPP'].round(3)
    if 'Pctl' in result.columns:
        result['Pctl'] = result['Pctl'].round(0).astype(int)
    
    print(result.to_string(index=False))
    
    # Best and worst
    if len(pt_df) > 0:
        best = pt_df.iloc[0]
        worst = pt_df.iloc[-1]
        print(f"\n🏆 Best: {best.get('TEAM_NAME', best.get('TEAM_ABBREVIATION'))} ({best.get('PPP', 0):.3f} PPP)")
        print(f"💀 Worst: {worst.get('TEAM_NAME', worst.get('TEAM_ABBREVIATION'))} ({worst.get('PPP', 0):.3f} PPP)")


def display_team_defense_profile(df: pd.DataFrame, team_id: int):
    """Display defense profile for a specific team across all play types."""
    if df.empty:
        print("\n❌ No data found!")
        return
    
    # Filter to team
    team_df = df[df['TEAM_ID'] == team_id].copy()
    
    if team_df.empty:
        print(f"\n❌ No data for team {team_id}")
        return
    
    team_name = team_df.iloc[0].get('TEAM_NAME', f"Team {team_id}")
    
    print(f"\n{'=' * 70}")
    print(f"🛡️ DEFENSIVE PROFILE: {team_name}")
    print(f"{'=' * 70}")
    
    # Add rank within each play type
    def add_rank(group):
        group = group.sort_values('PPP', ascending=True)
        # We need to calculate rank across all teams, not just this team
        return group
    
    # Calculate ranks for each play type from full dataset
    ranks = []
    for pt in team_df['PLAY_TYPE'].unique():
        pt_all = df[df['PLAY_TYPE'] == pt].sort_values('PPP', ascending=True).reset_index(drop=True)
        pt_all['RANK'] = range(1, len(pt_all) + 1)
        team_row = pt_all[pt_all['TEAM_ID'] == team_id]
        if not team_row.empty:
            ranks.append({
                'PLAY_TYPE': pt,
                'RANK': team_row.iloc[0]['RANK'],
                'PPP': team_row.iloc[0]['PPP'],
                'POSS': team_row.iloc[0].get('POSS', 0),
                'PERCENTILE': team_row.iloc[0].get('PERCENTILE', 0),
            })
    
    result = pd.DataFrame(ranks)
    result['PLAY_TYPE_DISPLAY'] = result['PLAY_TYPE'].map(PLAY_TYPE_DISPLAY)
    
    # Sort by rank (best first)
    result = result.sort_values('RANK')
    
    # Format
    result['PPP'] = result['PPP'].round(3)
    result['RANK'] = result['RANK'].astype(int)
    
    display_df = result[['PLAY_TYPE_DISPLAY', 'RANK', 'PPP', 'POSS']].rename(columns={
        'PLAY_TYPE_DISPLAY': 'Play Type',
        'RANK': 'Rank (of 30)',
        'PPP': 'PPP Allowed',
        'POSS': 'Poss',
    })
    
    print(display_df.to_string(index=False))
    
    # Summary
    avg_rank = result['RANK'].mean()
    print(f"\n📊 Average Rank: {avg_rank:.1f}")
    
    # Best and worst play types
    best = result.iloc[0]
    worst = result.iloc[-1]
    print(f"💪 Best at defending: {best['PLAY_TYPE_DISPLAY']} (Rank {int(best['RANK'])})")
    print(f"⚠️ Worst at defending: {worst['PLAY_TYPE_DISPLAY']} (Rank {int(worst['RANK'])})")


def main():
    parser = argparse.ArgumentParser(description="Fetch NBA team defense play type data")
    parser.add_argument("--play-type", type=str, choices=PLAY_TYPES, 
                       help="Specific play type to analyze")
    parser.add_argument("--team-id", type=int, help="Team ID for defense profile")
    parser.add_argument("--team-abbr", type=str, help="Team abbreviation (e.g., MIL, LAL)")
    parser.add_argument("--season", type=str, default="2025-26", help="Season (e.g., 2025-26)")
    parser.add_argument("--all", action="store_true", help="Fetch all play types")
    args = parser.parse_args()
    
    # Fetch data
    if args.play_type and not args.all:
        # Single play type
        df = fetch_team_defense_by_play_type(args.play_type, args.season)
        display_play_type_rankings(df, args.play_type)
    else:
        # All play types
        df = fetch_all_play_type_defense(args.season)
        
        if args.team_id:
            # Show profile for specific team
            display_team_defense_profile(df, args.team_id)
        elif args.team_abbr:
            # Find team ID from abbreviation
            all_teams = teams.get_teams()
            team_id = None
            for t in all_teams:
                if t['abbreviation'].upper() == args.team_abbr.upper():
                    team_id = t['id']
                    break
            if team_id:
                display_team_defense_profile(df, team_id)
            else:
                print(f"❌ Team not found: {args.team_abbr}")
        else:
            # Default: show Isolation rankings
            print("\n" + "=" * 70)
            print("TIP: Use --play-type or --team-abbr for specific analysis")
            print("=" * 70)
            display_play_type_rankings(df, "Isolation")
    
    # Save to CSV
    if not df.empty:
        output_file = "team_defense_play_types.csv"
        df.to_csv(output_file, index=False)
        print(f"\n💾 Saved to {output_file}")


if __name__ == "__main__":
    main()

