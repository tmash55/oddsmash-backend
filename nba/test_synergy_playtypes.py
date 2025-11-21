#!/usr/bin/env python3
"""
Test script to fetch Synergy play type data from NBA.com

Tests player 1628378 to see what data is available.
"""

from nba_api.stats.endpoints import synergyplaytypes, playergamelog, leaguedashteamstats
from nba_api.stats.static import players
import json
import time

# Player to test
PLAYER_ID = 1628378

# Season format: "2024-25" = Oct 2024 - June 2025 (current season)
SEASON = "2025-26"

# All play types available in Synergy
PLAY_TYPES = [
    "Isolation",
    "PRBallHandler",      # Pick & Roll Ball Handler
    "PRRollman",          # Pick & Roll Roll Man
    "Postup",
    "Spotup",
    "Handoff",
    "Cut",
    "OffScreen",
    "Transition",
    "Putbacks",
    "Misc"
]

def get_player_name(player_id):
    """Get player name from ID."""
    all_players = players.get_players()
    for p in all_players:
        if p['id'] == player_id:
            return p['full_name']
    return f"Player {player_id}"

def fetch_player_free_throws(player_id: int, season: str = "2024-25", limit_games: int = None):
    """
    Fetch free throw stats from game log (not Synergy).
    
    Args:
        player_id: NBA player ID
        season: Season string (e.g. "2024-25")
        limit_games: If provided, only use the oldest N games to match Synergy data lag
    """
    print(f"Fetching Free Throw data from game log...", end=" ")
    
    try:
        response = playergamelog.PlayerGameLog(
            player_id=player_id,
            season=season,
            season_type_all_star="Regular Season"
        )
        
        df = response.get_data_frames()[0]
        
        if not df.empty:
            # Game log is sorted newest first, so to match Synergy (which is ~2 games behind),
            # we skip the most recent games by taking from the end
            if limit_games and limit_games < len(df):
                print(f"(limiting to {limit_games} games to match Synergy)...", end=" ")
                df = df.tail(limit_games)  # Take oldest N games (skip newest)
            
            total_ftm = df['FTM'].sum()
            total_fta = df['FTA'].sum()
            games_used = len(df)
            ft_pct = (total_ftm / total_fta * 100) if total_fta > 0 else 0
            
            print(f"✅ {total_ftm} FTM in {games_used} games ({ft_pct:.1f}% FT)")
            
            return {
                "gp": games_used,
                "ftm": total_ftm,
                "fta": total_fta,
                "ft_pct": ft_pct,
                "pts": total_ftm,  # FT points = FTM (each worth 1 point)
            }
        else:
            print(f"❌ No game log data")
            return None
            
    except Exception as e:
        print(f"❌ Error: {e}")
        return None


def fetch_player_playtypes(player_id: int, season: str = "2024-25"):
    """Fetch all play type data for a player."""
    player_name = get_player_name(player_id)
    print(f"\n{'='*60}")
    print(f"Fetching Synergy Play Type Data for: {player_name} ({player_id})")
    print(f"Season: {season}")
    print(f"{'='*60}\n")
    
    results = {}
    
    for play_type in PLAY_TYPES:
        print(f"Fetching {play_type}...", end=" ")
        
        try:
            response = synergyplaytypes.SynergyPlayTypes(
                player_or_team_abbreviation="P",
                season=season,
                season_type_all_star="Regular Season",
                play_type_nullable=play_type,
                type_grouping_nullable="offensive"
            )
            
            # Get the dataframe
            df = response.get_data_frames()[0]
            
            # Filter for our player
            player_data = df[df['PLAYER_ID'] == player_id]
            
            if not player_data.empty:
                row = player_data.iloc[0].to_dict()
                results[play_type] = {
                    "gp": row.get("GP"),
                    "poss": row.get("POSS"),
                    "poss_pct": row.get("POSS_PCT"),
                    "pts": row.get("PTS"),
                    "pts_per_poss": row.get("PPP"),
                    "fg_pct": row.get("FG_PCT"),
                    "efg_pct": row.get("EFG_PCT"),
                    "percentile": row.get("PERCENTILE"),
                }
                print(f"✅ Found! GP={row.get('GP', 0)}, {row.get('POSS', 0)} poss, {row.get('PTS', 0)} pts")
            else:
                results[play_type] = None
                print(f"❌ No data")
                
        except Exception as e:
            print(f"❌ Error: {e}")
            results[play_type] = None
        
        # Rate limit - be nice to NBA.com
        time.sleep(0.6)
    
    return results

