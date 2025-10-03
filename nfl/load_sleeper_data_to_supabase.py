import pandas as pd
import json
import os
from datetime import datetime
from supabase import create_client, Client
import numpy as np

def setup_supabase_client():
    """
    Initialize Supabase client using environment variables
    """
    url = os.environ.get('SUPABASE_URL')
    key = os.environ.get('SUPABASE_ANON_KEY')
    
    if not url or not key:
        print("❌ Error: SUPABASE_URL and SUPABASE_ANON_KEY environment variables are required")
        print("Please set them in your environment or .env file")
        return None
    
    return create_client(url, key)

def preprocess_data(df):
    """
    Clean and preprocess the data for Supabase insertion
    """
    print("Processing data for Supabase...")
    
    # Create a copy to avoid modifying original
    df_clean = df.copy()
    
    # Handle NaN values
    df_clean = df_clean.where(pd.notnull(df_clean), None)
    
    # Handle boolean conversion for 'active' field
    if 'active' in df_clean.columns:
        df_clean['active'] = df_clean['active'].map({
            'True': True, 'False': False, True: True, False: False
        }).fillna(False)
    
    # Handle date fields - convert to string format for PostgreSQL
    date_fields = ['birth_date', 'injury_start_date']
    for field in date_fields:
        if field in df_clean.columns:
            df_clean[field] = pd.to_datetime(df_clean[field], errors='coerce').dt.strftime('%Y-%m-%d')
            df_clean[field] = df_clean[field].replace('NaT', None)
    
    # Handle JSON fields - convert string representations to actual JSON
    json_fields = ['fantasy_positions', 'metadata', 'competitions']
    for field in json_fields:
        if field in df_clean.columns:
            def parse_json_field(value):
                if pd.isna(value) or value == '' or value is None:
                    return None
                if isinstance(value, str):
                    try:
                        # Handle common string representations
                        if value.startswith('[') or value.startswith('{'):
                            return json.loads(value)
                        else:
                            # Handle simple cases like "['WR']" stored as string
                            return json.loads(value.replace("'", '"'))
                    except (json.JSONDecodeError, ValueError):
                        return None
                return value
            
            df_clean[field] = df_clean[field].apply(parse_json_field)
    
    # Handle numeric fields that might have empty strings or NaN
    numeric_fields = [
        'search_rank', 'swish_id', 'age', 'rotowire_id', 'depth_chart_order', 
        'number', 'fantasy_data_id', 'rotoworld_id', 'height', 'weight', 
        'years_exp', 'news_updated', 'team_changed_at'
    ]
    
    for field in numeric_fields:
        if field in df_clean.columns:
            df_clean[field] = pd.to_numeric(df_clean[field], errors='coerce')
            # Convert NaN to None for PostgreSQL
            df_clean[field] = df_clean[field].where(pd.notnull(df_clean[field]), None)
    
    return df_clean

def create_table_if_not_exists(supabase: Client):
    """
    Create the sleeper_players table if it doesn't exist
    """
    try:
        # Read the SQL file and execute it
        with open('create_sleeper_players_table_supabase.sql', 'r') as sql_file:
            sql_content = sql_file.read()
        
        # Execute the SQL via Supabase RPC (if you have a function) or manually
        print("Creating table structure...")
        print("⚠️  Note: You may need to run the SQL file manually in Supabase SQL Editor")
        print("SQL file: create_sleeper_players_table_supabase.sql")
        
        return True
        
    except Exception as e:
        print(f"Error creating table: {e}")
        return False

