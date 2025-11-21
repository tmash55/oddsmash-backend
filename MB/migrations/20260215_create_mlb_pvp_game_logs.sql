-- Per-game batter vs pitcher logs derived from MLB play-by-play (feed/live).

create table if not exists public.mlb_batter_vs_pitcher_game_logs (
    id bigint generated always as identity primary key,
    game_id integer not null,
    game_date date not null,
    season_year integer not null,
    game_type text not null,
    batter_id integer not null,
    pitcher_id integer not null,
    batting_team_id integer,
    pitching_team_id integer,
    is_home boolean,
    plate_appearances integer not null default 0,
    at_bats integer not null default 0,
    hits integer not null default 0,
    singles integer not null default 0,
    doubles integer not null default 0,
    triples integer not null default 0,
    home_runs integer not null default 0,
    strike_outs integer not null default 0,
    walks integer not null default 0,
    intentional_walks integer not null default 0,
    hit_by_pitch integer not null default 0,
    sac_flies integer not null default 0,
    sac_bunts integer not null default 0,
    rbi integer not null default 0,
    total_bases integer not null default 0,
    pitches_seen integer not null default 0,
    first_pa_atbat_index integer,
    last_pa_atbat_index integer,
    avg double precision,
    obp double precision,
    slg double precision,
    ops double precision,
    source_events jsonb not null default '[]'::jsonb,
    created_at timestamp with time zone not null default now(),
    updated_at timestamp with time zone not null default now(),
    last_refreshed_at timestamp with time zone not null default now(),
    constraint mlb_batter_vs_pitcher_game_logs_uq unique (game_id, batter_id, pitcher_id)
);

create index if not exists idx_mlb_bvp_game_logs_game_date
    on public.mlb_batter_vs_pitcher_game_logs (game_date desc);

create index if not exists idx_mlb_bvp_game_logs_batter_date
    on public.mlb_batter_vs_pitcher_game_logs (batter_id, game_date desc);

create index if not exists idx_mlb_bvp_game_logs_pitcher_date
    on public.mlb_batter_vs_pitcher_game_logs (pitcher_id, game_date desc);

create index if not exists idx_mlb_bvp_game_logs_pair_date
    on public.mlb_batter_vs_pitcher_game_logs (batter_id, pitcher_id, game_date desc);
