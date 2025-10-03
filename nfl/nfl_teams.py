import nfl_data_py as nfl
import pandas as pd
from datetime import datetime

# Load team data
teams_df = nfl.import_team_desc()

# Save to CSV
timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
csv_path = f"nfl_teams_{timestamp}.csv"
teams_df.to_csv(csv_path, index=False)

print(f"Saved to: {csv_path}")
