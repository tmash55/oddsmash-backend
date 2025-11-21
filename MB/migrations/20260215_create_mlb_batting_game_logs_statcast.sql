create table if not exists public.mlb_batting_game_logs_statcast (
    game_id integer not null,
    player_id integer not null,
    team_id integer not null,
    opponent_team_id integer not null,
    season_year integer not null,
    game_type text not null,
    official_date date not null,
    is_home boolean not null,
    plate_appearances integer not null default 0,
    batted_ball_events integer not null default 0,
    tracked_batted_ball_events integer not null default 0,
    barrels integer not null default 0,
    hard_hit_bbe integer not null default 0,
    sweet_spot_bbe integer not null default 0,
    avg_exit_velocity double precision,
    max_exit_velocity double precision,
    avg_launch_angle double precision,
    avg_hit_distance double precision,
    barrel_percent double precision,
    hard_hit_percent double precision,
    sweet_spot_percent double precision,
    source text not null default 'mlb_feed_live',
    source_payload jsonb,
    created_at timestamp with time zone not null default now(),
    updated_at timestamp with time zone not null default now(),
    primary key (game_id, player_id),
    constraint mlb_batting_game_logs_statcast_game_id_fkey
        foreign key (game_id) references public.mlb_games(game_id) on delete cascade,
    constraint mlb_batting_game_logs_statcast_player_id_fkey
        foreign key (player_id) references public.mlb_players_hr(mlb_player_id) on delete cascade,
    constraint mlb_batting_game_logs_statcast_team_id_fkey
        foreign key (team_id) references public.mlb_teams(team_id) on delete cascade,
    constraint mlb_batting_game_logs_statcast_opponent_team_id_fkey
        foreign key (opponent_team_id) references public.mlb_teams(team_id) on delete cascade
);

create index if not exists idx_mlb_batting_statcast_player_date
    on public.mlb_batting_game_logs_statcast (player_id, official_date desc);

create index if not exists idx_mlb_batting_statcast_team_date
    on public.mlb_batting_game_logs_statcast (team_id, official_date desc);

create index if not exists idx_mlb_batting_statcast_date
    on public.mlb_batting_game_logs_statcast (official_date desc);

create index if not exists idx_mlb_batting_statcast_season_type
    on public.mlb_batting_game_logs_statcast (season_year, game_type);

