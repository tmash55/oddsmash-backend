#!/usr/bin/env python3
"""
Test script to explore NFL NGS (Next Gen Stats) data using nfl_data_py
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

def test_ngs_data():
    print("=" * 60)
    print("TESTING NFL NGS (NEXT GEN STATS) DATA")
    print("=" * 60)
    
    # Test all three stat types
    stat_types = ['passing', 'rushing', 'receiving']
    
    for stat_type in stat_types:
        print(f"\n{'='*60}")
        print(f"TESTING NGS {stat_type.upper()} DATA")
        print(f"{'='*60}")
        
        try:
            # Import NGS data for 2024
            print(f"Fetching NGS {stat_type} data for 2024...")
            ngs_data = nfl.import_ngs_data(stat_type=stat_type, years=[2024])
            
            print(f"\nDataFrame shape: {ngs_data.shape}")
            print(f"Columns ({len(ngs_data.columns)}): {list(ngs_data.columns)}")
            
            print(f"\n{'-'*50}")
            print(f"FIRST 5 {stat_type.upper()} RECORDS:")
            print(f"{'-'*50}")
            
            # Display first 5 records with all columns
            pd.set_option('display.max_columns', None)
            pd.set_option('display.width', None)
            pd.set_option('display.max_colwidth', 50)
            
            print(ngs_data.head())
            
            print(f"\n{'-'*50}")
            print(f"{stat_type.upper()} DATA TYPES:")
            print(f"{'-'*50}")
            print(ngs_data.dtypes)
            
            print(f"\n{'-'*50}")
            print(f"SAMPLE VALUES FOR KEY {stat_type.upper()} COLUMNS:")
            print(f"{'-'*50}")
            
            # Show unique values for some key columns if they exist
            key_columns = ['player_display_name', 'position', 'team_abbr', 'season', 'week', 'player_gsis_id']
            for col in key_columns:
                if col in ngs_data.columns:
                    unique_vals = ngs_data[col].unique()
                    print(f"{col}: {len(unique_vals)} unique values")
                    if len(unique_vals) < 50:  # Only show samples for columns with reasonable unique counts
                        print(f"  Sample: {list(unique_vals[:10])}")
                    else:
                        print(f"  Sample: {list(unique_vals[:5])}")
                    print()
            
            # Save first 5 records to CSV
            print(f"\n{'-'*50}")
            print(f"SAVING FIRST 5 {stat_type.upper()} RECORDS TO CSV:")
            print(f"{'-'*50}")
            
            first_5 = ngs_data.head()
            csv_filename = f"nfl_ngs_{stat_type}_data_sample.csv"
            first_5.to_csv(csv_filename, index=False)
            print(f"✅ Saved first 5 {stat_type} records to: {csv_filename}")
            
            # Also save column info for each stat type
            col_info = pd.DataFrame({
                'column_name': ngs_data.columns,
                'data_type': ngs_data.dtypes,
                'non_null_count': ngs_data.count(),
                'null_count': ngs_data.isnull().sum()
            })
            col_info_filename = f"nfl_ngs_{stat_type}_columns_info.csv"
            col_info.to_csv(col_info_filename, index=False)
            print(f"✅ Saved {stat_type} column info to: {col_info_filename}")
            
        except Exception as e:
            print(f"Error fetching NGS {stat_type} data: {e}")
            import traceback
            traceback.print_exc()
            continue
    
    print(f"\n{'='*60}")
    print("NGS DATA TESTING COMPLETE")
    print(f"{'='*60}")
    print("Files created:")
    print("- nfl_ngs_passing_data_sample.csv")
    print("- nfl_ngs_passing_columns_info.csv")
    print("- nfl_ngs_rushing_data_sample.csv") 
    print("- nfl_ngs_rushing_columns_info.csv")
    print("- nfl_ngs_receiving_data_sample.csv")
    print("- nfl_ngs_receiving_columns_info.csv")

if __name__ == "__main__":
    test_ngs_data()







