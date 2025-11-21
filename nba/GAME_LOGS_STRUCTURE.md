# Game Logs Structure - Complete Reference

## Overview

All markets now include:
- ✅ **20 games** (up from 10)
- ✅ **Teammates out** with market-specific averages
- ✅ **Win/loss** and **margin**
- ✅ **Market-specific supporting stats**

---

## Base Structure (All Markets)

Every game log includes:

```json
{
  "game_id": "0022500123",
  "date": "2024-11-20",
  "opponent_team_id": 1610612744,
  "home_away": "H",
  "market_stat": 32,          // The actual stat value for this market
  "minutes": "35:24",
  "supporting_stats": { },    // Market-specific (see below)
  "teammates_out": [ ],       // Market-specific averages
  "win_loss": "W",
  "margin": "+12"
}
```

---

## Market-Specific Supporting Stats

### 1. player_points

```json
"supporting_stats": {
  "fgm": 12,
  "fga": 22,
  "fg3m": 4,
  "fg3a": 10,
  "ftm": 4,
  "fta": 5,
  "usage": 31.2
}
```

**Teammates out example:**
```json
"teammates_out": [
  { "player_id": 203110, "name": "Draymond Green", "avg": 8.5 }  // Points avg
]
```

---

### 2. player_rebounds

```json
"supporting_stats": {
  "oreb": 3,
  "dreb": 7,
  "reb": 10,
  "potential_reb": 15,
  "potential_def_reb": 12,
  "potential_off_reb": 5
}
```

**Teammates out example:**
```json
"teammates_out": [
  { "player_id": 203110, "name": "Draymond Green", "avg": 6.8 }  // Rebounds avg
]
```

---

### 3. player_assists

```json
"supporting_stats": {
  "ast": 9,
  "passes": 52,
  "potential_assists": 12,  // Currently null (not in API data)
  "tov": 3
}
```

**Teammates out example:**
```json
"teammates_out": [
  { "player_id": 203110, "name": "Draymond Green", "avg": 5.2 }  // Assists avg
]
```

---

### 4. player_threes_made

```json
"supporting_stats": {
  "fg3m": 5,
  "fg3a": 12,
  "fg3_pct": 41.7
}
```

**Teammates out example:**
```json
"teammates_out": [
  { "player_id": 203110, "name": "Draymond Green", "avg": 1.2 }  // 3PM avg
]
```

---

### 5. player_blocks / player_steals

```json
"supporting_stats": {
  "blk": 2,
  "stl": 1
}
```

**Teammates out example:**
```json
"teammates_out": [
  { "player_id": 203110, "name": "Draymond Green", "avg": 0.8 }  // Blocks or Steals avg
]
```

---

### 6. player_points_rebounds_assists (PRA)

```json
"supporting_stats": {
  "pts": 28,
  "reb": 7,
  "ast": 6,
  "fgm": 12,
  "fga": 22,
  "oreb": 2,
  "dreb": 5
}
```

**Teammates out example:**
```json
"teammates_out": [
  { "player_id": 203110, "name": "Draymond Green", "avg": 20.5 }  // PRA avg (pts+reb+ast)
]
```

---

### 7. player_points_rebounds (PR)

```json
"supporting_stats": {
  "pts": 28,
  "reb": 7,
  "fgm": 12,
  "fga": 22,
  "oreb": 2,
  "dreb": 5
}
```

**Teammates out example:**
```json
"teammates_out": [
  { "player_id": 203110, "name": "Draymond Green", "avg": 15.3 }  // PR avg (pts+reb)
]
```

---

### 8. player_points_assists (PA)

```json
"supporting_stats": {
  "pts": 28,
  "ast": 6,
  "fgm": 12,
  "fga": 22,
  "passes": 52
}
```

**Teammates out example:**
```json
"teammates_out": [
  { "player_id": 203110, "name": "Draymond Green", "avg": 13.7 }  // PA avg (pts+ast)
]
```

---

### 9. player_rebounds_assists (RA)

```json
"supporting_stats": {
  "reb": 7,
  "ast": 6,
  "oreb": 2,
  "dreb": 5,
  "passes": 52
}
```

**Teammates out example:**
```json
"teammates_out": [
  { "player_id": 203110, "name": "Draymond Green", "avg": 12.0 }  // RA avg (reb+ast)
]
```

---

### 10. player_blocks_steals (BS)

```json
"supporting_stats": {
  "blk": 2,
  "stl": 1
}
```

**Teammates out example:**
```json
"teammates_out": [
  { "player_id": 203110, "name": "Draymond Green", "avg": 1.5 }  // BS avg (blk+stl)
]
```

---

## Complete Example (PRA Market)

