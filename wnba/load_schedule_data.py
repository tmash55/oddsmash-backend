import pandas as pd
import sqlite3
from datetime import datetime
import os

def create_database_connection():
    """Create a connection to the SQLite database"""
    db_path = os.path.join(os.path.dirname(__file__), 'wnba.db')
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn

def create_schedule_table(conn):
    """Create the WNBA schedule table if it doesn't exist"""
    with open(os.path.join(os.path.dirname(__file__), 'create_wnba_schedule_table.sql'), 'r') as f:
        sql = f.read()
    conn.executescript(sql)
    conn.commit()

def load_schedule_data(csv_file):
    """Load schedule data from CSV file into pandas DataFrame"""
    df = pd.read_csv(csv_file)
    
    # Convert date/time columns to proper format
    date_columns = ['gdte', 'htm', 'vtm', 'etm', 'created_at', 'updated_at', 'game_log_created_at']
    for col in date_columns:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col])
    
    # Convert boolean columns
    bool_columns = ['is_completed', 'game_log_created']
    for col in bool_columns:
        if col in df.columns:
            df[col] = df[col].astype(bool)
    
    return df

def insert_schedule_data(conn, df):
    """Insert schedule data into the database"""
    # Convert DataFrame to list of tuples for insertion
    data = df.to_dict('records')
    
    # SQL insert statement
    sql = """
    INSERT OR REPLACE INTO wnba_schedule (
        gid, gcode, gdte, htm, vtm, etm, utctm,
        arena_name, arena_city, arena_state,
        status_id, status_text,
        home_team_id, home_team_city, home_team_name, home_team_abbrev,
        home_team_score, home_team_record,
        visitor_team_id, visitor_team_city, visitor_team_name, visitor_team_abbrev,
        visitor_team_score, visitor_team_record,
        is_completed, game_log_created, game_log_created_at,
        created_at, updated_at
    ) VALUES (
        :gid, :gcode, :gdte, :htm, :vtm, :etm, :utctm,
        :arena_name, :arena_city, :arena_state,
        :status_id, :status_text,
        :home_team_id, :home_team_city, :home_team_name, :home_team_abbrev,
        :home_team_score, :home_team_record,
        :visitor_team_id, :visitor_team_city, :visitor_team_name, :visitor_team_abbrev,
        :visitor_team_score, :visitor_team_record,
        :is_completed, :game_log_created, :game_log_created_at,
        :created_at, :updated_at
    )
    """
    
    cursor = conn.cursor()
    cursor.executemany(sql, data)
    conn.commit()

def update_game_log_status(conn, gid, created=True, created_at=None):
    """Update the game log creation status for a specific game"""
    if created_at is None:
        created_at = datetime.now()
    
    sql = """
    UPDATE wnba_schedule
    SET game_log_created = ?,
        game_log_created_at = ?,
        updated_at = ?
    WHERE gid = ?
    """
    
    cursor = conn.cursor()
    cursor.execute(sql, (created, created_at, datetime.now(), gid))
    conn.commit()

def get_games_needing_logs(conn):
    """Get list of completed games that need game logs created"""
    sql = """
    SELECT gid, gdte, home_team_abbrev, visitor_team_abbrev
    FROM wnba_schedule
    WHERE is_completed = TRUE
    AND game_log_created = FALSE
    ORDER BY gdte ASC
    """
    
    cursor = conn.cursor()
    return cursor.execute(sql).fetchall()

def main():
    # Create database connection
    conn = create_database_connection()
    
    # Create schedule table if it doesn't exist
    create_schedule_table(conn)
    
    # Load schedule data from CSV
    csv_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'wnba_schedule_2025_20250715_223921.csv')
    df = load_schedule_data(csv_file)
    
    # Insert data into database
    insert_schedule_data(conn, df)
    
    # Get list of games needing game logs
    games_needing_logs = get_games_needing_logs(conn)
    print(f"\nGames needing game logs: {len(games_needing_logs)}")
    for game in games_needing_logs:
        print(f"{game['gdte']}: {game['visitor_team_abbrev']} @ {game['home_team_abbrev']} (ID: {game['gid']})")
    
    conn.close()

if __name__ == "__main__":
    main() 