def load_data_to_supabase(csv_file_path, batch_size=1000):
    """
    Load data from CSV to Supabase
    """
    # Initialize Supabase client
    supabase = setup_supabase_client()
    if not supabase:
        return False
    
    try:
        # Check if CSV file exists
        if not os.path.exists(csv_file_path):
            print(f"❌ Error: CSV file '{csv_file_path}' not found.")
            return False
        
        print(f"📊 Loading data from {csv_file_path}...")
        
        # Read CSV file
        df = pd.read_csv(csv_file_path)
        print(f"✅ Loaded {len(df)} records from CSV")
        
        # Preprocess data
        df_clean = preprocess_data(df)
        
        # Convert DataFrame to list of dictionaries
        records = df_clean.to_dict('records')
        
        print(f"🚀 Uploading {len(records)} records to Supabase...")
        
        # Insert data in batches
        inserted_count = 0
        failed_count = 0
        
        for i in range(0, len(records), batch_size):
            batch = records[i:i + batch_size]
            
            try:
                # Use upsert to handle duplicates
                result = supabase.table('sleeper_players').upsert(batch).execute()
                
                if result.data:
                    inserted_count += len(batch)
                    print(f"📈 Inserted batch {i//batch_size + 1}: {inserted_count}/{len(records)} records")
                else:
                    print(f"⚠️  Warning: Batch {i//batch_size + 1} returned no data")
                    
            except Exception as batch_error:
                print(f"❌ Error inserting batch {i//batch_size + 1}: {batch_error}")
                failed_count += len(batch)
                continue
        
        print(f"\n✅ Upload completed!")
        print(f"   Successfully inserted: {inserted_count} records")
        if failed_count > 0:
            print(f"   Failed to insert: {failed_count} records")
        
        # Get some statistics
        try:
            # Total count
            total_result = supabase.table('sleeper_players').select('count', count='exact').execute()
            total_count = total_result.count if hasattr(total_result, 'count') else len(total_result.data)
            
            # Active players count
            active_result = supabase.table('sleeper_players').select('count', count='exact').eq('active', True).execute()
            active_count = active_result.count if hasattr(active_result, 'count') else len(active_result.data)
            
            print(f"\n📊 Database Statistics:")
            print(f"   Total players: {total_count}")
            print(f"   Active players: {active_count}")
            
            # Sample data
            sample_result = supabase.table('sleeper_players').select('player_id,full_name,position,team,active').limit(5).execute()
            
            if sample_result.data:
                print(f"\n📋 Sample data:")
                for row in sample_result.data:
                    status = "Active" if row.get('active') else "Inactive"
                    print(f"   {row.get('player_id')} | {row.get('full_name')} | {row.get('position')} | {row.get('team')} | {status}")
            
        except Exception as stats_error:
            print(f"⚠️  Could not retrieve statistics: {stats_error}")
        
        return True
        
    except Exception as e:
        print(f"❌ Error loading data: {e}")
        return False

def find_latest_csv():
    """
    Find the most recent sleeper_all_players CSV file in the current directory
    """
    csv_files = [f for f in os.listdir('.') if f.startswith('sleeper_all_players_') and f.endswith('.csv')]
    
    if not csv_files:
        return None
    
    # Sort by modification time to get the most recent
    csv_files.sort(key=lambda x: os.path.getmtime(x), reverse=True)
    return csv_files[0]

def check_environment():
    """
    Check if required environment variables are set
    """
    required_vars = ['SUPABASE_URL', 'SUPABASE_ANON_KEY']
    missing_vars = [var for var in required_vars if not os.environ.get(var)]
    
    if missing_vars:
        print("❌ Missing required environment variables:")
        for var in missing_vars:
            print(f"   - {var}")
        print("\n💡 To fix this:")
        print("   1. Get your Supabase URL and anon key from your project dashboard")
        print("   2. Set environment variables:")
        print("      export SUPABASE_URL='your-project-url'")
        print("      export SUPABASE_ANON_KEY='your-anon-key'")
        print("   3. Or create a .env file with these values")
        return False
    
    return True

if __name__ == "__main__":
    print("🏈 Sleeper Players → Supabase Loader")
    print("=" * 40)
    
    # Check environment
    if not check_environment():
        exit(1)
    
    # Find latest CSV file
    latest_csv = find_latest_csv()
    
    if latest_csv:
        print(f"📁 Found latest CSV file: {latest_csv}")
        
        print("\n⚠️  Important: Make sure you've created the table first!")
        print("   Run the SQL in 'create_sleeper_players_table_supabase.sql' in your Supabase SQL Editor")
        
        proceed = input("\n❓ Have you created the table? (y/N): ").lower().strip()
        
        if proceed == 'y':
            success = load_data_to_supabase(latest_csv)
            
            if success:
                print("\n🎉 Data loading completed successfully!")
                print("\n💡 Next steps:")
                print("   - Check your Supabase dashboard to verify the data")
                print("   - Set up Row Level Security (RLS) policies if needed")
                print("   - Create any additional indexes for performance")
            else:
                print("\n❌ Data loading failed. Check the errors above.")
        else:
            print("\n👉 Please run the SQL file first, then try again.")
            
    else:
        print("❌ No sleeper_all_players CSV file found in current directory.")
        print("💡 Make sure to run sleeper_players_api.py first to generate the CSV file.")