#!/usr/bin/env python3
"""
Test script to explore NFL seasonal roster data using nfl_data_py
"""

import pandas as pd
try:
    import nfl_data_py as nfl
except ImportError:
    print("Installing nfl_data_py...")
    import subprocess
    import sys
    subprocess.check_call([sys.executable, "-m", "pip", "install", "nfl_data_py"])
    import nfl_data_py as nfl

def test_seasonal_rosters():
    print("=" * 60)
    print("TESTING NFL SEASONAL ROSTERS")
    print("=" * 60)
    
    try:
        # Import seasonal rosters for 2024 with all available columns
        print("Fetching seasonal roster data for 2024...")
        
        # First, let's see what columns are available by not specifying any
        roster_data = nfl.import_seasonal_rosters(years=[2024])
        
        print(f"\nDataFrame shape: {roster_data.shape}")
        print(f"Columns ({len(roster_data.columns)}): {list(roster_data.columns)}")
        
        print("\n" + "="*50)
        print("FIRST 5 RECORDS:")
        print("="*50)
        
        # Display first 5 records with all columns
        pd.set_option('display.max_columns', None)
        pd.set_option('display.width', None)
        pd.set_option('display.max_colwidth', 50)
        
        print(roster_data.head())
        
        print("\n" + "="*50)
        print("DATA TYPES:")
        print("="*50)
        print(roster_data.dtypes)
        
        print("\n" + "="*50)
        print("SAMPLE VALUES FOR KEY COLUMNS:")
        print("="*50)
        
        # Show unique values for some key columns if they exist
        key_columns = ['player_name', 'position', 'team', 'season', 'player_id', 'gsis_id', 'status']
        for col in key_columns:
            if col in roster_data.columns:
                unique_vals = roster_data[col].unique()
                print(f"{col}: {len(unique_vals)} unique values")
                if len(unique_vals) < 50:  # Only show samples for columns with reasonable unique counts
                    print(f"  Sample: {list(unique_vals[:15])}")
                else:
                    print(f"  Sample: {list(unique_vals[:10])}")
                print()
        
        return roster_data
        
    except Exception as e:
        print(f"Error fetching roster data: {e}")
        return None

if __name__ == "__main__":
    data = test_seasonal_rosters()
