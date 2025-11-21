# NBA Hit Rate Calculator Guide

## Overview

The `calculate_hit_rates.py` script ties together your **Redis odds data** with **Supabase box score data** to generate comprehensive hit rate profiles for NBA player props.

## What It Does

1. **Fetches primary odds lines** from Redis (`props:nba:rows:prim`)
2. **Matches players** using `odds_player_id` from your `nba_players_hr` table
3. **Calculates hit rates** by comparing historical box scores against betting lines
4. **Stores results** in `nba_hit_rate_profiles` table for fast frontend queries

## Hit Rate Metrics Calculated

For each player + market + line combination:

### Win Rate Percentages
- `last_5_pct` - Hit rate over last 5 games
- `last_10_pct` - Hit rate over last 10 games
- `last_20_pct` - Hit rate over last 20 games
- `season_pct` - Hit rate for entire season

### Statistical Averages
- `last_5_avg` - Average stat over last 5 games
- `last_10_avg` - Average stat over last 10 games
- `last_20_avg` - Average stat over last 20 games
- `season_avg` - Season average for the stat

### Additional Metrics
- `hit_streak` - Consecutive games hitting the Over
- `game_logs` - JSON array of last 20 games with context (see below)

## Game Logs Format

The `game_logs` field contains different levels of detail depending on the market:

### Enhanced Format (player_points only)

For the `player_points` market, game logs include full shooting stats, teammates out, and game context:

```json
{
  "game_id": "0022500123",
  "date": "2024-11-20",
  "opponent_team_id": 1610612744,
  "home_away": "H",
  "market_stat": 27,
  "supporting_stats": {
    "minutes": "34:15",
    "fgm": 10,
    "fga": 19,
    "fg3m": 3,
    "fg3a": 8,
    "ftm": 4,
    "fta": 5,
    "usage": 28.5
  },
  "teammates_out": [
    { "player_id": 201939, "name": "Stephen Curry", "avg": 35.5 },
    { "player_id": 1628934, "name": "Draymond Green", "avg": 8.2 }
  ],
  "win_loss": "W",
  "margin": "+12"
}
```

**Why enhanced for points?**
- Points are the most popular prop market
- Shooting efficiency matters (FGM/FGA breakdown)
- Teammates out impacts usage and shot volume
- Game context (W/L, margin) shows game script

### Simple Format (all other markets)

For markets like `player_rebounds`, `player_assists`, etc., game logs are minimal:

```json
{
  "game_id": "0022500123",
  "date": "2024-11-20",
  "opponent_team_id": 1610612744,
  "home_away": "H",
  "market_stat": 8,
  "min": "34:15"
}
```

## Supported Markets

| Market | Database Column | Example |
|--------|----------------|---------|
| `player_points` | `points` | Points scored |
| `player_rebounds` | `reb` | Total rebounds |
| `player_assists` | `ast` | Assists |
| `player_threes_made` | `fg3m` | 3-pointers made |
| `player_blocks` | `blk` | Blocks |
| `player_steals` | `stl` | Steals |
| `player_turnovers` | `tov` | Turnovers |
| `player_points_rebounds_assists` | Calculated | PRA combo |
| `player_points_rebounds` | Calculated | PR combo |
| `player_points_assists` | Calculated | PA combo |
| `player_rebounds_assists` | Calculated | RA combo |
| `player_blocks_steals` | Calculated | BS combo |

## Usage

### Basic Usage (All Markets)
```bash
python calculate_hit_rates.py
```

### Test First (Dry Run)
```bash
python calculate_hit_rates.py --dry-run
```

### Calculate Specific Market Only
```bash
# Points only
python calculate_hit_rates.py --market player_points

# Rebounds only
python calculate_hit_rates.py --market player_rebounds

# PRA combo
python calculate_hit_rates.py --market player_points_rebounds_assists
```

## Scheduling

Add to cron/systemd to run after odds are updated:

```bash
# Run every 30 minutes during game days
*/30 * * * * PYTHONPATH=/opt/oddsmash /opt/oddsmash/.venv/bin/python /opt/oddsmash/ingestors/calculate_hit_rates.py >> /opt/oddsmash/logs/hit_rates.log 2>&1
```

