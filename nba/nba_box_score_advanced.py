from nba_api.stats.endpoints import BoxScoreAdvancedV3
import pandas as pd
from pathlib import Path

def export_advanced_v3_boxscores(
    game_id: str,
    out_path: str = "advanced_v3_raw.csv"
):
    """
    Fetch ALL raw PlayerStats columns from BoxScoreAdvancedV3
    and output to CSV.
    """
    print(f"Fetching Advanced V3 Box Score for Game ID: {game_id}")

    # Required parameters for full-game stats
    box = BoxScoreAdvancedV3(
        game_id=game_id,
        start_period=1,
        end_period=10,
        start_range=0,
        end_range=0,
        range_type=0
    )

    # Player stats dataset
    df = box.player_stats.get_data_frame()

    df.to_csv(Path(out_path), index=False)
    print(f"Saved Advanced V3 Box Score → {Path(out_path).resolve()}")


if __name__ == "__main__":
    # Replace this ID with any valid 10-digit NBA game ID
    export_advanced_v3_boxscores("0022400001")
