-- Career and season-level batter vs pitcher (PVP) aggregates from MLB StatsAPI.

create table if not exists public.mlb_batter_vs_pitcher_totals (
    id bigint generated always as identity primary key,
    batter_id integer not null,
    pitcher_id integer not null,
    game_type text,
    has_matchup_data boolean not null default true,
    games_played integer,
    at_bats integer,
    plate_appearances integer,
    hits integer,
    doubles integer,
    triples integer,
    home_runs integer,
    strike_outs integer,
    base_on_balls integer,
    intentional_walks integer,
    hit_by_pitch integer,
    rbi integer,
    runs integer,
    total_bases integer,
    number_of_pitches integer,
    left_on_base integer,
    sac_bunts integer,
    sac_flies integer,
    ground_outs integer,
    air_outs integer,
    ground_into_double_play integer,
    ground_into_triple_play integer,
    avg double precision,
    obp double precision,
    slg double precision,
    ops double precision,
    babip double precision,
    ground_outs_to_airouts double precision,
    at_bats_per_home_run double precision,
    source_payload jsonb not null default '{}'::jsonb,
    last_refreshed_at timestamp with time zone not null default now(),
    created_at timestamp with time zone not null default now(),
    updated_at timestamp with time zone not null default now(),
    constraint mlb_batter_vs_pitcher_totals_uq unique (batter_id, pitcher_id)
);

create index if not exists idx_mlb_batter_vs_pitcher_totals_batter
    on public.mlb_batter_vs_pitcher_totals (batter_id);

create index if not exists idx_mlb_batter_vs_pitcher_totals_pitcher
    on public.mlb_batter_vs_pitcher_totals (pitcher_id);

create index if not exists idx_mlb_batter_vs_pitcher_totals_refreshed
    on public.mlb_batter_vs_pitcher_totals (last_refreshed_at desc);

create table if not exists public.mlb_batter_vs_pitcher_season_stats (
    id bigint generated always as identity primary key,
    batter_id integer not null,
    pitcher_id integer not null,
    season_year integer not null,
    game_type text,
    games_played integer,
    at_bats integer,
    plate_appearances integer,
    hits integer,
    doubles integer,
    triples integer,
    home_runs integer,
    strike_outs integer,
    base_on_balls integer,
    intentional_walks integer,
    hit_by_pitch integer,
    rbi integer,
    runs integer,
    total_bases integer,
    number_of_pitches integer,
    left_on_base integer,
    sac_bunts integer,
    sac_flies integer,
    ground_outs integer,
    air_outs integer,
    ground_into_double_play integer,
    ground_into_triple_play integer,
    avg double precision,
    obp double precision,
    slg double precision,
    ops double precision,
    babip double precision,
    ground_outs_to_airouts double precision,
    at_bats_per_home_run double precision,
    source_payload jsonb not null default '{}'::jsonb,
    last_refreshed_at timestamp with time zone not null default now(),
    created_at timestamp with time zone not null default now(),
    updated_at timestamp with time zone not null default now(),
    constraint mlb_batter_vs_pitcher_season_stats_uq unique (batter_id, pitcher_id, season_year)
);

create index if not exists idx_mlb_batter_vs_pitcher_season_stats_batter_season
    on public.mlb_batter_vs_pitcher_season_stats (batter_id, season_year);

create index if not exists idx_mlb_batter_vs_pitcher_season_stats_pitcher_season
    on public.mlb_batter_vs_pitcher_season_stats (pitcher_id, season_year);

create index if not exists idx_mlb_batter_vs_pitcher_season_stats_season
    on public.mlb_batter_vs_pitcher_season_stats (season_year);
