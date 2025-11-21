# MLB Frontend Handoff Contract (Unjuiced)

Last updated: 2026-02-15  
Owner: `oddsmash-backend/MB`

## 1) Scope

This contract defines what Unjuiced can consume now for:

- `Hit Rate` context (recent game outcomes, PVP recency)
- `Plate IQ` context (pitch-type overlap, hot/cold zones, advanced matchup context)

It includes:

- RPC contracts
- table-level contracts
- recommended backend API response contract for frontend consumption

## 2) Current Data Availability

Production row counts at handoff time:

- `mlb_batter_vs_pitcher_game_logs`: `355,833`
- `mlb_player_hot_cold_zones`: `128,700` (hitting only)
- `mlb_batter_pitchtype_hand_splits`: `36,213`
- `mlb_pitcher_pitchtype_hand_splits`: `20,928`
- `mlb_batter_vs_pitcher_totals`: `1` (not backfilled yet)
- `mlb_batter_vs_pitcher_season_stats`: `4` (not backfilled yet)
- `mlb_batting_game_logs_statcast`: `0` (schema ready, backfill pending)

Use `mlb_batter_vs_pitcher_game_logs` as canonical PVP source for now.

## 3) Canonical IDs and Keys

- MLB player ID: `mlb_players_hr.mlb_player_id`
- MLB game ID: `mlb_games.game_id`
- Team ID: `mlb_teams.team_id`
- PVP game log unique key: `(game_id, batter_id, pitcher_id)`
- Hot/cold unique key: `(player_id, season_year, stat_group, metric_name, zone_code)`

## 4) RPC Contracts

### 4.1 `public.rpc_mlb_pitch_type_matchup_overlap`

Purpose:
- Compute pitch-type matchup overlap between a hitter and opposing pitcher using handed split pitch-type tables.

Input:
- `p_batter_id` (`integer`, required)
- `p_pitcher_id` (`integer`, required)
- `p_season_year` (`integer`, optional, defaults to latest common season)

Output row fields:
- `season_year` (`integer`)
- `pitcher_hand` (`text`)
- `batter_effective_hand` (`text`)
- `pitch_type` (`text`)
- `pitcher_pitch_percent` (`double precision`)
- `batter_pitch_percent` (`double precision`)
- `overlap_weight` (`double precision`)
- `pitcher_woba` (`double precision`)
- `batter_woba` (`double precision`)
- `pitcher_xwoba` (`double precision`)
- `batter_xwoba` (`double precision`)
- `pitcher_hard_hit_percent` (`double precision`)
- `batter_hard_hit_percent` (`double precision`)
- `pitcher_barrel_percent` (`double precision`)
- `batter_barrel_percent` (`double precision`)
- `matchup_edge_score` (`double precision`)

Frontend usage:

```ts
const { data, error } = await supabase.rpc("rpc_mlb_pitch_type_matchup_overlap", {
  p_batter_id: 592450,
  p_pitcher_id: 669373,
  p_season_year: 2025,
});
```

Example rows (real):
- `FF`: `overlap_weight=10.2038`, `matchup_edge_score=0.055714`
- `CH`: `overlap_weight=7.1269`, `matchup_edge_score=0.091047`

### 4.2 `public.fetch_recent_mlb_game_logs`

Purpose:
- Legacy recent player logs function (mixed hitter/pitcher stats).

Status:
- Available, but built from legacy `mlb_player_game_logs`.
- Use for compatibility only.
- Preferred PVP recency source is `mlb_batter_vs_pitcher_game_logs`.

## 5) Table Contracts

### 5.1 `public.mlb_batter_vs_pitcher_game_logs`

Purpose:
- Per-game batter vs specific pitcher outcomes from play-by-play.

Core fields:
- identity/context: `game_id`, `game_date`, `season_year`, `game_type`, `batter_id`, `pitcher_id`
- batting result: `plate_appearances`, `at_bats`, `hits`, `singles`, `doubles`, `triples`, `home_runs`, `strike_outs`, `walks`, `total_bases`, `rbi`
- rates: `avg`, `obp`, `slg`, `ops`
- diagnostics: `pitches_seen`, `source_events`

Recommended query:

```sql
select game_id, game_date, plate_appearances, at_bats, hits, home_runs, strike_outs, walks, total_bases, avg, obp, slg, ops
from public.mlb_batter_vs_pitcher_game_logs
where batter_id = :batter_id
  and pitcher_id = :pitcher_id
order by game_date desc
limit :n;
```

### 5.2 `public.mlb_player_hot_cold_zones`

Purpose:
- Zone-based season aggregates from `hotColdZones` endpoint.

Current load:
- `stat_group='hitting'` (2023-2025)

