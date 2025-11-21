#!/usr/bin/env python3
"""
Test script to fetch shot location data from NBA.com

Tests player 1628983 to see what zone data is available.
"""

from nba_api.stats.endpoints import leaguedashplayershotlocations, leaguedashteamshotlocations
from nba_api.stats.static import players, teams
import json
import time

# Player to test
PLAYER_ID = 1628983

# Team to test defense
TEAM_ID = 1610612742  # Mavericks

# Season
SEASON = "2025-26"


def get_player_name(player_id):
    """Get player name from ID."""
    all_players = players.get_players()
    for p in all_players:
        if p['id'] == player_id:
            return p['full_name']
    return f"Player {player_id}"


def fetch_shot_locations(player_id: int, season: str = "2025-26"):
    """Fetch shot location data for a player."""
    player_name = get_player_name(player_id)
    
    print(f"\n{'='*70}")
    print(f"Fetching Shot Location Data for: {player_name} ({player_id})")
    print(f"Season: {season}")
    print(f"{'='*70}\n")
    
    try:
        response = leaguedashplayershotlocations.LeagueDashPlayerShotLocations(
            season=season,
            season_type_all_star="Regular Season",
            per_mode_detailed="PerGame",  # Per game stats
        )
        
        # Get the dataframes
        dfs = response.get_data_frames()
        
        print(f"Number of dataframes returned: {len(dfs)}")
        
        for i, df in enumerate(dfs):
            print(f"\n--- DataFrame {i} ---")
            print(f"Shape: {df.shape}")
            
            # Handle multi-level columns (tuples)
            # Flatten the column names
            if isinstance(df.columns[0], tuple):
                print("Detected multi-level columns, flattening...")
                df.columns = ['_'.join(filter(None, map(str, col))).strip('_') for col in df.columns]
            
            print(f"Columns: {list(df.columns)}")
            
            # Filter for our player
            if 'PLAYER_ID' in df.columns:
                player_data = df[df['PLAYER_ID'] == player_id]
                
                if not player_data.empty:
                    print(f"\n✅ Found player data!")
                    row = player_data.iloc[0]
                    
                    # Print in a nice format
                    print(f"\nPlayer: {row.get('PLAYER_NAME', 'Unknown')}")
                    print(f"Team: {row.get('TEAM_ABBREVIATION', 'Unknown')}")
                    print(f"\n{'Zone':<25} | {'FGM':>6} | {'FGA':>6} | {'FG%':>7}")
                    print(f"{'-'*25}-+-{'-'*6}-+-{'-'*6}-+-{'-'*7}")
                    
                    # Extract zones
                    zones = [
                        'Restricted Area',
                        'In The Paint (Non-RA)',
                        'Mid-Range',
                        'Left Corner 3',
                        'Right Corner 3',
                        'Corner 3',
                        'Above the Break 3',
                        'Backcourt'
                    ]
                    
                    for zone in zones:
                        fgm_col = f"{zone}_FGM"
                        fga_col = f"{zone}_FGA"
                        pct_col = f"{zone}_FG_PCT"
                        
                        if fgm_col in df.columns:
                            fgm = row.get(fgm_col, 0) or 0
                            fga = row.get(fga_col, 0) or 0
                            pct = row.get(pct_col, 0) or 0
                            pct_display = f"{pct*100:.1f}%" if pct else "N/A"
                            print(f"{zone:<25} | {fgm:>6.1f} | {fga:>6.1f} | {pct_display:>7}")
                    
                    return row.to_dict()
                else:
                    print(f"❌ Player {player_id} not found in this dataframe")
            else:
                print("No PLAYER_ID column after flattening")
        
        return None
        
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
        return None


