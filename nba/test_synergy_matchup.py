#!/usr/bin/env python3
"""
Test script for NBA Synergy Play Type Matchup Analysis

Combines player play type tendencies with opponent defensive weaknesses
to identify exploitable matchups.

Usage:
    python test_synergy_matchup.py --player "Giannis Antetokounmpo" --opponent MIL
    python test_synergy_matchup.py --player-id 203507 --opponent-id 1610612747
"""

import argparse
import time
import pandas as pd
from nba_api.stats.endpoints import SynergyPlayTypes
from nba_api.stats.static import players, teams

PLAY_TYPES = [
    "Transition", "Isolation", "PRBallHandler", "PRRollman",
    "Postup", "Spotup", "Handoff", "Cut", "OffScreen", "OffRebound", "Misc"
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


def find_player_id(player_name: str) -> tuple:
    """Find player ID by name. Returns (id, full_name)."""
    all_players = players.get_active_players()
    for p in all_players:
        if player_name.lower() in p['full_name'].lower():
            return p['id'], p['full_name']
    raise ValueError(f"Player not found: {player_name}")


def find_team_id(team_abbr: str) -> tuple:
    """Find team ID by abbreviation. Returns (id, name)."""
    all_teams = teams.get_teams()
    for t in all_teams:
        if t['abbreviation'].upper() == team_abbr.upper():
            return t['id'], t['full_name']
    raise ValueError(f"Team not found: {team_abbr}")


def fetch_player_offense(player_id: int, season: str) -> pd.DataFrame:
    """
    Fetch player offensive play type data.
    
    Note: NBA Synergy API only supports these SeasonTypes:
    - "Regular Season", "Pre Season", "Playoffs", "All Star"
    - NBA Cup (IST) games are NOT separately available
    
    Args:
        player_id: NBA player ID
        season: Season string (e.g., "2025-26")
    """
    all_data = []
    print(f"\n📊 Fetching player offense (Regular Season)...")
    
    for play_type in PLAY_TYPES:
        try:
            synergy = SynergyPlayTypes(
                league_id="00",
                season=season,
                season_type_all_star="Regular Season",
                play_type_nullable=play_type,
                type_grouping_nullable="offensive",
                player_or_team_abbreviation="P",
            )
            df = synergy.get_data_frames()[0]
            player_df = df[df['PLAYER_ID'] == player_id].copy()
            if not player_df.empty:
                player_df['PLAY_TYPE'] = play_type
                all_data.append(player_df)
            time.sleep(0.4)
        except Exception as e:
            print(f"  Error fetching {play_type}: {e}")
            continue
    
    return pd.concat(all_data, ignore_index=True) if all_data else pd.DataFrame()


def fetch_team_defense(team_id: int, season: str) -> pd.DataFrame:
    """
    Fetch team defensive play type data.
    
    Note: NBA Synergy API only supports these SeasonTypes:
    - "Regular Season", "Pre Season", "Playoffs", "All Star"
    - NBA Cup (IST) games are NOT separately available
    
    Args:
        team_id: NBA team ID
        season: Season string (e.g., "2025-26")
    """
    all_data = []
    print(f"🛡️ Fetching team defense (Regular Season)...")
    
    for play_type in PLAY_TYPES:
        try:
            synergy = SynergyPlayTypes(
                league_id="00",
                season=season,
                season_type_all_star="Regular Season",
                play_type_nullable=play_type,
                type_grouping_nullable="defensive",
                player_or_team_abbreviation="T",
            )
            df = synergy.get_data_frames()[0]
            team_df = df[df['TEAM_ID'] == team_id].copy()
            if not team_df.empty:
                team_df['PLAY_TYPE'] = play_type
                # Calculate rank (1 = best defense, 30 = worst)
                all_teams = df.sort_values('PPP', ascending=True).reset_index(drop=True)
                all_teams['DEF_RANK'] = range(1, len(all_teams) + 1)
                rank = all_teams[all_teams['TEAM_ID'] == team_id]['DEF_RANK'].values
                team_df['DEF_RANK'] = rank[0] if len(rank) > 0 else 15
                all_data.append(team_df)
            time.sleep(0.4)
        except Exception as e:
            print(f"  Error fetching {play_type}: {e}")
            continue
    
    return pd.concat(all_data, ignore_index=True) if all_data else pd.DataFrame()


def analyze_matchup(player_df: pd.DataFrame, defense_df: pd.DataFrame, 
                   player_name: str, opponent_name: str):
    """Analyze the matchup between player offense and team defense."""
    
    if player_df.empty or defense_df.empty:
        print("❌ Missing data for analysis!")
        return
    
    print(f"\n{'=' * 70}")
    print(f"🏀 MATCHUP ANALYSIS")
    print(f"   {player_name} vs {opponent_name}")
    print(f"{'=' * 70}")
    
    # Merge data
    merged = player_df.merge(
        defense_df[['PLAY_TYPE', 'PPP', 'DEF_RANK', 'POSS', 'PERCENTILE']],
        on='PLAY_TYPE',
        suffixes=('_OFF', '_DEF')
    )
    
    if merged.empty:
        print("❌ No matching play types!")
        return
    
    # Calculate matchup advantage
    # Higher is better: player is good (high percentile) AND defense is bad (low percentile / high rank)
    merged['OPP_WEAKNESS'] = 31 - merged['DEF_RANK']  # Higher = weaker defense
    merged['MATCHUP_SCORE'] = (
        merged['PERCENTILE_OFF'] * 0.5 +  # Player skill
        merged['OPP_WEAKNESS'] * 2 +       # Opponent weakness (weighted more)
        merged['POSS_PCT'] * 100           # Player usage
    )
    
    merged = merged.sort_values('MATCHUP_SCORE', ascending=False)
    
    # Display
    print(f"\n{'Play Type':<20} {'Player':<12} {'Opp Rank':<10} {'Advantage':<12}")
    print("-" * 54)
    
    for _, row in merged.iterrows():
        play_type = PLAY_TYPE_DISPLAY.get(row['PLAY_TYPE'], row['PLAY_TYPE'])
        player_ppp = f"{row['PPP_OFF']:.2f} PPP"
        
        # Color code opponent rank
        def_rank = int(row['DEF_RANK'])
        if def_rank >= 25:
            rank_label = f"#{def_rank} 🔥"  # Weak defense
        elif def_rank >= 15:
            rank_label = f"#{def_rank}"
        else:
            rank_label = f"#{def_rank} 🛡️"  # Strong defense
        
        # Advantage indicator
        score = row['MATCHUP_SCORE']
        if score >= 80:
            advantage = "EXPLOIT ⭐"
        elif score >= 60:
            advantage = "Favorable"
        elif score >= 40:
            advantage = "Neutral"
        else:
            advantage = "Avoid"
        
        print(f"{play_type:<20} {player_ppp:<12} {rank_label:<10} {advantage:<12}")
    
    # Top recommendation
    print(f"\n{'=' * 70}")
    best = merged.iloc[0]
    best_play = PLAY_TYPE_DISPLAY.get(best['PLAY_TYPE'], best['PLAY_TYPE'])
    print(f"🎯 TOP MATCHUP: {best_play}")
    print(f"   • Player scores {best['PPP_OFF']:.2f} PPP on this play type")
    print(f"   • {opponent_name} ranks #{int(best['DEF_RANK'])} defending it")
    print(f"   • Player uses this {best['POSS_PCT']*100:.0f}% of possessions")
    
    if len(merged) > 1:
        worst = merged.iloc[-1]
        worst_play = PLAY_TYPE_DISPLAY.get(worst['PLAY_TYPE'], worst['PLAY_TYPE'])
        print(f"\n⚠️ AVOID: {worst_play}")
        print(f"   • {opponent_name} ranks #{int(worst['DEF_RANK'])} (strong)")
    
    print(f"{'=' * 70}")
    
    return merged


def main():
    parser = argparse.ArgumentParser(description="NBA Play Type Matchup Analysis")
    parser.add_argument("--player", type=str, help="Player name")
    parser.add_argument("--player-id", type=int, help="Player ID")
    parser.add_argument("--opponent", type=str, help="Opponent team abbreviation (e.g., LAL)")
    parser.add_argument("--opponent-id", type=int, help="Opponent team ID")
    parser.add_argument("--season", type=str, default="2025-26", help="Season")
    args = parser.parse_args()
    
    # Get player
    if args.player_id:
        player_id = args.player_id
        player_name = f"Player {player_id}"
    elif args.player:
        player_id, player_name = find_player_id(args.player)
    else:
        player_id, player_name = 203507, "Giannis Antetokounmpo"
        print(f"Using default: {player_name}")
    
    # Get opponent
    if args.opponent_id:
        opponent_id = args.opponent_id
        opponent_name = f"Team {opponent_id}"
    elif args.opponent:
        opponent_id, opponent_name = find_team_id(args.opponent)
    else:
        opponent_id, opponent_name = 1610612747, "Los Angeles Lakers"
        print(f"Using default opponent: {opponent_name}")
    
    print(f"\n🏀 Analyzing: {player_name} vs {opponent_name}")
    
    # Fetch data
    player_df = fetch_player_offense(player_id, args.season)
    defense_df = fetch_team_defense(opponent_id, args.season)
    
    # Analyze
    result = analyze_matchup(player_df, defense_df, player_name, opponent_name)
    
    if result is not None and not result.empty:
        output_file = f"matchup_{player_id}_vs_{opponent_id}.csv"
        result.to_csv(output_file, index=False)
        print(f"\n💾 Saved to {output_file}")


if __name__ == "__main__":
    main()

