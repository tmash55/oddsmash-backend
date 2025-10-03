#!/usr/bin/env python3
"""
Test script to explore NFL Pro Football Reference (PFR) data using nfl_data_py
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

def test_seasonal_pfr_data():
    print("=" * 70)
    print("TESTING NFL SEASONAL PFR (PRO FOOTBALL REFERENCE) DATA")
    print("=" * 70)
    
    # Test all three stat types
    stat_types = ['pass', 'rec', 'rush']
    
    for stat_type in stat_types:
        print(f"\n{'='*60}")
        print(f"TESTING SEASONAL PFR {stat_type.upper()} DATA")
        print(f"{'='*60}")
        
        try:
            # Import seasonal PFR data for 2024
            print(f"Fetching seasonal PFR {stat_type} data for 2024...")
            pfr_data = nfl.import_seasonal_pfr(s_type=stat_type, years=[2024])
            
            print(f"\nDataFrame shape: {pfr_data.shape}")
            print(f"Columns ({len(pfr_data.columns)}): {list(pfr_data.columns)}")
            
            print(f"\n{'-'*50}")
            print(f"FIRST 5 SEASONAL {stat_type.upper()} RECORDS:")
            print(f"{'-'*50}")
            
            # Display first 5 records with all columns
            pd.set_option('display.max_columns', None)
            pd.set_option('display.width', None)
            pd.set_option('display.max_colwidth', 50)
            
            print(pfr_data.head())
            
            print(f"\n{'-'*50}")
            print(f"SEASONAL {stat_type.upper()} DATA TYPES:")
            print(f"{'-'*50}")
            print(pfr_data.dtypes)
            
            print(f"\n{'-'*50}")
            print(f"SAMPLE VALUES FOR KEY SEASONAL {stat_type.upper()} COLUMNS:")
            print(f"{'-'*50}")
            
            # Show unique values for some key columns if they exist
            key_columns = ['player', 'team', 'season', 'pos', 'age', 'games', 'games_started']
            for col in key_columns:
                if col in pfr_data.columns:
                    unique_vals = pfr_data[col].unique()
                    print(f"{col}: {len(unique_vals)} unique values")
                    if len(unique_vals) < 50:  # Only show samples for columns with reasonable unique counts
                        print(f"  Sample: {list(unique_vals[:10])}")
                    else:
                        print(f"  Sample: {list(unique_vals[:5])}")
                    print()
            
            # Save first 5 records to CSV
            first_5 = pfr_data.head()
            csv_filename = f"nfl_seasonal_pfr_{stat_type}_data_sample.csv"
            first_5.to_csv(csv_filename, index=False)
            print(f"✅ Saved first 5 seasonal {stat_type} records to: {csv_filename}")
            
            # Save column info
            col_info = pd.DataFrame({
                'column_name': pfr_data.columns,
                'data_type': pfr_data.dtypes,
                'non_null_count': pfr_data.count(),
                'null_count': pfr_data.isnull().sum()
            })
            col_info_filename = f"nfl_seasonal_pfr_{stat_type}_columns_info.csv"
            col_info.to_csv(col_info_filename, index=False)
            print(f"✅ Saved seasonal {stat_type} column info to: {col_info_filename}")
            
        except Exception as e:
            print(f"Error fetching seasonal PFR {stat_type} data: {e}")
            import traceback
            traceback.print_exc()
            continue


def test_weekly_pfr_data():
    print(f"\n{'='*70}")
    print("TESTING NFL WEEKLY PFR (PRO FOOTBALL REFERENCE) DATA")
    print("=" * 70)
    
    # Test all three stat types
    stat_types = ['pass', 'rec', 'rush']
    
    for stat_type in stat_types:
        print(f"\n{'='*60}")
        print(f"TESTING WEEKLY PFR {stat_type.upper()} DATA")
        print(f"{'='*60}")
        
        try:
            # Import weekly PFR data for 2024
            print(f"Fetching weekly PFR {stat_type} data for 2024...")
            pfr_data = nfl.import_weekly_pfr(s_type=stat_type, years=[2024])
            
            print(f"\nDataFrame shape: {pfr_data.shape}")
            print(f"Columns ({len(pfr_data.columns)}): {list(pfr_data.columns)}")
            
            print(f"\n{'-'*50}")
            print(f"FIRST 5 WEEKLY {stat_type.upper()} RECORDS:")
            print(f"{'-'*50}")
            
            # Display first 5 records with all columns
            pd.set_option('display.max_columns', None)
            pd.set_option('display.width', None)
            pd.set_option('display.max_colwidth', 50)
            
            print(pfr_data.head())
            
            print(f"\n{'-'*50}")
            print(f"WEEKLY {stat_type.upper()} DATA TYPES:")
            print(f"{'-'*50}")
            print(pfr_data.dtypes)
            
            print(f"\n{'-'*50}")
            print(f"SAMPLE VALUES FOR KEY WEEKLY {stat_type.upper()} COLUMNS:")
            print(f"{'-'*50}")
            
            # Show unique values for some key columns if they exist
            key_columns = ['player', 'team', 'season', 'week', 'pos', 'age', 'game_type', 'opp']
            for col in key_columns:
                if col in pfr_data.columns:
                    unique_vals = pfr_data[col].unique()
                    print(f"{col}: {len(unique_vals)} unique values")
                    if len(unique_vals) < 50:  # Only show samples for columns with reasonable unique counts
                        print(f"  Sample: {list(unique_vals[:10])}")
                    else:
                        print(f"  Sample: {list(unique_vals[:5])}")
                    print()
            
            # Save first 5 records to CSV
            first_5 = pfr_data.head()
            csv_filename = f"nfl_weekly_pfr_{stat_type}_data_sample.csv"
            first_5.to_csv(csv_filename, index=False)
            print(f"✅ Saved first 5 weekly {stat_type} records to: {csv_filename}")
            
            # Save column info
            col_info = pd.DataFrame({
                'column_name': pfr_data.columns,
                'data_type': pfr_data.dtypes,
                'non_null_count': pfr_data.count(),
                'null_count': pfr_data.isnull().sum()
            })
            col_info_filename = f"nfl_weekly_pfr_{stat_type}_columns_info.csv"
            col_info.to_csv(col_info_filename, index=False)
            print(f"✅ Saved weekly {stat_type} column info to: {col_info_filename}")
            
        except Exception as e:
            print(f"Error fetching weekly PFR {stat_type} data: {e}")
            import traceback
            traceback.print_exc()
            continue


def main():
    # Test both seasonal and weekly PFR data
    test_seasonal_pfr_data()
    test_weekly_pfr_data()
    
    print(f"\n{'='*70}")
    print("PFR DATA TESTING COMPLETE")
    print(f"{'='*70}")
    print("Files created:")
    print("\nSEASONAL PFR DATA:")
    print("- nfl_seasonal_pfr_pass_data_sample.csv + columns_info.csv")
    print("- nfl_seasonal_pfr_rec_data_sample.csv + columns_info.csv")
    print("- nfl_seasonal_pfr_rush_data_sample.csv + columns_info.csv")
    print("\nWEEKLY PFR DATA:")
    print("- nfl_weekly_pfr_pass_data_sample.csv + columns_info.csv")
    print("- nfl_weekly_pfr_rec_data_sample.csv + columns_info.csv")  
    print("- nfl_weekly_pfr_rush_data_sample.csv + columns_info.csv")

if __name__ == "__main__":
    main()