def fetch_shot_locations_totals(player_id: int, season: str = "2025-26"):
    """Fetch shot location totals (not per game)."""
    player_name = get_player_name(player_id)
    
    print(f"\n{'='*70}")
    print(f"Fetching Shot Location TOTALS for: {player_name} ({player_id})")
    print(f"{'='*70}\n")
    
    try:
        response = leaguedashplayershotlocations.LeagueDashPlayerShotLocations(
            season=season,
            season_type_all_star="Regular Season",
            per_mode_detailed="Totals",  # Total stats
        )
        
        dfs = response.get_data_frames()
        
        for i, df in enumerate(dfs):
            # Handle multi-level columns
            if isinstance(df.columns[0], tuple):
                df.columns = ['_'.join(filter(None, map(str, col))).strip('_') for col in df.columns]
            
            if 'PLAYER_ID' in df.columns:
                player_data = df[df['PLAYER_ID'] == player_id]
                
                if not player_data.empty:
                    print(f"✅ Found player totals!")
                    row = player_data.iloc[0]
                    
                    print(f"\nPlayer: {row.get('PLAYER_NAME', 'Unknown')}")
                    print(f"Team: {row.get('TEAM_ABBREVIATION', 'Unknown')}")
                    print(f"\n{'Zone':<25} | {'FGM':>6} | {'FGA':>6} | {'FG%':>7}")
                    print(f"{'-'*25}-+-{'-'*6}-+-{'-'*6}-+-{'-'*7}")
                    
                    # Define zones with point values
                    zones = [
                        ('Restricted Area', 2),
                        ('In The Paint (Non-RA)', 2),
                        ('Mid-Range', 2),
                        ('Left Corner 3', 3),
                        ('Right Corner 3', 3),
                        ('Above the Break 3', 3),
                    ]
                    
                    # First pass: calculate total points
                    zone_data = []
                    total_points = 0
                    total_fgm = 0
                    total_fga = 0
                    
                    for zone, pts_value in zones:
                        fgm_col = f"{zone}_FGM"
                        fga_col = f"{zone}_FGA"
                        pct_col = f"{zone}_FG_PCT"
                        
                        if fgm_col in df.columns:
                            fgm = row.get(fgm_col, 0) or 0
                            fga = row.get(fga_col, 0) or 0
                            pct = row.get(pct_col, 0) or 0
                            points = fgm * pts_value
                            
                            total_fgm += fgm
                            total_fga += fga
                            total_points += points
                            
                            zone_data.append({
                                'zone': zone,
                                'fgm': fgm,
                                'fga': fga,
                                'fg_pct': pct,
                                'points': points,
                                'pts_value': pts_value,
                            })
                    
                    # Second pass: print with % of points
                    print(f"\n{'Zone':<25} | {'FGM':>5} | {'FGA':>5} | {'FG%':>6} | {'PTS':>5} | {'% of PTS':>8}")
                    print(f"{'-'*25}-+-{'-'*5}-+-{'-'*5}-+-{'-'*6}-+-{'-'*5}-+-{'-'*8}")
                    
                    # Sort by points descending
                    zone_data.sort(key=lambda x: x['points'], reverse=True)
                    
                    for z in zone_data:
                        pct_display = f"{z['fg_pct']*100:.1f}%" if z['fg_pct'] else "N/A"
                        pct_of_pts = (z['points'] / total_points * 100) if total_points > 0 else 0
                        
                        print(f"{z['zone']:<25} | {z['fgm']:>5.0f} | {z['fga']:>5.0f} | {pct_display:>6} | {z['points']:>5.0f} | {pct_of_pts:>7.1f}%")
                    
                    print(f"{'-'*25}-+-{'-'*5}-+-{'-'*5}-+-{'-'*6}-+-{'-'*5}-+-{'-'*8}")
                    total_fg_pct = total_fgm / total_fga if total_fga > 0 else 0
                    print(f"{'TOTAL':<25} | {total_fgm:>5.0f} | {total_fga:>5.0f} | {total_fg_pct*100:>5.1f}% | {total_points:>5.0f} | {'100.0%':>8}")
                    
                    # Also show combined Corner 3 stats
                    corner_3_fgm = (row.get('Left Corner 3_FGM', 0) or 0) + (row.get('Right Corner 3_FGM', 0) or 0)
                    corner_3_fga = (row.get('Left Corner 3_FGA', 0) or 0) + (row.get('Right Corner 3_FGA', 0) or 0)
                    corner_3_pts = corner_3_fgm * 3
                    corner_3_pct = corner_3_fgm / corner_3_fga if corner_3_fga > 0 else 0
                    corner_3_pct_of_pts = (corner_3_pts / total_points * 100) if total_points > 0 else 0
                    
                    print(f"\n📊 Corner 3 Combined: {corner_3_fgm:.0f}/{corner_3_fga:.0f} ({corner_3_pct*100:.1f}%) = {corner_3_pts:.0f} pts ({corner_3_pct_of_pts:.1f}% of scoring)")
                    
                    return row.to_dict()
        
        return None
        
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
        return None


def get_team_name(team_id):
    """Get team name from ID."""
    all_teams = teams.get_teams()
    for t in all_teams:
        if t['id'] == team_id:
            return t['full_name']
    return f"Team {team_id}"


