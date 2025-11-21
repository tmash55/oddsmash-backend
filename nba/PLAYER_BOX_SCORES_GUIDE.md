# Player Box Scores RPC Function

Get all box scores for a specific player with game context and season summary.

## Function

```sql
get_player_box_scores(p_player_id, p_season, p_limit)
```

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `p_player_id` | integer | required | NBA player ID |
| `p_season` | text | '2025-26' | Season |
| `p_limit` | integer | 50 | Max games to return |

---

## Example Query

```sql
-- Get Stephen Curry's last 20 games
SELECT get_player_box_scores(201939, '2025-26', 20);

-- Get LeBron's full season
SELECT get_player_box_scores(2544, '2025-26', 82);
```

---

## Response Structure

```json
{
  "player": {
    "player_id": 201939,
    "name": "Stephen Curry",
    "first_name": "Stephen",
    "last_name": "Curry",
    "position": "G",
    "jersey_number": 30,
    "team_id": 1610612744,
    "team_abbr": "GSW",
    "team_name": "Golden State Warriors",
    "injury_status": "available",
    "injury_notes": null
  },
  "season": "2025-26",
  "season_summary": {
    "games_played": 18,
    "record": "12-6",
    "avg_points": 26.5,
    "avg_rebounds": 4.8,
    "avg_assists": 6.2,
    "avg_steals": 1.0,
    "avg_blocks": 0.3,
    "avg_threes": 4.1,
    "avg_minutes": 32.5,
    "avg_pra": 37.5,
    "avg_usage": 31.2,
    "fg_pct": 45.2,
    "fg3_pct": 41.8,
    "ft_pct": 92.1
  },
  "games": [
    {
      "game_id": "0022500123",
      "date": "2025-11-25",
      "season_type": "Regular Season",
      "home_away": "H",
      "opponent_team_id": 1610612747,
      "opponent_abbr": "LAL",
      "opponent_name": "Los Angeles Lakers",
      "result": "W",
      "margin": 12,
      "team_score": 118,
      "opponent_score": 106,
      
      // Core stats
      "minutes": 34.5,
      "pts": 32,
      "reb": 5,
      "ast": 8,
      "stl": 2,
      "blk": 0,
      "tov": 3,
      "fouls": 2,
      
      // Shooting
      "fgm": 11,
      "fga": 22,
      "fg_pct": 50.0,
      "fg3m": 5,
      "fg3a": 12,
      "fg3_pct": 41.7,
      "ftm": 5,
      "fta": 5,
      "ft_pct": 100.0,
      
      // Rebounds
      "oreb": 1,
      "dreb": 4,
      
      // Advanced
      "plus_minus": 15,
      "usage_pct": 28.5,
      "ts_pct": 62.1,
      "efg_pct": 61.4,
      "off_rating": 125.0,
      "def_rating": 108.0,
      "net_rating": 17.0,
      "pace": 102.5,
      "pie": 18.2,
      
      // Tracking
      "passes": 52,
      "potential_reb": 8,
      
      // Combo stats
      "pra": 45,
      "pr": 37,
      "pa": 40,
      "ra": 13,
      "bs": 2
    }
  ]
}
```

---

## Frontend Usage

### TypeScript Types

```typescript
interface PlayerInfo {
  player_id: number;
  name: string;
  first_name: string;
  last_name: string;
  position: string;
  jersey_number: number;
  team_id: number;
  team_abbr: string;
  team_name: string;
  injury_status: string | null;
  injury_notes: string | null;
}

interface SeasonSummary {
  games_played: number;
  record: string;
  avg_points: number;
  avg_rebounds: number;
  avg_assists: number;
  avg_steals: number;
  avg_blocks: number;
  avg_threes: number;
  avg_minutes: number;
  avg_pra: number;
  avg_usage: number;
  fg_pct: number;
  fg3_pct: number;
  ft_pct: number;
}

interface GameBoxScore {
  game_id: string;
  date: string;
  season_type: string;
  home_away: 'H' | 'A';
  opponent_team_id: number;
  opponent_abbr: string;
  opponent_name: string;
  result: 'W' | 'L';
  margin: number;
  team_score: number;
  opponent_score: number;
  
  // Stats
  minutes: number;
  pts: number;
  reb: number;
  ast: number;
  stl: number;
  blk: number;
  tov: number;
  fouls: number;
  
  // Shooting
  fgm: number;
  fga: number;
  fg_pct: number;
  fg3m: number;
  fg3a: number;
  fg3_pct: number;
  ftm: number;
  fta: number;
  ft_pct: number;
  
  // Rebounds
  oreb: number;
  dreb: number;
  
  // Advanced
  plus_minus: number;
  usage_pct: number;
  ts_pct: number;
  efg_pct: number;
  off_rating: number;
  def_rating: number;
  net_rating: number;
  pace: number;
  pie: number;
  
  // Tracking
  passes: number;
  potential_reb: number;
  
  // Combo
  pra: number;
  pr: number;
  pa: number;
  ra: number;
  bs: number;
}

interface PlayerBoxScoresResponse {
  player: PlayerInfo;
  season: string;
  season_summary: SeasonSummary;
  games: GameBoxScore[];
}
```

