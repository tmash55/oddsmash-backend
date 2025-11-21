# MLB Data Roadmap (2023-current)

Last updated: 2026-02-12

## Goal

Build a clean, reusable MLB data pipeline for:

- historical backfill (2023 through current season)
- daily refreshes during season (games, players, logs, season aggregates, splits)
- frontend use cases (hit rates, cheat sheets, matchup views)

## Current table snapshot

Validated in Supabase:

- `mlb_batting_season_stats`: 1,195 rows, season `2023` only
- `mlb_pitching_season_stats`: 1,195 rows, season `2023` only
- `mlb_games`: 2,430 rows, date range `2025-03-18` to `2025-09-28`
- `mlb_schedule`: 2,547 rows, date range `2025-03-17` to `2025-09-28`
- `mlb_player_game_logs`: 65,661 rows (legacy + ongoing writes)
- `mlb_player_split_stats`: 2,367 rows
- `mlb_players_hr`: 1,195 rows (new canonical player table)

## Venue endpoint findings

Validated against MLB StatsAPI `GET /api/v1/venues` with `hydrate=location,fieldInfo,timezone`:

- returned 1,584 venue records
- returned 32 flattened fields
- reliable core fields for canonical table:
  - identity: `id`, `name`, `link`, `active`, `season`
  - location: city/state/country + address and coordinates
  - timezone: `timeZone.id`, `timeZone.tz`, offsets
  - park dimensions: `fieldInfo.capacity`, lines/alleys, `roofType`, `turfType`

## Canonical model (target)

### Keep as canonical

- `mlb_teams`
- `mlb_players_hr`
- `mlb_batting_season_stats`
- `mlb_pitching_season_stats`
- `mlb_player_game_logs` (reuse table, refresh data and align columns)

### Create new canonical table

- `mlb_venues`
  - key: `venue_id`
  - includes: `name`, `city`, `state`, `country`, `timezone`, `roof_type`, `turf_type`, `capacity`, `active`, timestamps

### Games/schedule recommendation

Recommended: use **one canonical games table** and avoid split ownership between `mlb_games` and `mlb_schedule`.

- Reuse `mlb_games` as canonical (preferred to reduce FK churn)
- Add any missing schedule/status fields into `mlb_games`
- Add `venue_id` FK to `mlb_venues`
- Deprecate `mlb_schedule` after migration and parity checks

Alternative (more migration work): create `mlb_games_hr` and rewire FKs from logs/splits/consumers.

## Legacy/experimental tables

### Keep for now (do not delete yet)

- `mlb_batter_advanced_stats`
- `mlb_pitcher_advanced_stats`
- `mlb_batter_pitchtype_summary`
- `mlb_pitcher_pitchtype_summary`

Reason: useful reference while advanced/pitch-type ingestion is rebuilt.

### Likely deprecate later

- `mlb_players` (overlap with `mlb_players_hr`)
- `mlb_schedule` (if `mlb_games` becomes canonical)

Deprecation rule: only drop after new pipeline is fully backfilled and all reads are migrated.

## Split stats recommendation

Current `mlb_player_split_stats` mixes hitting/pitching concerns.

Target split:

- `mlb_batter_split_stats`
- `mlb_pitcher_split_stats`

Benefits:

- cleaner schema and indexing
- simpler frontend queries
- clearer ingestion ownership by stat family

## Backfill execution order

1. Teams and venues
2. Players (`mlb_players_hr`)
3. Games (2023-current)
4. Player game logs (keyed by `game_id`, `player_id`)
5. Season stats (batting/pitching for 2023-current)
6. Split stats (batter/pitcher)
7. Advanced and pitch-type stats

## Reusable ingestion architecture

Implement each domain with both modes:

- `--mode backfill --start-season 2023 --end-season <current>`
- `--mode daily --date <YYYY-MM-DD>` (default: yesterday)

Script layout target:

- `MB/ingest_teams.py`
- `MB/ingest_venues.py`
- `MB/ingest_players_hr.py`
- `MB/ingest_games.py`
- `MB/ingest_player_game_logs.py`
- `MB/ingest_season_stats.py`
- `MB/ingest_splits.py`

Shared behavior:

- idempotent upserts
- retryable API calls
- per-run logging and row counters
- deterministic date windows

## Guardrails

- No destructive table drops until parity checks pass
- Keep old tables read-only during migration
- Add indexes before large backfills (`game_id`, `player_id`, `team_id`, `official_date`/`game_date`)
- Prefer incremental refresh after initial full backfill

## Immediate next actions

1. Reuse `mlb_games` (recommended) vs create `mlb_games_hr` (final decision)
2. Build `MB/ingest_games.py` for `2023-current`
3. Build `MB/ingest_player_game_logs.py` keyed off canonical games
4. Add `mlb_games.venue_id -> mlb_venues.venue_id` FK after venue backfill/parity checks
5. Add daily runner shell script for yesterday refresh

## Latest progress (2026-02-12)

- Expanded both pitch-type summary tables with richer Savant metrics:
  - `obp`, `iso`, `babip`
  - `xba`, `xslg`, `xwoba` (aliases for expected stats)
  - `launch_angle_avg`, `exit_velocity_avg`
  - `sweet_spot_percent`, `barrel_batted_rate`
  - `total_pitches`
- Updated `MB/ingest_mlb_pitch_type_summary_savant.py` to parse Savant `leaderboardData` directly from the page payload (CSV fallback retained).
- Completed live backfill for 2023-2026 (both pitcher + batter entities).

## Next implementation queue

1. Add handedness splits table(s) for pitch-type context (`vs LHB` / `vs RHB`) once source endpoint is finalized.
2. Add batter-order vulnerability features (pitcher results by lineup spot) for prop-use cases.
3. Add daily incremental mode for Savant pitch-type refresh (current season only) with a rolling lookback.
4. Decide cleanup strategy for legacy rows not returned by Savant (retain mixed history vs replace per-season with Savant-only keys).
