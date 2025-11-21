#!/usr/bin/env python3
"""
Fetch box score for a single game and export to CSV.

Quick utility for grabbing game logs for analysis.

Usage:
    python fetch_single_game.py 22500161
    python fetch_single_game.py 0022500161 --output my_game.csv
"""

import argparse
import sys
from pathlib import Path

import pandas as pd
from nba_api.stats.endpoints import BoxScorePlayerTrackV3


def fetch_game_boxscore(game_id: str, output_path: str = None) -> None:
    """
    Fetch traditional box score for a single game and save to CSV.
    
    Args:
        game_id: NBA game ID (e.g., "22500161" or "0022500161")
        output_path: Optional custom output path
    """
    # Ensure game_id is 10 digits
    game_id = str(game_id).zfill(10)
    
    print(f"Fetching box score for game {game_id}...")
    
    try:
        # Fetch from NBA API
        box = BoxScorePlayerTrackV3(game_id=game_id)
        df = box.get_data_frames()[0]
        
        if df.empty:
            print(f"❌ No data found for game {game_id}")
            sys.exit(1)
        
        # Add game_id column
        df.insert(0, "game_id", game_id)
        
        # Determine output path
        if output_path:
            out_file = Path(output_path)
        else:
            out_file = Path(f"game_{game_id}_boxscore.csv")
        
        # Save to CSV
        df.to_csv(out_file, index=False)
        
        print(f"✅ Success!")
        print(f"   Rows: {len(df)}")
        print(f"   Columns: {len(df.columns)}")
        print(f"   Output: {out_file.resolve()}")
        
        # Show preview
        print(f"\nPreview (first 5 rows):")
        print(df.head().to_string())
        
    except Exception as exc:
        print(f"❌ Error fetching game {game_id}: {exc}")
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser(
        description="Fetch NBA box score for a single game and export to CSV.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Fetch game and save to default filename
  python fetch_single_game.py 22500161
  
  # Fetch with custom output filename
  python fetch_single_game.py 0022500161 --output my_game.csv
  
  # Get help
  python fetch_single_game.py --help
        """
    )
    
    parser.add_argument(
        "game_id",
        type=str,
        help="NBA game ID (e.g., 22500161 or 0022500161)",
    )
    parser.add_argument(
        "-o", "--output",
        type=str,
        help="Output CSV filename (default: game_GAMEID_boxscore.csv)",
    )
    
    args = parser.parse_args()
    
    fetch_game_boxscore(args.game_id, args.output)


if __name__ == "__main__":
    main()









