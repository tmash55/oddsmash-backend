# MLB Backfill (2023-current)

This directory is for MLB ingestion and hit-rate pipelines, starting with historical backfill from the 2023 season through the current season.

## Setup

```bash
python -m pip install -r MB/requirements.txt
```

## Starter script

```bash
python MB/backfill_mlb_stats.py --start-season 2023
```

## Venue discovery

Inspect venue fields and export canonical rows:

```bash
python MB/inspect_mlb_venues.py --csv-out MB/mlb_venues_snapshot.csv
```

Backfill venues to Supabase (`mlb_venues`):

```bash
python MB/backfill_mlb_venues.py
```

## Games ingest

Backfill canonical MLB games (2023-current by season windows):

```bash
python MB/ingest_mlb_games.py --mode backfill --start-season 2023
```

Daily refresh (default date: yesterday, with lookback/lookahead window for delays/makeups):

```bash
python MB/ingest_mlb_games.py --mode daily
```

## Season stats ingest

Backfill batting + pitching regular season stats:

```bash
python MB/ingest_mlb_season_stats.py --table-set regular --start-season 2023
```

Backfill batting + pitching postseason stats into dedicated postseason tables:

```bash
python MB/ingest_mlb_season_stats.py --table-set postseason --start-season 2023
```

## Boxscore Game Logs (Basic)

Backfill split batting/pitching game logs from `game/{gamePk}/boxscore`:

```bash
python MB/ingest_mlb_game_logs_boxscore.py --mode backfill --start-season 2023
```

Daily refresh (recent completed/final games):

```bash
python MB/ingest_mlb_game_logs_boxscore.py --mode daily
```

## Batting Statcast Game Logs (Feed/Live)

Backfill per-game hitter Statcast metrics (barrel%, hard-hit%, EV/LA, distance) from pitch-by-pitch `feed/live`:

```bash
python MB/ingest_mlb_batting_statcast_game_logs.py --mode backfill --start-season 2023 --end-season 2026
```

Daily refresh:

```bash
python MB/ingest_mlb_batting_statcast_game_logs.py --mode daily --lookback-days 1
```

Dry run:

```bash
python MB/ingest_mlb_batting_statcast_game_logs.py --mode daily --dry-run --max-games 5
```

## Pitch-Type Summary (MLB API)

Backfill batter + pitcher pitch-type summary tables from `pitchArsenal`:

```bash
python MB/ingest_mlb_pitch_type_summary.py --start-season 2023
```

Dry run:

```bash
python MB/ingest_mlb_pitch_type_summary.py --start-season 2023 --dry-run
```

Populate advanced pitch-type fields (run value, wOBA, whiff, x stats) from Savant CSV:

```bash
python MB/ingest_mlb_pitch_type_summary_savant.py --entity pitcher --start-season 2023 --end-season 2025
```

Backfill both batter + pitcher with extended Savant metrics (xBA/xSLG/xwOBA aliases, barrel%, EV, LA, sweet-spot%, OBP/ISO/BABIP):

```bash
python MB/ingest_mlb_pitch_type_summary_savant.py --entity both --start-season 2023 --end-season 2026
```

## Pitch-Type Hand Splits (Savant)

Backfill batter + pitcher pitch-type splits vs opponent handedness (`hand=R|L`):

```bash
python MB/ingest_mlb_pitch_type_hand_splits.py --entity both --start-season 2023 --end-season 2025
```

Dry run:

```bash
python MB/ingest_mlb_pitch_type_hand_splits.py --entity both --start-season 2023 --end-season 2025 --dry-run --max-player-seasons 50
```

Pitch-type overlap for a batter vs opposing pitcher (uses handed split tables and pitch mix overlap):

```sql
select *
from public.rpc_mlb_pitch_type_matchup_overlap(592450, 669373, 2025);
```

## Hot/Cold Zones

Backfill hitter + pitcher hot/cold zones from `people/{id}/stats?stats=hotColdZones`:

```bash
python MB/ingest_mlb_hot_cold_zones.py --group both --start-season 2023 --end-season 2026
```

Hitting only:

```bash
python MB/ingest_mlb_hot_cold_zones.py --group hitting --start-season 2023 --end-season 2026
```

Dry run:

```bash
python MB/ingest_mlb_hot_cold_zones.py --group both --start-season 2024 --end-season 2024 --max-player-seasons 25 --dry-run
```

## Sleeper ID Sync

Backfill missing `sleeper_player_id` in `mlb_players_hr` from Sleeper MLB players:

```bash
python MB/sync_mlb_sleeper_ids.py
```

Dry run:

```bash
python MB/sync_mlb_sleeper_ids.py --dry-run
```

## PVP (Batter vs Pitcher)

Daily refresh for likely matchup pairs using upcoming games (`mlb_games`) probable pitchers and opposing team hitters (`mlb_players_hr`):

```bash
python MB/ingest_mlb_pvp_stats.py --mode daily --lookahead-days 1
```

Explicit pairs mode (single pair or CSV/JSON file):

```bash
python MB/ingest_mlb_pvp_stats.py --mode pairs --batter-id 592450 --pitcher-id 669373
```

```bash
python MB/ingest_mlb_pvp_stats.py --mode pairs --pairs-file MB/pvp_pairs.csv
```

Dry run:

```bash
python MB/ingest_mlb_pvp_stats.py --mode daily --dry-run --max-pairs 100
```

## PVP Game Logs (Play-by-Play)

Daily refresh from finalized recent games (`feed/live`):

```bash
python MB/ingest_mlb_pvp_game_logs.py --mode daily --lookback-days 1
```

Backfill by season range (can be extended for deeper history):

```bash
python MB/ingest_mlb_pvp_game_logs.py --mode backfill --start-season 2023 --end-season 2026
```

Dry run:

```bash
python MB/ingest_mlb_pvp_game_logs.py --mode daily --dry-run --max-games 10
```