def fetch_team_defense_shot_locations(team_id: int, season: str = "2025-26"):
    """Fetch shot location defensive stats for a team (what opponents shoot against them)."""
    team_name = get_team_name(team_id)
    
    print(f"\n{'='*80}")
    print(f"Fetching DEFENSIVE Shot Location Data for: {team_name} ({team_id})")
    print(f"(What opponents shoot AGAINST this team by zone)")
    print(f"{'='*80}\n")
    
    try:
        # KEY: Use measure_type_simple='Opponent' to get what opponents shoot against the team
        response = leaguedashteamshotlocations.LeagueDashTeamShotLocations(
            season=season,
            season_type_all_star="Regular Season",
            per_mode_detailed="PerGame",
            measure_type_simple="Opponent",  # This gets OPPONENT stats (defensive view)
        )
        
        dfs = response.get_data_frames()
        
        print(f"Number of dataframes returned: {len(dfs)}")
        
        for i, df in enumerate(dfs):
            # Handle multi-level columns
            if isinstance(df.columns[0], tuple):
                df.columns = ['_'.join(filter(None, map(str, col))).strip('_') for col in df.columns]
            
            print(f"Sample columns: {list(df.columns)[:6]}...")
            
            if 'TEAM_ID' in df.columns:
                team_data = df[df['TEAM_ID'] == team_id]
                
                if not team_data.empty:
                    print(f"\n✅ Found team defensive data!")
                    row = team_data.iloc[0]
                    
                    zones = [
                        ('Restricted Area', 2),
                        ('In The Paint (Non-RA)', 2),
                        ('Mid-Range', 2),
                        ('Left Corner 3', 3),
                        ('Right Corner 3', 3),
                        ('Above the Break 3', 3),
                    ]
                    
                    # Show both ranking methods
                    print(f"\n{'Zone':<25} | {'OPP FG%':>7} | {'Rank':>5} | {'Rank*':>5} | {'Rating':>12}")
                    print(f"{'-'*25}-+-{'-'*7}-+-{'-'*5}-+-{'-'*5}-+-{'-'*12}")
                    print("                                        (1=Best) (1=Worst)")
                    
                    for zone, _ in zones:
                        # Use OPP_FG_PCT columns (opponent field goal percentage)
                        pct_col = f"{zone}_OPP_FG_PCT"
                        
                        if pct_col in df.columns:
                            # Rank method 1: ascending (Rank 1 = best defense = lowest FG% allowed)
                            df_asc = df.sort_values(pct_col, ascending=True).reset_index(drop=True)
                            rank_best_first = df_asc[df_asc['TEAM_ID'] == team_id].index[0] + 1
                            
                            # Rank method 2: descending (Rank 1 = worst defense = highest FG% allowed)
                            df_desc = df.sort_values(pct_col, ascending=False).reset_index(drop=True)
                            rank_worst_first = df_desc[df_desc['TEAM_ID'] == team_id].index[0] + 1
                            
                            opp_pct = row.get(pct_col, 0) or 0
                            
                            # Rating based on rank (using best=1 method)
                            if rank_best_first <= 10:
                                rating = "🔴 Tough"
                            elif rank_best_first >= 21:
                                rating = "🟢 Favorable"
                            else:
                                rating = "🟡 Neutral"
                            
                            print(f"{zone:<25} | {opp_pct*100:>6.1f}% | {rank_best_first:>5} | {rank_worst_first:>5} | {rating:>12}")
                    
                    print(f"\n💡 'Rank' = 1 is BEST defense (allows lowest FG%)")
                    print(f"💡 'Rank*' = 1 is WORST defense (allows highest FG%)")
                    print(f"\n📊 Compare to competitor to see which ranking they use!")
                    
                    return row.to_dict()
                else:
                    print(f"❌ Team {team_id} not found")
            else:
                print("No TEAM_ID column found")
                print(f"Available columns: {list(df.columns)}")
        
        return None
        
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
        return None


def main():
    # Fetch per-game data
    print("\n" + "="*70)
    print("PART 1: Per-Game Shot Location Data")
    print("="*70)
    fetch_shot_locations(PLAYER_ID, SEASON)
    
    time.sleep(1)
    
    # Fetch totals
    print("\n" + "="*70)
    print("PART 2: Total Shot Location Data")
    print("="*70)
    totals = fetch_shot_locations_totals(PLAYER_ID, SEASON)
    
    time.sleep(1)
    
    # Fetch team defense
    print("\n" + "="*70)
    print("PART 3: Team Defense Shot Location Data")
    print("="*70)
    fetch_team_defense_shot_locations(TEAM_ID, SEASON)
    
    if totals:
        print(f"\n{'='*70}")
        print("FULL PLAYER DATA (JSON)")
        print(f"{'='*70}")
        # Filter to just zone-related columns
        zone_cols = {k: v for k, v in totals.items() 
                     if any(z in k for z in ['CORNER', 'PAINT', 'MID', 'RESTRICTED', 'ABOVE', 'BACKCOURT', 'FGM', 'FGA', 'FG_PCT', 'PLAYER'])}
        print(json.dumps(zone_cols, indent=2, default=str))


if __name__ == "__main__":
    main()

