# Back-to-Back Game Detection

## Overview

The `nba_games_daily_ingestor.py` script automatically detects and flags back-to-back games for both home and away teams.

## Fields Added

- **`back_to_back_home`** (boolean) - True if the home team played yesterday
- **`back_to_back_away`** (boolean) - True if the away team played yesterday

## Logic

A team is considered on a back-to-back if they played **the previous day**, regardless of home/away status.

### Examples

#### Example 1: Standard Back-to-Back
```
Lakers:
- Monday (away) @ Boston
- Tuesday (home) vs Denver  ← back_to_back_home = true
```

#### Example 2: Two Away Games
```
Warriors:
- Monday (away) @ Phoenix
- Tuesday (away) @ Lakers  ← back_to_back_away = true
```

#### Example 3: Edge Case - Location Switch
```
Celtics:
- Monday (away) @ Miami
- Tuesday (home) vs Atlanta  ← back_to_back_home = true (still counts!)
```

#### Example 4: Both Teams on Back-to-Back
```
Game: Lakers @ Celtics (Tuesday)

Lakers played Monday @ Warriors
Celtics played Monday vs 76ers

Result:
- back_to_back_home = true (Celtics on B2B)
- back_to_back_away = true (Lakers on B2B)
```

#### Example 5: Neither Team on Back-to-Back
```
Game: Nuggets @ Heat (Tuesday)

Nuggets played Sunday (2 days rest)
Heat played Saturday (3 days rest)

Result:
- back_to_back_home = false
- back_to_back_away = false
```

## Algorithm

```python
def detect_back_to_backs(games_df):
    # 1. Sort all games by date
    games_df = games_df.sort_values("game_date")
    
    # 2. For each game:
    for game in games_df:
        # Check if home team played yesterday
        home_team_last_game = find_last_game(home_team_id)
        if days_between(home_team_last_game, game_date) == 1:
            back_to_back_home = True
        
        # Check if away team played yesterday
        away_team_last_game = find_last_game(away_team_id)
        if days_between(away_team_last_game, game_date) == 1:
            back_to_back_away = True
    
    return games_df
```

## Use Cases

### Analytics
```sql
-- Find all games where home team is on back-to-back
SELECT * FROM nba_games_hr 
WHERE back_to_back_home = true 
  AND game_date >= CURRENT_DATE - 30;

-- Find games where both teams are on back-to-back
SELECT * FROM nba_games_hr 
WHERE back_to_back_home = true 
  AND back_to_back_away = true;

-- Team performance on back-to-backs
SELECT 
    home_team_tricode,
    COUNT(*) as b2b_games,
    AVG(home_team_score - away_team_score) as avg_margin
FROM nba_games_hr
WHERE back_to_back_home = true
  AND game_status = 'Final'
GROUP BY home_team_tricode;
```

### Betting/Props
```sql
-- Players to avoid on back-to-backs (lower minutes)
SELECT 
    p.player_name,
    AVG(CASE WHEN g.back_to_back_home OR g.back_to_back_away 
        THEN b.minutes ELSE NULL END) as b2b_minutes,
    AVG(CASE WHEN NOT (g.back_to_back_home OR g.back_to_back_away)
        THEN b.minutes ELSE NULL END) as normal_minutes
FROM nba_player_box_scores b
JOIN nba_games_hr g ON b.game_id = g.game_id
JOIN players p ON b.player_id = p.player_id
GROUP BY p.player_name
HAVING COUNT(*) >= 20
ORDER BY (normal_minutes - b2b_minutes) DESC;
```

### Schedule Analysis
```sql
-- Teams with most back-to-backs this season
SELECT 
    home_team_tricode as team,
    COUNT(*) as back_to_back_count
FROM (
    SELECT home_team_tricode FROM nba_games_hr WHERE back_to_back_home = true
    UNION ALL
    SELECT away_team_tricode FROM nba_games_hr WHERE back_to_back_away = true
) combined
GROUP BY team
ORDER BY back_to_back_count DESC;
```

## Implementation Details

### Date Comparison
- Uses calendar days (not 24-hour periods)
- Monday → Tuesday = 1 day difference = back-to-back ✅
- Monday → Wednesday = 2 days difference = NOT back-to-back ❌

### Edge Cases Handled

1. **First game of season** - No previous game, so back_to_back = false
2. **Preseason → Regular season** - Treated as separate (preseason games don't count toward regular season B2Bs)
3. **Date type handling** - Works with both `date` and `datetime` objects
4. **Team tracking** - Tracks each team independently (home/away doesn't matter for detection)

## Performance Notes

- Runs during transform phase (before database insert)
- Single pass through sorted data
- O(n) time complexity where n = number of games
- Efficient dictionary lookup for team's last game

## Data Quality

Back-to-back flags are recalculated on every ingest, so they will automatically update if:
- Schedule changes (postponed games, makeup games)
- New games are added
- Game dates are adjusted

This ensures the data always reflects the current schedule state.

---

**Last Updated:** 2025-11-23  
**Implemented In:** `nba_games_daily_ingestor.py`  
**Database Fields:** `back_to_back_home`, `back_to_back_away`









