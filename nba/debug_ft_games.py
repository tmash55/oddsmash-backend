#!/usr/bin/env python3
"""Debug script to see which games are being included for Free Throws."""

import os
from dotenv import load_dotenv

load_dotenv("/opt/oddsmash/.env", override=False)

from supabase import create_client

# Player to check
PLAYER_ID = 1628378  # Donovan Mitchell
SEASON = "2025-26"
SYNERGY_GP = 19  # Games played from Synergy

def main():
    url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY")
    
    if not url or not key:
        print("❌ Missing Supabase credentials")
        return
    
    client = create_client(url, key)
    
    # Fetch all box scores for this player
    response = (
        client.table("nba_player_box_scores")
        .select("game_id, game_date, ftm, fta")
        .eq("player_id", PLAYER_ID)
        .eq("season", SEASON)
        .order("game_date", desc=False)  # Oldest first
        .execute()
    )
    
    if not response.data:
        print(f"❌ No box scores found for player {PLAYER_ID} in season {SEASON}")
        return
    
    games = response.data
    
    print(f"\n{'='*80}")
    print(f"All Box Score Games for Player {PLAYER_ID} (Season {SEASON})")
    print(f"Total games in database: {len(games)}")
    print(f"Synergy GP: {SYNERGY_GP} (we should use oldest {SYNERGY_GP} games)")
    print(f"{'='*80}\n")
    
    # Sort by game_date in Python (oldest first)
    games_sorted = sorted(games, key=lambda x: x.get("game_date") or "")
    
    print(f"{'#':>3} | {'Game Date':<12} | {'FTM':>4} | {'FTA':>4} | {'Include?':<10}")
    print(f"{'-'*3}-+-{'-'*12}-+-{'-'*4}-+-{'-'*4}-+-{'-'*10}")
    
    total_ftm_included = 0
    total_fta_included = 0
    total_ftm_all = 0
    total_fta_all = 0
    
    for i, game in enumerate(games_sorted):
        game_date = game.get("game_date", "Unknown")
        ftm = game.get("ftm") or 0
        fta = game.get("fta") or 0
        
        total_ftm_all += ftm
        total_fta_all += fta
        
        # Should this game be included? (oldest SYNERGY_GP games)
        include = i < SYNERGY_GP
        include_str = "✅ YES" if include else "❌ SKIP"
        
        if include:
            total_ftm_included += ftm
            total_fta_included += fta
        
        print(f"{i+1:>3} | {game_date:<12} | {ftm:>4} | {fta:>4} | {include_str}")
    
    print(f"{'-'*3}-+-{'-'*12}-+-{'-'*4}-+-{'-'*4}-+-{'-'*10}")
    
    ppg_included = total_ftm_included / SYNERGY_GP if SYNERGY_GP > 0 else 0
    ft_pct = (total_ftm_included / total_fta_included * 100) if total_fta_included > 0 else 0
    
    print(f"\n{'='*80}")
    print(f"SUMMARY")
    print(f"{'='*80}")
    print(f"All games:      FTM={total_ftm_all}, FTA={total_fta_all}")
    print(f"Included games: FTM={total_ftm_included}, FTA={total_fta_included}")
    print(f"")
    print(f"Expected Free Throws data:")
    print(f"  - Points (FTM): {total_ftm_included}")
    print(f"  - FTA: {total_fta_included}")
    print(f"  - PPG: {ppg_included:.2f}")
    print(f"  - FT%: {ft_pct:.1f}%")
    print(f"{'='*80}\n")


if __name__ == "__main__":
    main()