```json
{
  "game_id": "0022500123",
  "date": "2024-11-20",
  "opponent_team_id": 1610612744,
  "home_away": "H",
  "market_stat": 41,                    // PRA total (28+7+6)
  "minutes": "35:24",
  "supporting_stats": {
    "pts": 28,
    "reb": 7,
    "ast": 6,
    "fgm": 12,
    "fga": 22,
    "oreb": 2,
    "dreb": 5
  },
  "teammates_out": [
    { 
      "player_id": 203110, 
      "name": "Draymond Green", 
      "avg": 20.5                       // His PRA average
    },
    { 
      "player_id": 1628983, 
      "name": "Andrew Wiggins", 
      "avg": 28.3                       // His PRA average
    }
  ],
  "win_loss": "W",
  "margin": "+12"
}
```

---

## Frontend Display Examples

### Points Market

```tsx
function PointsGameLog({ game }) {
  return (
    <div className="game-log">
      <div className="header">
        {game.date} vs Team {game.opponent_team_id} ({game.home_away})
      </div>
      
      <div className="main-stat">
        {game.market_stat} PTS
      </div>
      
      <div className="shooting">
        FG: {game.supporting_stats.fgm}/{game.supporting_stats.fga}
        {' '}
        3PT: {game.supporting_stats.fg3m}/{game.supporting_stats.fg3a}
        {' '}
        FT: {game.supporting_stats.ftm}/{game.supporting_stats.fta}
      </div>
      
      {game.teammates_out.length > 0 && (
        <div className="teammates-out">
          Teammates Out: {game.teammates_out.map(t => 
            `${t.name} (${t.avg} ppg)`
          ).join(', ')}
        </div>
      )}
      
      <div className="result">
        {game.win_loss} {game.margin}
      </div>
    </div>
  );
}
```

### Rebounds Market

```tsx
function ReboundsGameLog({ game }) {
  return (
    <div className="game-log">
      <div className="main-stat">
        {game.market_stat} REB
      </div>
      
      <div className="rebounding">
        OREB: {game.supporting_stats.oreb}
        {' '}
        DREB: {game.supporting_stats.dreb}
        {' '}
        Potential: {game.supporting_stats.potential_reb}
      </div>
      
      {game.teammates_out.length > 0 && (
        <div className="teammates-out">
          Teammates Out: {game.teammates_out.map(t => 
            `${t.name} (${t.avg} rpg)`  // Rebounds per game
          ).join(', ')}
        </div>
      )}
    </div>
  );
}
```

### PRA Market

```tsx
function PRAGameLog({ game }) {
  const { pts, reb, ast } = game.supporting_stats;
  
  return (
    <div className="game-log">
      <div className="main-stat">
        {game.market_stat} PRA
      </div>
      
      <div className="breakdown">
        {pts} PTS / {reb} REB / {ast} AST
      </div>
      
      <div className="shooting">
        FG: {game.supporting_stats.fgm}/{game.supporting_stats.fga}
      </div>
      
      {game.teammates_out.length > 0 && (
        <div className="teammates-out">
          Teammates Out: {game.teammates_out.map(t => 
            `${t.name} (${t.avg} PRA)`  // PRA average
          ).join(', ')}
        </div>
      )}
      
      <div className="result">
        {game.win_loss} {game.margin}
      </div>
    </div>
  );
}
```

---

## Teammate Average Calculation

For combo markets, teammates' averages are calculated by summing stats per game:

**Example for PRA:**
```python
# Teammate's last 10 games (excluding preseason)
Game 1: 25 pts + 8 reb + 5 ast = 38 PRA
Game 2: 28 pts + 6 reb + 7 ast = 41 PRA
Game 3: 22 pts + 9 reb + 4 ast = 35 PRA
...
Game 10: 26 pts + 7 reb + 6 ast = 39 PRA

Average: (38 + 41 + 35 + ... + 39) / 10 = 37.2 PRA
```

This is stored in `teammates_out[i].avg`

---

## Storage Impact

**Before (player_points only enhanced):**
- 1 market with full data: ~2KB
- 10 markets with minimal data: ~5KB
- **Total: ~7KB per player**

**After (all markets enhanced):**
- 11 markets with full data: ~15KB
- **Total: ~15KB per player**

With 500 players × 11 markets = **~7.5MB total** (very reasonable!)

---

## Benefits

1. ✅ **Context-aware teammates out** - See PRA averages for PRA markets, points for points, etc.
2. ✅ **Market-specific analysis** - Rebounding stats for rebounds, shooting for points
3. ✅ **Full 20 games** - Complete coverage of L20 window
4. ✅ **Consistent structure** - All markets follow same pattern
5. ✅ **Better insights** - Understand how missing teammates impacted each specific stat

---

## Deployment

After running the updated calculator:

```bash
PYTHONPATH=/opt/oddsmash /opt/oddsmash/.venv/bin/python \
  /opt/oddsmash/ingestors/calculate_hit_rates.py
```

All markets will have rich, contextualized game logs! 🎯









