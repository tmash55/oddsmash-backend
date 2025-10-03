import pandas as pd
import requests
from datetime import datetime, timedelta
from nba_api.stats.endpoints import boxscoretraditionalv2
import time
import os
from sqlalchemy import create_engine, text
import logging

# Set up logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('wnba_game_logs.log'),
        logging.StreamHandler()
    ]
)

def get_database_connection():
    """Create database connection using environment variables."""
    db_url = os.getenv('DATABASE_URL')
    if not db_url:
        raise ValueError("DATABASE_URL environment variable not set")
    return create_engine(db_url)

def get_games_needing_logs(engine, target_date):
    """
    Get games that need game logs created.
    
    Args:
        engine: SQLAlchemy engine
        target_date: Date to check for games
        
    Returns:
        List of game IDs that need processing
    """
    query = text("""
        SELECT game_id, visitor_team, home_team
        FROM wnba_schedule
        WHERE game_date = :target_date
        AND game_completed = TRUE
        AND game_log_created = FALSE
    """)
    
    with engine.connect() as conn:
        result = conn.execute(query, {"target_date": target_date})
        return [dict(row) for row in result]

def get_game_log(game_id):
    """
    Fetch game log data for a specific game.
    
    Args:
        game_id: The ID of the game to fetch
        
    Returns:
        DataFrame containing game log data
    """
    try:
        # Add delay to avoid API rate limiting
        time.sleep(1)
        
        box_score = boxscoretraditionalv2.BoxScoreTraditionalV2(game_id=game_id)
        player_stats = box_score.player_stats.get_data_frame()
        
        # Add game_id to the dataframe
        player_stats['game_id'] = game_id
        
        return player_stats
    except Exception as e:
        logging.error(f"Error fetching game log for game {game_id}: {str(e)}")
        return None

def mark_game_log_created(engine, game_id):
    """
    Mark a game as having its game log created.
    
    Args:
        engine: SQLAlchemy engine
        game_id: The ID of the game to update
    """
    query = text("""
        UPDATE wnba_schedule
        SET game_log_created = TRUE,
            game_log_created_at = CURRENT_TIMESTAMP
        WHERE game_id = :game_id
    """)
    
    with engine.connect() as conn:
        conn.execute(query, {"game_id": game_id})
        conn.commit()

def main():
    """Main function to process game logs for previous day's games."""
    try:
        # Get yesterday's date
        yesterday = (datetime.now() - timedelta(days=1)).date()
        
        logging.info(f"Processing game logs for {yesterday}")
        
        # Get database connection
        engine = get_database_connection()
        
        # Get games that need processing
        games = get_games_needing_logs(engine, yesterday)
        
        if not games:
            logging.info(f"No games found needing processing for {yesterday}")
            return
        
        # Process each game
        for game in games:
            logging.info(f"Processing game {game['game_id']}: {game['visitor_team']} @ {game['home_team']}")
            
            # Get game log data
            game_log_df = get_game_log(game['game_id'])
            
            if game_log_df is not None:
                # Save to CSV with timestamp
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                filename = f"game_logs/game_{game['game_id']}_{timestamp}.csv"
                os.makedirs('game_logs', exist_ok=True)
                game_log_df.to_csv(filename, index=False)
                
                # Mark game as processed
                mark_game_log_created(engine, game['game_id'])
                
                logging.info(f"Successfully saved game log to {filename}")
            else:
                logging.warning(f"Failed to get game log for game {game['game_id']}")
        
        logging.info("Completed processing game logs")
        
    except Exception as e:
        logging.error(f"Error in main process: {str(e)}")

if __name__ == "__main__":
    main() 