**Recommended schedule:**
1. `nba_games_daily_ingestor.py` - Updates game schedule (once daily, 8 AM)
2. `ingest_daily_boxscores.py` - Updates box scores (once daily, 10 AM)
3. `sync_injury_status.py` - Updates injury info (once daily, 11 AM)
4. `sync_odds_player_ids.py` - Syncs odds player IDs (once daily or when needed)
5. `ingestor_nba_oddsblaze_v2.py` - Updates odds in Redis (every 5-15 min during games)
6. **`calculate_hit_rates.py`** - Calculates hit rates (every 30 min during games, or after odds update)

## Example Output

```
[1/150] Processing: Stephen Curry - player_points (25.5)
✅ Stephen Curry: L5=80.0% L10=70.0% Season=65.5% (Avg: 27.3)

[2/150] Processing: LeBron James - player_rebounds (7.5)
✅ LeBron James: L5=60.0% L10=70.0% Season=68.2% (Avg: 8.1)
```

## Database Schema Requirements

Ensure your `nba_hit_rate_profiles` table has these indexes (from your creation script):

```sql
-- Fast lookup by player + market
CREATE INDEX idx_hit_rate_player_market ON nba_hit_rate_profiles (player_id, market);

-- Fast lookup by game
CREATE INDEX idx_hit_rate_game ON nba_hit_rate_profiles (game_id);

-- Fast loading by market
CREATE INDEX idx_hit_rate_market ON nba_hit_rate_profiles (market);

-- Fast filtering by date
CREATE INDEX idx_hit_rate_game_date ON nba_hit_rate_profiles (game_date);

-- Unique constraint for upserts
CREATE UNIQUE INDEX uniq_player_market_game ON nba_hit_rate_profiles (player_id, market, game_id);
```

## Frontend Usage

Once populated, your frontend can query this table for instant results:

```typescript
// Get all player_points props with >70% hit rate in last 10
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('market', 'player_points')
  .gte('last_10_pct', 70)
  .order('last_10_pct', { ascending: false });

// Get specific player's props for upcoming game
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('player_id', 201939)  // Steph Curry
  .eq('game_id', gameId);

// Get all props for a specific game
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('game_id', gameId)
  .order('last_10_pct', { ascending: false });
```

### Using Enhanced Game Logs (Points Props)

For player drill-down views, parse the `game_logs` JSON:

```typescript
// Fetch a player_points profile
const { data } = await supabase
  .from('nba_hit_rate_profiles')
  .select('*')
  .eq('player_id', playerId)
  .eq('market', 'player_points')
  .single();

// Parse game logs
const gameLogs = JSON.parse(data.game_logs);

// Display recent games with context
gameLogs.forEach(game => {
  console.log(`${game.date} vs ${game.opponent_team_id}`);
  console.log(`  Points: ${game.market_stat}`);
  console.log(`  Shooting: ${game.supporting_stats.fgm}/${game.supporting_stats.fga} FG, ${game.supporting_stats.fg3m}/${game.supporting_stats.fg3a} 3PT`);
  console.log(`  Result: ${game.win_loss} by ${game.margin}`);
  
  if (game.teammates_out.length > 0) {
    console.log(`  Teammates Out: ${game.teammates_out.map(p => p.name).join(', ')}`);
  }
});
```

## Troubleshooting

### "No odds lines found in Redis"
- Check that `ingestor_nba_oddsblaze_v2.py` is running and populating Redis
- Verify Redis connection: `redis-cli -u $UPSTASH_URL ping`
- Check key exists: `redis-cli -u $UPSTASH_URL EXISTS props:nba:rows:prim`

### "No NBA player match for '{player}'"
- Run `sync_odds_player_ids.py` to map OddsBlaze player IDs to NBA player IDs
- Check if player exists in `nba_players_hr` table

### "No box scores found for {player}"
- Verify `ingest_daily_boxscores.py` has run for current season
- Check if player has actually played games this season
- Rookie players may not have historical data yet

### High "skipped" count
- Most likely cause: `odds_player_id` not mapped in `nba_players_hr`
- Solution: Run `sync_odds_player_ids.py` first

## Performance

- Processes ~150 player props in ~2-3 minutes
- Uses batch operations for database queries
- Indexes ensure fast upserts and frontend queries

## Next Steps

Once hit rates are calculated:

1. **Build frontend table view** - Display all props sorted by hit rate
2. **Add filtering** - By player, team, market, min hit rate, etc.
3. **Player drill-down** - Show detailed game logs and trends
4. **Alerts/notifications** - Notify when hit rates exceed thresholds
5. **Historical tracking** - Track how hit rates change over time