### Supabase Query

```typescript
async function getPlayerBoxScores(
  playerId: number, 
  season: string = '2025-26',
  limit: number = 50
): Promise<PlayerBoxScoresResponse> {
  const { data, error } = await supabase.rpc('get_player_box_scores', {
    p_player_id: playerId,
    p_season: season,
    p_limit: limit
  });
  
  if (error) throw error;
  return data;
}
```

### React Component

```tsx
function PlayerGameLog({ playerId }: { playerId: number }) {
  const [data, setData] = useState<PlayerBoxScoresResponse | null>(null);
  
  useEffect(() => {
    getPlayerBoxScores(playerId).then(setData);
  }, [playerId]);
  
  if (!data) return <Loading />;
  
  const { player, season_summary, games } = data;
  
  return (
    <div className="player-game-log">
      {/* Header */}
      <div className="player-header">
        <h2>#{player.jersey_number} {player.name}</h2>
        <span>{player.team_abbr} · {player.position}</span>
        {player.injury_status !== 'available' && (
          <span className="injury">{player.injury_status}</span>
        )}
      </div>
      
      {/* Season Averages */}
      <div className="season-averages">
        <div>{season_summary.avg_points} PPG</div>
        <div>{season_summary.avg_rebounds} RPG</div>
        <div>{season_summary.avg_assists} APG</div>
        <div>{season_summary.fg_pct}% FG</div>
        <div>{season_summary.fg3_pct}% 3PT</div>
        <div>{season_summary.record} ({season_summary.games_played} GP)</div>
      </div>
      
      {/* Game Log Table */}
      <table className="game-log-table">
        <thead>
          <tr>
            <th>Date</th>
            <th>Opp</th>
            <th>Result</th>
            <th>MIN</th>
            <th>PTS</th>
            <th>REB</th>
            <th>AST</th>
            <th>FG</th>
            <th>3PT</th>
            <th>+/-</th>
          </tr>
        </thead>
        <tbody>
          {games.map(game => (
            <tr key={game.game_id}>
              <td>{game.date}</td>
              <td>
                {game.home_away === 'A' ? '@' : 'vs'} {game.opponent_abbr}
              </td>
              <td className={game.result === 'W' ? 'win' : 'loss'}>
                {game.result} {game.team_score}-{game.opponent_score}
              </td>
              <td>{game.minutes}</td>
              <td>{game.pts}</td>
              <td>{game.reb}</td>
              <td>{game.ast}</td>
              <td>{game.fgm}/{game.fga}</td>
              <td>{game.fg3m}/{game.fg3a}</td>
              <td className={game.plus_minus > 0 ? 'positive' : 'negative'}>
                {game.plus_minus > 0 ? '+' : ''}{game.plus_minus}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
```

---

## Features

- ✅ **Player Info** - Name, team, position, injury status
- ✅ **Season Summary** - Averages, shooting %, record
- ✅ **Game-by-Game** - Full box scores with context
- ✅ **Game Result** - W/L, margin, final score
- ✅ **Combo Stats** - PRA, PR, PA, RA, BS pre-calculated
- ✅ **Advanced Stats** - Usage, ratings, pace, PIE
- ✅ **Tracking Stats** - Passes, potential rebounds
- ✅ **Shooting Splits** - FG, 3PT, FT with makes/attempts/%
- ✅ **Sorted by Date** - Most recent first

---

## Deployment

Run in Supabase SQL Editor:

```sql
-- Copy contents of rpc_get_player_box_scores.sql
```









