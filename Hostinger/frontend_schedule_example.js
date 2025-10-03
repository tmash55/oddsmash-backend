/**
 * Frontend integration examples for NFL Schedule + Odds filtering
 * Shows how to use the schedule data to filter odds markets
 */

// 1. Fetch games for filter dropdown
async function fetchGamesForFilter() {
  try {
    const response = await fetch('/api/schedule/nfl/upcoming');
    const data = await response.json();
    
    return data.games.map(game => ({
      id: game.id,
      label: `${game.away.abbr} @ ${game.home.abbr}`,
      start: game.start,
      week: game.week,
      timeSlot: game.time_slot
    }));
  } catch (error) {
    console.error('Failed to fetch games:', error);
    return [];
  }
}

// 2. React component for game filter
function GameFilter({ onGameChange, selectedGame }) {
  const [games, setGames] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetchGamesForFilter()
      .then(setGames)
      .finally(() => setLoading(false));
  }, []);

  const groupedGames = games.reduce((acc, game) => {
    const week = `Week ${game.week}`;
    if (!acc[week]) acc[week] = [];
    acc[week].push(game);
    return acc;
  }, {});

  if (loading) return <div>Loading games...</div>;

  return (
    <select 
      value={selectedGame} 
      onChange={e => onGameChange(e.target.value)}
      className="game-filter"
    >
      <option value="">All Games</option>
      {Object.entries(groupedGames).map(([week, weekGames]) => (
        <optgroup key={week} label={week}>
          {weekGames.map(game => (
            <option key={game.id} value={game.id}>
              {game.label} - {formatGameTime(game.start)}
            </option>
          ))}
        </optgroup>
      ))}
    </select>
  );
}

// 3. Filter odds data by selected game
function filterOddsByGame(oddsData, selectedGameId) {
  if (!selectedGameId || !oddsData.events) {
    return oddsData; // Return all if no filter
  }

  // Filter to only the selected game
  const filteredEvents = {};
  if (oddsData.events[selectedGameId]) {
    filteredEvents[selectedGameId] = oddsData.events[selectedGameId];
  }

  return {
    ...oddsData,
    events: filteredEvents
  };
}

// 4. Complete odds table with game filtering
function PlayerPropsTable({ market = "passing_yards" }) {
  const [oddsData, setOddsData] = useState(null);
  const [selectedGame, setSelectedGame] = useState("");
  const [loading, setLoading] = useState(true);

  // Fetch odds data
  useEffect(() => {
    fetch(`/api/odds/nfl/props/${market}/primary/pregame`)
      .then(res => res.json())
      .then(setOddsData)
      .finally(() => setLoading(false));
  }, [market]);

  // Filter odds based on selected game
  const filteredOdds = selectedGame && oddsData 
    ? filterOddsByGame(oddsData, selectedGame)
    : oddsData;

  // Convert to flat player list for rendering
  const players = useMemo(() => {
    if (!filteredOdds?.events) return [];

    const playerList = [];
    Object.entries(filteredOdds.events).forEach(([eventId, eventData]) => {
      Object.entries(eventData.players || {}).forEach(([playerId, playerData]) => {
        playerList.push({
          ...playerData,
          eventId,
          event: eventData.event
        });
      });
    });

    return playerList.sort((a, b) => new Date(a.event.start) - new Date(b.event.start));
  }, [filteredOdds]);

  if (loading) return <div>Loading...</div>;

  return (
    <div className="props-table-container">
      {/* Game Filter */}
      <div className="filters">
        <GameFilter 
          selectedGame={selectedGame}
          onGameChange={setSelectedGame}
        />
        <span className="results-count">
          {players.length} players {selectedGame ? 'in selected game' : 'total'}
        </span>
      </div>

      {/* Props Table */}
      <table className="props-table">
        <thead>
          <tr>
            <th>Player</th>
            <th>Game</th>
            <th>Line</th>
            <th>Best Over</th>
            <th>Best Under</th>
            <th>Books</th>
          </tr>
        </thead>
        <tbody>
          {players.map(player => (
            <PlayerRow key={`${player.eventId}-${player.player_id}`} player={player} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

// 5. API endpoint structure you'll need
/*
GET /api/schedule/nfl/upcoming
GET /api/schedule/nfl/live  
GET /api/schedule/nfl/all

Response format:
{
  "updated_at": 1758140529,
  "games": [
    {
      "id": "435df56e-a66f-566f-9de3-8cd317ec7e8d",
      "home": {"abbr": "BUF", "name": "Buffalo Bills"},
      "away": {"abbr": "MIA", "name": "Miami Dolphins"},
      "start": "2025-09-19T00:15:00.000Z",
      "live": false,
      "week": 3,
      "time_slot": "Prime Time"
    }
  ]
}
*/

function formatGameTime(dateString) {
  return new Date(dateString).toLocaleDateString('en-US', {
    weekday: 'short',
    month: 'short', 
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit'
  });
}