Metric names currently returned for hitting:
- `battingAverage`
- `onBasePercentage`
- `sluggingPercentage`
- `onBasePlusSlugging`
- `exitVelocity`

Zone model:
- strike zone: `01..09`
- non-strike zones: `11,12,13,14`
- per row includes `zone_temp`, `zone_color`, `zone_value_text`, `zone_value`

Recommended query:

```sql
select metric_name, zone_code, zone_temp, zone_value, zone_value_text
from public.mlb_player_hot_cold_zones
where player_id = :player_id
  and season_year = :season_year
  and stat_group = 'hitting'
order by metric_name, zone_code;
```

### 5.3 `public.mlb_batting_game_logs_statcast`

Purpose:
- Per-game hitter Statcast-style aggregates (barrel%, EV, hard-hit%, launch angle).

Status:
- Schema is live.
- Backfill has not started (`0` rows).
- Do not surface in UI until populated.

### 5.4 `public.mlb_batter_vs_pitcher_totals` and `public.mlb_batter_vs_pitcher_season_stats`

Purpose:
- Career/season aggregate PVP snapshots from `vsPlayer`.

Status:
- Not yet backfilled at scale.
- Use only when row count is known complete.
- Until then, derive aggregates from `mlb_batter_vs_pitcher_game_logs`.

## 6) Recommended Backend API Contract for Unjuiced

Use server-side API routes in Unjuiced to keep frontend contract stable.

### 6.1 `GET /api/mlb/plate-iq`

Query params:
- `batterId` (`number`, required)
- `pitcherId` (`number`, required)
- `seasonYear` (`number`, optional)
- `recentGames` (`number`, optional, default `10`)

Response:

```ts
type PlateIqResponse = {
  meta: {
    batterId: number;
    pitcherId: number;
    seasonYear: number | null;
    generatedAt: string;
  };
  availability: {
    overlap: boolean;
    hotCold: boolean;
    pvpRecent: boolean;
    statcastRecent: boolean;
  };
  overlap: Array<{
    pitch_type: string;
    pitcher_pitch_percent: number | null;
    batter_pitch_percent: number | null;
    overlap_weight: number | null;
    matchup_edge_score: number | null;
    pitcher_woba: number | null;
    batter_woba: number | null;
    pitcher_xwoba: number | null;
    batter_xwoba: number | null;
    pitcher_hard_hit_percent: number | null;
    batter_hard_hit_percent: number | null;
    pitcher_barrel_percent: number | null;
    batter_barrel_percent: number | null;
  }>;
  hotCold: {
    statGroup: "hitting";
    seasonYear: number | null;
    metrics: Record<string, Array<{
      zone_code: string;
      zone_temp: string | null;
      zone_value: number | null;
      zone_value_text: string | null;
      zone_color: string | null;
    }>>;
  } | null;
  pvpRecent: Array<{
    game_id: number;
    game_date: string;
    plate_appearances: number | null;
    at_bats: number | null;
    hits: number | null;
    home_runs: number | null;
    strike_outs: number | null;
    walks: number | null;
    total_bases: number | null;
    avg: number | null;
    obp: number | null;
    slg: number | null;
    ops: number | null;
  }>;
  statcastRecent: Array<{
    game_id: number;
    official_date: string;
    barrels: number | null;
    barrel_percent: number | null;
    avg_exit_velocity: number | null;
    max_exit_velocity: number | null;
    hard_hit_percent: number | null;
    avg_launch_angle: number | null;
  }>;
};
```

Contract rules:
- Return `200` with partial data if one source is missing; do not hard fail.
- Fill `availability` booleans per section.
- Return empty arrays for unavailable list sections.
- Return `hotCold: null` if no rows.

### 6.2 `GET /api/mlb/hit-rate` (optional, if separated)

If split from Plate IQ, keep it lightweight and sourced from existing hit-rate pipeline and `mlb_batter_vs_pitcher_game_logs`.

## 7) Error Contract

Route errors should follow:

```json
{
  "error": {
    "code": "VALIDATION_ERROR | UPSTREAM_ERROR | INTERNAL_ERROR",
    "message": "string"
  }
}
```

Use:
- `400` invalid params
- `502` Supabase/RPC upstream failure
- `500` unknown internal error

## 8) Data Freshness Contract

Every response should include:
- `generatedAt` (server timestamp)
- optional `dataAsOf` section with max `updated_at`/`last_updated` timestamps per source

## 9) Immediate Build Order for Unjuiced Agent

1. Implement `GET /api/mlb/plate-iq` with the exact response contract above.
2. Wire to frontend Plate IQ tab using `availability` flags.
3. Keep Hit Rate tab basic; add deep sections only when available.
4. Do not depend on `mlb_batting_game_logs_statcast` until its backfill is complete.

