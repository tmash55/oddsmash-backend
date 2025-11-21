# MLB Hit Rate Build Plan (Pre-Coding)

Last updated: 2026-02-18

## Objective

Ship an NBA-style MLB hit-rate pipeline with:
1. `public.mlb_hit_rate_profiles` for fast frontend reads.
2. Repeatable core ingestion jobs.
3. A profile refresh job every `30-45` minutes during active windows.

## Recommendation (Honest)

Use **cross-season rolling windows** as the primary hit-rate model:
1. `L5` and `L20` always use a player's most recent completed regular-season games.
2. At season start, this includes end-of-year games from the prior season.
3. Do not hard reset rolling windows on Opening Day.

Reason:
1. Keeps hit-rate signal useful on day 1.
2. Avoids early-season small-sample instability.
3. Matches practical user expectations for recent form.

Window policy:
1. Primary ranking metrics are `L5` and `L20`.
2. Rolling windows are cross-season, regular-season only.
3. Keep sample-size columns so frontend can confidence-label each card.
4. Keep `season_pct` as an optional secondary context metric.

## Phase 1 Scope

Launch hitters first:
1. `player_hits`
2. `player_total_bases`
3. `player_home_runs`
4. `player_runs_scored`
5. `player_rbi`

Pitchers can be phase 2 (`pitcher_strikeouts`) after hitter flow is stable.

## Existing Data Inputs (Ready)

1. `mlb_games`
2. `mlb_players_hr`
3. `mlb_batting_game_logs`
4. `mlb_pitching_game_logs`
5. Enrichment tables for later UI sections:
6. `mlb_batter_vs_pitcher_game_logs`
7. `mlb_batter_pitchtype_hand_splits`
8. `mlb_pitcher_pitchtype_hand_splits`
9. `mlb_player_hot_cold_zones`

## Planned Table Contract

Table: `public.mlb_hit_rate_profiles`

Identity and joins:
1. `player_id`, `team_id`, `opponent_team_id`
2. `game_id`, `game_date`
3. `market`, `line`
4. `event_id`, `odds_selection_id`

Profile metrics:
1. `last_5_pct`, `last_20_pct`, `season_pct`
2. `last_5_avg`, `last_20_avg`, `season_avg`
3. `hit_streak`

Sample and baseline metadata:
1. `sample_size_l5`, `sample_size_l20`, `sample_size_season`
2. `rolling_window_mode` text default `cross_season_regular`

Odds quality fields:
1. `over_price`, `under_price`
2. `book_count`
3. `line_quality`

Debug/detail payload:
1. `game_logs` jsonb
2. `created_at`, `updated_at`

Uniqueness:
1. Start with primary-line pattern: unique `(player_id, market, game_id)`.
2. If alt-line support is needed later, migrate to `(player_id, market, game_id, line)`.

## Script Plan

Script A: `MB/build_mlb_hit_rate_profiles.py`
1. Modes: `--mode backfill`, `--mode daily`, `--dry-run`.
2. Reads primary lines from MLB odds source.
3. Maps market to stat column.
4. Loads player game logs from Supabase.
5. Computes cross-season rolling L5/L20 metrics plus optional season metrics.
6. Upserts to `mlb_hit_rate_profiles` in batches.

Script B: daily core ingestion chain (existing scripts, ordered)
1. `MB/ingest_mlb_games.py --mode daily`
2. `MB/ingest_mlb_game_logs_boxscore.py --mode daily`
3. `MB/ingest_mlb_season_stats.py --table-set regular`
4. Optional enrichments:
5. `MB/ingest_mlb_pvp_game_logs.py --mode daily`
6. `MB/ingest_mlb_hot_cold_zones.py --group hitting`

## Market Mapping

1. `player_hits` -> `hits`
2. `player_total_bases` -> `total_bases`
3. `player_home_runs` -> `home_runs`
4. `player_runs_scored` -> `runs`
5. `player_rbi` -> `rbi`

Hit rule:
1. Over hit if `market_stat > line`.
2. Push behavior for integers/half-lines is handled naturally by the comparison.

## Cron Plan (VPS)

Core data freshness:
1. Morning run for prior-day finalization (for example 06:30 local).
2. Optional afternoon catch-up run (for postponements and makeup updates).

Hit-rate refresh:
1. Every `30-45` minutes during active MLB windows.
2. Upsert-only and idempotent.
3. Keep logs with row counts and runtime per run.

## QA Gates Before Production

1. Validate 25+ player/market rows manually against source logs.
2. Verify uniqueness and upsert behavior under line movement.
3. Verify runtime target under active slate (goal: under 10 minutes).
4. Verify frontend sorts/filters by `last_5_pct`, `last_20_pct`, and `line_quality`.
5. Verify missing odds and low-sample players fail gracefully (no hard errors).

## Decisions To Lock Before Coding

1. Primary-line only now: yes.
2. Phase 1 market set: hitters only.
3. Rolling window model: cross-season regular-season only.
4. Postseason inclusion in rolling windows: no for phase 1.
5. Refresh cadence: every 30 minutes or every 45 minutes.

## Execution Sequence

1. Approve this plan and locked decisions.
2. Create migration for `mlb_hit_rate_profiles` + indexes.
3. Implement `MB/build_mlb_hit_rate_profiles.py` with `--dry-run`.
4. Run small validation batch.
5. Seed profiles using most recent regular-season history (cross-season rolling source).
6. Enable cron refresh.
