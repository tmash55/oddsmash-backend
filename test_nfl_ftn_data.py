#!/usr/bin/env python3
"""
Test script to explore NFL FTN (Four Thirty Data) charting data using nfl_data_py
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

def test_ftn_data():
    print("=" * 70)
    print("TESTING NFL FTN (FOUR THIRTY DATA) CHARTING DATA")
    print("=" * 70)
    print("NOTE: FTN Data is available from 2022 season onwards")
    print("=" * 70)
    
    # Test with 2024 data (most recent available)
    try:
        print("Fetching FTN charting data for 2024...")
        print("This may take a moment as FTN data is comprehensive...")
        
        # Import FTN data for 2024
        ftn_data = nfl.import_ftn_data(years=[2024])
        
        print(f"\n✅ Successfully loaded FTN data!")
        print(f"DataFrame shape: {ftn_data.shape}")
        print(f"Columns ({len(ftn_data.columns)}): {list(ftn_data.columns)}")
        
        print(f"\n{'-'*60}")
        print("FIRST 5 FTN RECORDS:")
        print(f"{'-'*60}")
        
        # Display first 5 records with all columns
        pd.set_option('display.max_columns', None)
        pd.set_option('display.width', None)
        pd.set_option('display.max_colwidth', 50)
        
        print(ftn_data.head())
        
        print(f"\n{'-'*60}")
        print("FTN DATA TYPES:")
        print(f"{'-'*60}")
        print(ftn_data.dtypes)
        
        print(f"\n{'-'*60}")
        print("SAMPLE VALUES FOR KEY FTN COLUMNS:")
        print(f"{'-'*60}")
        
        # Show unique values for some key columns if they exist
        key_columns = [
            'game_id', 'season', 'week', 'season_type',
            'posteam', 'defteam', 'play_type', 'down', 'ydstogo',
            'passer_player_name', 'receiver_player_name', 'rusher_player_name',
            'qb_hit', 'qb_pressure', 'qb_hurry', 'was_pressure'
        ]
        
        for col in key_columns:
            if col in ftn_data.columns:
                unique_vals = ftn_data[col].unique()
                print(f"{col}: {len(unique_vals)} unique values")
                if len(unique_vals) < 50:  # Only show samples for columns with reasonable unique counts
                    print(f"  Sample: {list(unique_vals[:10])}")
                else:
                    print(f"  Sample: {list(unique_vals[:5])}")
                print()
        
        print(f"\n{'-'*60}")
        print("FTN DATA BREAKDOWN BY KEY CATEGORIES:")
        print(f"{'-'*60}")
        
        # Show breakdown of key categorical data
        categorical_columns = ['play_type', 'down', 'season_type', 'posteam']
        for col in categorical_columns:
            if col in ftn_data.columns:
                value_counts = ftn_data[col].value_counts()
                print(f"\n{col.upper()} breakdown:")
                print(value_counts.head(10))
        
        print(f"\n{'-'*60}")
        print("SAVING FTN DATA SAMPLES TO CSV:")
        print(f"{'-'*60}")
        
        # Save first 5 records to CSV
        first_5 = ftn_data.head()
        csv_filename = "nfl_ftn_data_sample.csv"
        first_5.to_csv(csv_filename, index=False)
        print(f"✅ Saved first 5 FTN records to: {csv_filename}")
        
        # Save column info
        col_info = pd.DataFrame({
            'column_name': ftn_data.columns,
            'data_type': ftn_data.dtypes,
            'non_null_count': ftn_data.count(),
            'null_count': ftn_data.isnull().sum(),
            'null_percentage': (ftn_data.isnull().sum() / len(ftn_data) * 100).round(2)
        })
        col_info_filename = "nfl_ftn_columns_info.csv"
        col_info.to_csv(col_info_filename, index=False)
        print(f"✅ Saved FTN column info to: {col_info_filename}")
        
        # Save a sample of different play types
        if 'play_type' in ftn_data.columns:
            play_types = ftn_data['play_type'].unique()
            for play_type in play_types[:3]:  # Save samples of first 3 play types
                if pd.notna(play_type):
                    play_sample = ftn_data[ftn_data['play_type'] == play_type].head()
                    play_filename = f"nfl_ftn_{str(play_type).replace(' ', '_').lower()}_sample.csv"
                    play_sample.to_csv(play_filename, index=False)
                    print(f"✅ Saved {play_type} sample to: {play_filename}")
        
        print(f"\n{'-'*60}")
        print("FTN DATA SUMMARY:")
        print(f"{'-'*60}")
        print(f"Total plays: {len(ftn_data):,}")
        if 'season' in ftn_data.columns:
            print(f"Seasons covered: {sorted(ftn_data['season'].unique())}")
        if 'week' in ftn_data.columns:
            print(f"Weeks covered: {sorted(ftn_data['week'].unique())}")
        if 'posteam' in ftn_data.columns:
            print(f"Teams covered: {len(ftn_data['posteam'].unique())} unique teams")
        
        return ftn_data
        
    except Exception as e:
        print(f"Error fetching FTN data: {e}")
        print("\nTrying with 2023 data instead...")
        
        try:
            # Fallback to 2023 if 2024 not available yet
            ftn_data = nfl.import_ftn_data(years=[2023])
            print(f"✅ Successfully loaded 2023 FTN data!")
            print(f"DataFrame shape: {ftn_data.shape}")
            
            # Save basic sample for 2023
            first_5 = ftn_data.head()
            csv_filename = "nfl_ftn_2023_data_sample.csv"
            first_5.to_csv(csv_filename, index=False)
            print(f"✅ Saved first 5 FTN 2023 records to: {csv_filename}")
            
            return ftn_data
            
        except Exception as e2:
            print(f"Error fetching 2023 FTN data: {e2}")
            import traceback
            traceback.print_exc()
            return None

def main():
    data = test_ftn_data()
    
    print(f"\n{'='*70}")
    print("FTN DATA TESTING COMPLETE")
    print(f"{'='*70}")
    print("Files created:")
    print("- nfl_ftn_data_sample.csv (or nfl_ftn_2023_data_sample.csv)")
    print("- nfl_ftn_columns_info.csv")
    print("- nfl_ftn_[play_type]_sample.csv (for different play types)")
    print("\nFTN Data Attribution:")
    print("This data is provided by FTN Data via nflverse under CC-BY-SA 4.0 license")
    print("Attribution must be made to FTN Data via nflverse")

if __name__ == "__main__":
    main()