def fetch_team_fta_allowed_rank(team_id: int, season: str = "2024-25"):
    """
    Fetch team's rank in Free Throw Attempts allowed per game.
    Higher FTA allowed = worse defense = favorable for opposing player.
    """
    print(f"Fetching Free Throw Attempts allowed rankings...", end=" ")
    
    try:
        response = leaguedashteamstats.LeagueDashTeamStats(
            season=season,
            season_type_all_star="Regular Season",
            measure_type_detailed_defense="Opponent"  # Get opponent stats
        )
        
        df = response.get_data_frames()[0]
        
        if not df.empty and team_id in df['TEAM_ID'].values:
            # Sort by OPP_FTA descending (most FTA allowed = rank 1 = worst defense)
            df_sorted = df.sort_values('OPP_FTA', ascending=False).reset_index(drop=True)
            
            team_row = df[df['TEAM_ID'] == team_id].iloc[0]
            rank = df_sorted[df_sorted['TEAM_ID'] == team_id].index[0] + 1
            
            fta_allowed = team_row.get('OPP_FTA', 0)
            gp = team_row.get('GP', 0)
            fta_per_game = fta_allowed / gp if gp > 0 else 0
            
            print(f"✅ Rank {rank}/30, allows {fta_per_game:.1f} FTA/game")
            
            return {
                "rank": rank,
                "fta_allowed_total": fta_allowed,
                "fta_per_game": fta_per_game,
                "gp": gp,
                "total_teams": len(df)
            }
        else:
            print(f"❌ Team not found")
            return None
            
    except Exception as e:
        print(f"❌ Error: {e}")
        return None


def fetch_team_defense_playtypes(team_id: int, season: str = "2024-25"):
    """Fetch defensive play type rankings for a team."""
    from nba_api.stats.static import teams
    
    # Get team name
    all_teams = teams.get_teams()
    team_name = f"Team {team_id}"
    team_abbrev = ""
    for t in all_teams:
        if t['id'] == team_id:
            team_name = t['full_name']
            team_abbrev = t['abbreviation']
            break
    
    print(f"\n{'='*60}")
    print(f"Fetching DEFENSIVE Play Type Rankings for: {team_name} ({team_abbrev})")
    print(f"Season: {season}")
    print(f"{'='*60}\n")
    
    results = {}
    
    for play_type in PLAY_TYPES:
        print(f"Fetching {play_type} defense...", end=" ")
        
        try:
            response = synergyplaytypes.SynergyPlayTypes(
                player_or_team_abbreviation="T",  # T = Team
                season=season,
                season_type_all_star="Regular Season",
                play_type_nullable=play_type,
                type_grouping_nullable="defensive"  # defensive rankings
            )
            
            df = response.get_data_frames()[0]
            
            # Filter for our team
            team_data = df[df['TEAM_ID'] == team_id]
            
            if not team_data.empty:
                row = team_data.iloc[0].to_dict()
                
                # Calculate PPP rank (higher PPP allowed = easier to score on = LOWER rank number)
                # Rank 1 = easiest to score against (worst defense), Rank 30 = hardest
                df_ppp_sorted = df.sort_values('PPP', ascending=False).reset_index(drop=True)
                ppp_rank = df_ppp_sorted[df_ppp_sorted['TEAM_ID'] == team_id].index[0] + 1 if team_id in df_ppp_sorted['TEAM_ID'].values else None
                
                # Calculate Percentile rank (higher percentile = worse defense = lower rank)
                # Percentile in defensive context: high % means opponents score well = bad defense
                df_pctl_sorted = df.sort_values('PERCENTILE', ascending=False).reset_index(drop=True)
                pctl_rank = df_pctl_sorted[df_pctl_sorted['TEAM_ID'] == team_id].index[0] + 1 if team_id in df_pctl_sorted['TEAM_ID'].values else None
                
                results[play_type] = {
                    "gp": row.get("GP"),
                    "poss": row.get("POSS"),
                    "poss_pct": row.get("POSS_PCT"),
                    "pts_allowed": row.get("PTS"),
                    "ppp_allowed": row.get("PPP"),
                    "fg_pct_allowed": row.get("FG_PCT"),
                    "efg_pct_allowed": row.get("EFG_PCT"),
                    "percentile": row.get("PERCENTILE"),
                    "rank": ppp_rank,  # PPP-based rank
                    "percentile_rank": pctl_rank,  # Percentile-based rank
                    "total_teams": len(df),
                }
                print(f"✅ PPP Rank {ppp_rank}, Pctl Rank {pctl_rank}, allows {row.get('PPP', 0):.2f} PPP ({row.get('PERCENTILE', 0):.0f}%ile)")
            else:
                results[play_type] = None
                print(f"❌ No data")
                
        except Exception as e:
            print(f"❌ Error: {e}")
            results[play_type] = None
        
        time.sleep(0.6)
    
    return results


