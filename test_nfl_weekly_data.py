#!/usr/bin/env python3
"""
Test script to explore NFL weekly data using nfl_data_py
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

def test_weekly_data():
    print("=" * 60)
    print("TESTING NFL WEEKLY DATA")
    print("=" * 60)
    
    try:
        # First, let's see what columns are available
        print("Available weekly columns:")
        weekly_cols = nfl.see_weekly_cols()
        print(f"Total columns available: {len(weekly_cols)}")
        print("Sample columns:", weekly_cols[:20])
        print()
        
        # Import weekly data for 2024
        print("Fetching weekly data for 2024...")
        weekly_data = nfl.import_weekly_data(years=[2024])
        
        print(f"\nDataFrame shape: {weekly_data.shape}")
        print(f"Columns ({len(weekly_data.columns)}): {list(weekly_data.columns)}")
        
        print("\n" + "="*50)
        print("FIRST 5 RECORDS:")
        print("="*50)
        
        # Display first 5 records with all columns
        pd.set_option('display.max_columns', None)
        pd.set_option('display.width', None)
        pd.set_option('display.max_colwidth', 50)
        
        print(weekly_data.head())
        
        print("\n" + "="*50)
        print("DATA TYPES:")
        print("="*50)
        print(weekly_data.dtypes)
        
        print("\n" + "="*50)
        print("SAMPLE VALUES FOR KEY COLUMNS:")
        print("="*50)
        
        # Show unique values for some key columns if they exist
        key_columns = ['player_name', 'position', 'team', 'season', 'week', 'season_type', 'player_id']
        for col in key_columns:
            if col in weekly_data.columns:
                unique_vals = weekly_data[col].unique()
                print(f"{col}: {len(unique_vals)} unique values")
                if len(unique_vals) < 50:  # Only show samples for columns with reasonable unique counts
                    print(f"  Sample: {list(unique_vals[:15])}")
                else:
                    print(f"  Sample: {list(unique_vals[:10])}")
                print()
        
        # Save first 5 records to CSV
        print("\n" + "="*50)
        print("SAVING FIRST 5 RECORDS TO CSV:")
        print("="*50)
        
        first_5 = weekly_data.head()
        csv_filename = "nfl_weekly_data_sample.csv"
        first_5.to_csv(csv_filename, index=False)
        print(f"✅ Saved first 5 records to: {csv_filename}")
        
        # Also save column info
        col_info = pd.DataFrame({
            'column_name': weekly_data.columns,
            'data_type': weekly_data.dtypes,
            'non_null_count': weekly_data.count(),
            'null_count': weekly_data.isnull().sum()
        })
        col_info_filename = "nfl_weekly_data_columns_info.csv"
        col_info.to_csv(col_info_filename, index=False)
        print(f"✅ Saved column info to: {col_info_filename}")
        
        return weekly_data
        
    except Exception as e:
        print(f"Error fetching weekly data: {e}")
        import traceback
        traceback.print_exc()
        return None

if __name__ == "__main__":
    data = test_weekly_data()
