import nfl_data_py as nfl
import pandas as pd

depth_chart_df = nfl.import_seasonal_rosters([2025])
depth_chart_df.to_csv("nfl_players_2025_depth_chart.csv", index=False)
