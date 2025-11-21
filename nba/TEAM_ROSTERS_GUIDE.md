# Team Rosters RPC Functions

Two RPC functions for fetching team rosters with injury status and season averages.

## Functions

### 1. `get_team_rosters(team_id, opponent_team_id, season)`

Returns players from **both teams** for a matchup view.

```sql
SELECT get_team_rosters(1610612744, 1610612747, '2025-26');
-- Warriors vs Lakers
```

### 2. `get_team_roster(team_id, season)`

Returns players from a **single team**.

```sql
SELECT get_team_roster(1610612744, '2025-26');
-- Warriors roster
```

---

## Output Format

### `get_team_rosters` Response

```json
{
  "team": {
    "team_id": 1610612744,
    "team_abbr": "GSW",
    "team_name": "Golden State Warriors",
    "players": [
      {
        "player_id": 201939,
        "name": "Stephen Curry",
        "first_name": "Stephen",
        "last_name": "Curry",
        "position": "G",
        "jersey_number": 30,
        "injury_status": "available",
        "injury_notes": null,
        "player_status": "active",
        "games_played": 18,
        "season_avg": {
          "points": 26.5,
          "rebounds": 4.8,
          "assists": 6.2,
          "threes": 4.1,
          "blocks": 0.3,
          "steals": 1.0,
          "minutes": 32.5,
          "pra": 37.5
        },
        "last_5_avg": {
          "points": 28.2,
          "rebounds": 5.0,
          "assists": 7.0
        }
      },
      // ... more players sorted by avg_minutes
    ]
  },
  "opponent": {
    "team_id": 1610612747,
    "team_abbr": "LAL",
    "team_name": "Los Angeles Lakers",
    "players": [
      {
        "player_id": 2544,
        "name": "LeBron James",
        "position": "F",
        "jersey_number": 23,
        "injury_status": "available",
        "injury_notes": null,
        // ... same structure
      }
    ]
  }
}
```

### `get_team_roster` Response

```json
{
  "team_id": 1610612744,
  "team_abbr": "GSW",
  "team_name": "Golden State Warriors",
  "player_count": 15,
  "players": [
    {
      "player_id": 201939,
      "name": "Stephen Curry",
      "position": "G",
      "jersey_number": 30,
      "injury_status": "available",
      "injury_notes": null,
      "games_played": 18,
      "avg_points": 26.5,
      "avg_rebounds": 4.8,
      "avg_assists": 6.2,
      "avg_threes": 4.1,
      "avg_blocks": 0.3,
      "avg_steals": 1.0,
      "avg_minutes": 32.5,
      "avg_pra": 37.5,
      "avg_usage": 31.2
    }
  ]
}
```

---

## Injury Status Values

```typescript
type InjuryStatus = 
  | 'available'     // Playing
  | 'questionable'  // May or may not play
  | 'doubtful'      // Unlikely to play
  | 'out'           // Not playing
  | 'injured_reserve'; // IR/Long-term
```

---

## Frontend Usage

### TypeScript Types

```typescript
interface PlayerRoster {
  player_id: number;
  name: string;
  first_name?: string;
  last_name?: string;
  position: string;
  jersey_number: number;
  injury_status: string | null;
  injury_notes: string | null;
  player_status: string;
  games_played: number;
  season_avg: {
    points: number | null;
    rebounds: number | null;
    assists: number | null;
    threes: number | null;
    blocks: number | null;
    steals: number | null;
    minutes: number | null;
    pra: number | null;
  };
  last_5_avg: {
    points: number | null;
    rebounds: number | null;
    assists: number | null;
  };
}

interface TeamRoster {
  team_id: number;
  team_abbr: string;
  team_name: string;
  players: PlayerRoster[];
}

interface MatchupRosters {
  team: TeamRoster;
  opponent: TeamRoster;
}
```

### Supabase Query

```typescript
// Get both team rosters for a matchup
async function getMatchupRosters(teamId: number, opponentId: number) {
  const { data, error } = await supabase
    .rpc('get_team_rosters', {
      p_team_id: teamId,
      p_opponent_team_id: opponentId,
      p_season: '2025-26'
    });
  
  if (error) throw error;
  return data as MatchupRosters;
}

// Get single team roster
async function getTeamRoster(teamId: number) {
  const { data, error } = await supabase
    .rpc('get_team_roster', {
      p_team_id: teamId,
      p_season: '2025-26'
    });
  
  if (error) throw error;
  return data;
}
```

### React Component Example

```tsx
function TeamRosterCard({ roster }: { roster: TeamRoster }) {
  return (
    <div className="team-roster">
      <h3>{roster.team_name} ({roster.team_abbr})</h3>
      
      <div className="players">
        {roster.players.map(player => (
          <div key={player.player_id} className="player-row">
            <div className="player-info">
              <span className="jersey">#{player.jersey_number}</span>
              <span className="name">{player.name}</span>
              <span className="position">{player.position}</span>
              
              {/* Injury Badge */}
              {player.injury_status && player.injury_status !== 'available' && (
                <span className={`injury-badge ${player.injury_status}`}>
                  {player.injury_status.toUpperCase()}
                  {player.injury_notes && ` - ${player.injury_notes}`}
                </span>
              )}
            </div>
            
            <div className="stats">
              <span>{player.season_avg.points} PPG</span>
              <span>{player.season_avg.rebounds} RPG</span>
              <span>{player.season_avg.assists} APG</span>
              <span>{player.season_avg.minutes} MPG</span>
            </div>
            
            {/* L5 Trend */}
            {player.last_5_avg.points && (
              <div className="trend">
                L5: {player.last_5_avg.points} pts
                {player.last_5_avg.points > player.season_avg.points 
                  ? ' ↑' : ' ↓'}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

function MatchupView({ teamId, opponentId }: Props) {
  const [rosters, setRosters] = useState<MatchupRosters | null>(null);
  
  useEffect(() => {
    getMatchupRosters(teamId, opponentId).then(setRosters);
  }, [teamId, opponentId]);
  
  if (!rosters) return <Loading />;
  
  return (
    <div className="matchup-rosters">
      <TeamRosterCard roster={rosters.team} />
      <div className="vs">VS</div>
      <TeamRosterCard roster={rosters.opponent} />
    </div>
  );
}
```

---

## Features

1. ✅ **Injury Status & Notes** - Shows who's out/questionable
2. ✅ **Season Averages** - Points, rebounds, assists, threes, blocks, steals, minutes, PRA
3. ✅ **Last 5 Averages** - Recent form for points, rebounds, assists
4. ✅ **Sorted by Minutes** - Starters at top
5. ✅ **Active Players Only** - Filters out inactive players
6. ✅ **No Preseason Stats** - Clean season averages

---

## Deployment

Run both SQL files in your Supabase SQL Editor:

1. `rpc_get_team_rosters.sql` - Both teams
2. `rpc_get_single_team_roster.sql` - Single team









