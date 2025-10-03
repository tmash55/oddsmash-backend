import nfl_data_py as nfl

teams = nfl.import_team_desc()
print(teams.head())

rosters = nfl.import_depth_charts([2024])
print(rosters.head())
