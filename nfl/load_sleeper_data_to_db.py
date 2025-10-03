import pandas as pd
import sqlite3
import json
from datetime import datetime
import os

def create_database_and_load_data(csv_file_path, db_file_path="sleeper_players.db"):
    """
    Create SQLite database and load Sleeper players data from CSV
    """
    
    try:
        # Check if CSV file exists
        if not os.path.exists(csv_file_path):
            print(f"Error: CSV file '{csv_file_path}' not found.")
            return False
        
        print(f"Loading data from {csv_file_path}...")
        
        # Read the CSV file
        df = pd.read_csv(csv_file_path)
        print(f"Loaded {len(df)} records from CSV")
        
        # Connect to SQLite database (creates file if it doesn't exist)
        conn = sqlite3.connect(db_file_path)
        cursor = conn.cursor()
        
        # Read and execute the table creation SQL
        with open('create_sleeper_players_table.sql', 'r') as sql_file:
            sql_script = sql_file.read()
            
        # Execute the SQL script (split by semicolon for multiple statements)
        sql_statements = sql_script.split(';')
        for statement in sql_statements:
            if statement.strip():
                cursor.execute(statement)
        
        print("Database table created successfully")
        
        # Data preprocessing
        # Handle NaN values and data type conversions
        df = df.fillna('')  # Replace NaN with empty strings for most fields
        
        # Handle boolean conversion for 'active' field
        if 'active' in df.columns:
            df['active'] = df['active'].map({'True': 1, 'False': 0, True: 1, False: 0}).fillna(0)
        
        # Handle date fields
        date_fields = ['birth_date', 'injury_start_date']
        for field in date_fields:
            if field in df.columns:
                df[field] = pd.to_datetime(df[field], errors='coerce').dt.strftime('%Y-%m-%d')
                df[field] = df[field].fillna('')  # Replace NaT with empty string
        
        # Handle numeric fields that might have empty strings
        numeric_fields = ['search_rank', 'swish_id', 'age', 'rotowire_id', 'depth_chart_order', 
                         'number', 'fantasy_data_id', 'rotoworld_id', 'height', 'weight', 
                         'years_exp', 'news_updated']
        
        for field in numeric_fields:
            if field in df.columns:
                # Convert empty strings to None for numeric fields
                df[field] = pd.to_numeric(df[field], errors='coerce')
        
        # Insert data into database
        print("Inserting data into database...")
        
        # Get column names from DataFrame that exist in our table
        df_columns = df.columns.tolist()
        
        # Create the INSERT statement dynamically based on available columns
        placeholders = ', '.join(['?' for _ in df_columns])
        columns_str = ', '.join(df_columns)
        insert_sql = f"INSERT OR REPLACE INTO sleeper_players ({columns_str}) VALUES ({placeholders})"
        
        # Insert data row by row
        for index, row in df.iterrows():
            values = [None if pd.isna(val) else val for val in row.values]
            cursor.execute(insert_sql, values)
            
            # Progress indicator for large datasets
            if (index + 1) % 1000 == 0:
                print(f"Inserted {index + 1} records...")
        
        # Commit changes
        conn.commit()
        print(f"Successfully inserted {len(df)} records into database")
        
        # Display some stats
        cursor.execute("SELECT COUNT(*) FROM sleeper_players")
        total_count = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM sleeper_players WHERE active = 1")
        active_count = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(DISTINCT team) FROM sleeper_players WHERE team != ''")
        team_count = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(DISTINCT position) FROM sleeper_players WHERE position != ''")
        position_count = cursor.fetchone()[0]
        
        print(f"\nDatabase Statistics:")
        print(f"Total players: {total_count}")
        print(f"Active players: {active_count}")
        print(f"Different teams: {team_count}")
        print(f"Different positions: {position_count}")
        
        # Show sample of data
        cursor.execute("""
            SELECT player_id, full_name, position, team, active 
            FROM sleeper_players 
            WHERE full_name != '' 
            LIMIT 5
        """)
        
        sample_data = cursor.fetchall()
        print(f"\nSample data:")
        for row in sample_data:
            print(f"  {row[0]} | {row[1]} | {row[2]} | {row[3]} | {'Active' if row[4] else 'Inactive'}")
        
        conn.close()
        print(f"\nDatabase saved as: {db_file_path}")
        
        return True
        
    except Exception as e:
        print(f"Error loading data: {e}")
        if 'conn' in locals():
            conn.close()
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

if __name__ == "__main__":
    # Try to find the latest CSV file automatically
    latest_csv = find_latest_csv()
    
    if latest_csv:
        print(f"Found latest CSV file: {latest_csv}")
        success = create_database_and_load_data(latest_csv)
        
        if success:
            print("\n✅ Database creation and data loading completed successfully!")
        else:
            print("\n❌ Database creation or data loading failed.")
    else:
        print("No sleeper_all_players CSV file found in current directory.")
        print("Make sure to run sleeper_players_api.py first to generate the CSV file.")