def print_team_defense_summary(results: dict, team_name: str = "Team"):
    """Print defensive summary for a team."""
    print(f"\n{'='*85}")
    print(f"DEFENSIVE RANKINGS - {team_name}")
    print(f"{'='*85}")
    print(f"{'Play Type':20} | {'PPP Rank':>8} | {'Pctl Rank':>9} | {'PPP':>7} | {'Percentile':>10} | {'Poss':>6}")
    print(f"{'-'*20}-+-{'-'*8}-+-{'-'*9}-+-{'-'*7}-+-{'-'*10}-+-{'-'*6}")
    
    # Sort by PPP rank (easiest to score on first)
    sorted_results = sorted(
        results.items(),
        key=lambda x: (x[1].get('rank', 99) or 99) if x[1] else 99
    )
    
    for play_type, data in sorted_results:
        if data:
            ppp_rank = data.get('rank', '-') or '-'
            pctl_rank = data.get('percentile_rank', '-') or '-'
            ppp = data.get('ppp_allowed')
            percentile = data.get('percentile')
            poss = data.get('poss', 0) or 0
            
            # Special handling for Free Throws
            if play_type == "FreeThrows":
                fta_pg = data.get('fta_per_game', 0) or 0
                # Color based on rank (higher rank = more FTA allowed = favorable)
                rank_val = data.get('rank', 15)
                indicator = "🟢" if rank_val <= 10 else ("🟡" if rank_val <= 20 else "🔴")
                print(f"{play_type:20} | {ppp_rank:>8} |       N/A | {fta_pg:>5.1f}/g |    FTA/gm {indicator} |    N/A")
            elif ppp is not None:
                # Color indicator based on PPP rank
                rank_val = int(ppp_rank) if str(ppp_rank).isdigit() else 15
                indicator = "🔴" if rank_val <= 10 else ("🟡" if rank_val <= 20 else "🟢")
                
                pctl_str = f"{percentile:>8.1f}%" if percentile else "       -"
                print(f"{play_type:20} | {ppp_rank:>8} | {pctl_rank:>9} | {ppp:>7.3f} | {pctl_str} {indicator} | {poss:>6}")
            else:
                print(f"{play_type:20} |        - |         - |       - |          - |      -")
        else:
            print(f"{play_type:20} |        - |         - |       - |          - |      -")
    
    print(f"\n📊 PPP Rank: Based on Points Per Possession allowed (1=worst defense, 30=best)")
    print(f"📊 Pctl Rank: Based on NBA.com Percentile (1=worst defense, 30=best)")
    print(f"🟢 High percentile = FAVORABLE matchup (defense is bad at stopping this)")
    print(f"🔴 Low percentile = TOUGH matchup (defense is good at stopping this)")


# Team to test defense
TEAM_ID = 1610612759  # Spurs


