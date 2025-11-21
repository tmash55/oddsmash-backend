#!/usr/bin/env python3
"""Quick script to check player play type data from database."""

import os
import sys
from dotenv import load_dotenv

load_dotenv("/opt/oddsmash/.env", override=False)

from supabase import create_client

# Player to check
PLAYER_ID = 1628378  # Donovan Mitchell
SEASON = "2025-26"

def main():
    url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY")
    
    if not url or not key:
        print("❌ Missing Supabase credentials")
        return
    
    client = create_client(url, key)
    
    # Fetch player name
    player_resp = client.table("nba_players_hr").select("name").eq("nba_player_id", PLAYER_ID).execute()
    player_name = player_resp.data[0]["name"] if player_resp.data else f"Player {PLAYER_ID}"
    
    # Fetch play type data
    response = (
        client.table("nba_player_play_types")
        .select("*")
        .eq("player_id", PLAYER_ID)
        .eq("season", SEASON)
        .order("points", desc=True)
        .execute()
    )
    
    if not response.data:
        print(f"❌ No data found for {player_name} ({PLAYER_ID}) in season {SEASON}")
        return
    
    print(f"\n{'='*75}")
    print(f"Play Type Analysis - {player_name} ({PLAYER_ID})")
    print(f"Season: {SEASON}")
    print(f"{'='*75}")
    print(f"{'Play Type':<20} | {'Pts/Game':>10} | {'% of Pts':>8} | {'PPP':>7} | {'GP':>4} | {'Poss':>6}")
    print(f"{'-'*20}-+-{'-'*10}-+-{'-'*8}-+-{'-'*7}-+-{'-'*4}-+-{'-'*6}")
    
    total_pts = sum(r.get("points", 0) or 0 for r in response.data)
    
    for row in response.data:
        play_type = row.get("play_type", "")
        ppg = row.get("points_per_game", 0) or 0
        pct = row.get("pct_of_total", 0) or 0
        ppp = row.get("ppp", 0) or 0
        gp = row.get("games_played", 0) or 0
        poss = row.get("possessions", 0) or 0
        
        print(f"{play_type:<20} | {ppg:>10.1f} | {pct:>7.1f}% | {ppp:>7.3f} | {gp:>4} | {poss:>6}")
    
    print(f"{'-'*20}-+-{'-'*10}-+-{'-'*8}-+-{'-'*7}-+-{'-'*4}-+-{'-'*6}")
    print(f"{'TOTAL':<20} | {total_pts:>10.1f} pts total across all play types")
    print(f"{'='*75}\n")


if __name__ == "__main__":
    main()




