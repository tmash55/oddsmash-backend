#!/usr/bin/env python3
"""
Test script to explore NFL seasonal data using nfl_data_py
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

def test_seasonal_data():
    print("=" * 60)
    print("TESTING NFL SEASONAL DATA")
    print("=" * 60)
    
    try:
        # Import seasonal data for 2025
        print("Fetching seasonal data for 2024...")
        seasonal_data = nfl.import_seasonal_data(years=[2024], s_type='REG')
        
        print(f"\nDataFrame shape: {seasonal_data.shape}")
        print(f"Columns ({len(seasonal_data.columns)}): {list(seasonal_data.columns)}")
        
        print("\n" + "="*50)
        print("FIRST 5 RECORDS:")
        print("="*50)
        
        # Display first 5 records with all columns
        pd.set_option('display.max_columns', None)
        pd.set_option('display.width', None)
        pd.set_option('display.max_colwidth', 50)
        
        print(seasonal_data.head())
        
        print("\n" + "="*50)
        print("DATA TYPES:")
        print("="*50)
        print(seasonal_data.dtypes)
        
        print("\n" + "="*50)
        print("SAMPLE VALUES FOR KEY COLUMNS:")
        print("="*50)
        
        # Show unique values for some key columns if they exist
        key_columns = ['player_name', 'position', 'team', 'season', 'season_type']
        for col in key_columns:
            if col in seasonal_data.columns:
                unique_vals = seasonal_data[col].unique()
                print(f"{col}: {len(unique_vals)} unique values")
                print(f"  Sample: {list(unique_vals[:10])}")
                print()
        
        return seasonal_data
        
    except Exception as e:
        print(f"Error fetching seasonal data: {e}")
        return None

if __name__ == "__main__":
    data = test_seasonal_data()