def main():
    # Fetch player offensive data (Synergy)
    results = fetch_player_playtypes(PLAYER_ID, SEASON)
    
    # Get games played from Synergy data (to align FT data)
    synergy_gp = 0
    for play_type, data in results.items():
        if data and data.get('gp'):
            synergy_gp = max(synergy_gp, data.get('gp', 0))
    
    # Fetch free throw data (from game log, limited to same games as Synergy)
    ft_data = fetch_player_free_throws(PLAYER_ID, SEASON, limit_games=synergy_gp if synergy_gp > 0 else None)
    if ft_data:
        results["FreeThrows"] = ft_data
    
    # Calculate total points and get games played
    total_pts = 0
    games_played = 0
    for play_type, data in results.items():
        if data:
            pts = data.get('pts', 0) or 0
            total_pts += pts
            gp = data.get('gp', 0) or 0
            if gp > games_played:
                games_played = gp
    
    # Minimum possessions threshold (like competitor)
    MIN_POSSESSIONS = 10
    
    # Print summary with per-game averages (like competitor)
    print(f"\n{'='*75}")
    print(f"SUMMARY - Play Type Breakdown | Games Played: {games_played}")
    print(f"{'='*75}")
    print(f"{'Play Type':20} | {'Pts/Game':>12} | {'% of Pts':>8} | {'PPP':>6} | {'Poss':>6}")
    print(f"{'-'*20}-+-{'-'*12}-+-{'-'*8}-+-{'-'*6}-+-{'-'*6}")
    
    # Sort by per-game points descending
    sorted_results = sorted(
        results.items(), 
        key=lambda x: ((x[1].get('pts', 0) or 0) / games_played) if (x[1] and games_played > 0) else 0, 
        reverse=True
    )
    
    total_poss = 0
    shown_pts = 0
    for play_type, data in sorted_results:
        if data:
            pts = data.get('pts', 0) or 0
            ppp = data.get('pts_per_poss', 0) or 0
            poss = data.get('poss', 0) or 0
            
            # Free throws don't have possessions
            if play_type != "FreeThrows":
                total_poss += poss
            
            # Calculate per-game average
            pts_per_game = pts / games_played if games_played > 0 else 0
            pct_of_total = (pts / total_pts * 100) if total_pts > 0 else 0
            
            # Special handling for Free Throws (no possessions/PPP)
            if play_type == "FreeThrows":
                ft_pct = data.get('ft_pct', 0) or 0
                fta = data.get('fta', 0) or 0
                print(f"{play_type:20} | {pts_per_game:5.1f} ({pct_of_total:4.0f}%) | {pct_of_total:6.1f}%  | {ft_pct:4.1f}% | {fta:>6} FTA")
            # Only show if meets minimum possessions threshold
            elif poss >= MIN_POSSESSIONS:
                shown_pts += pts
                print(f"{play_type:20} | {pts_per_game:5.1f} ({pct_of_total:4.0f}%) | {pct_of_total:6.1f}%  | {ppp:.2f}  | {poss:>6}")
            else:
                print(f"{play_type:20} | (below min)  |    -     |   -   | {poss:>6}")
        else:
            print(f"{play_type:20} | No data      |    -     |   -   |   -")
    
    total_ppg = total_pts / games_played if games_played > 0 else 0
    print(f"{'-'*20}-+-{'-'*12}-+-{'-'*8}-+-{'-'*6}-+-{'-'*6}")
    print(f"{'TOTAL':20} | {total_ppg:5.1f} (100%) | {'100.0%':>8} |       | {total_poss:>6}")
    print(f"\n📊 Games Played: {games_played} | Total Synergy PPG: {total_ppg:.1f} | Min Poss Threshold: {MIN_POSSESSIONS}")
    
    # Print full JSON for inspection
    print(f"\n{'='*60}")
    print("FULL PLAYER DATA (JSON)")
    print(f"{'='*60}")
    print(json.dumps(results, indent=2, default=str))
    
    # Fetch team FTA allowed rank (for Free Throws defense)
    fta_rank_data = fetch_team_fta_allowed_rank(TEAM_ID, SEASON)
    
    # Now fetch team defensive data (Synergy play types)
    defense_results = fetch_team_defense_playtypes(TEAM_ID, SEASON)
    
    # Add Free Throws defense rank
    if fta_rank_data:
        defense_results["FreeThrows"] = {
            "gp": fta_rank_data["gp"],
            "rank": fta_rank_data["rank"],
            "fta_per_game": fta_rank_data["fta_per_game"],
            "ppp_allowed": None,  # N/A for FT
            "percentile": None,
            "percentile_rank": None,
        }
    
    print_team_defense_summary(defense_results, "San Antonio Spurs")
    
    # Print full JSON for inspection
    print(f"\n{'='*60}")
    print("FULL TEAM DEFENSE DATA (JSON)")
    print(f"{'='*60}")
    print(json.dumps(defense_results, indent=2, default=str))


if __name__ == "__main__":
    main()

