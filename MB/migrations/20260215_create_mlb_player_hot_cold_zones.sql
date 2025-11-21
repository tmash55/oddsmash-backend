create table if not exists public.mlb_player_hot_cold_zones (
    id bigint generated always as identity primary key,
    player_id integer not null,
    season_year integer not null,
    stat_group text not null check (stat_group in ('hitting', 'pitching')),
    metric_name text not null,
    zone_code text not null,
    zone_temp text,
    zone_color text,
    zone_value_text text,
    zone_value double precision,
    source_payload jsonb,
    created_at timestamp with time zone not null default now(),
    updated_at timestamp with time zone not null default now(),
    last_updated timestamp with time zone not null default now(),
    constraint mlb_player_hot_cold_zones_uq
        unique (player_id, season_year, stat_group, metric_name, zone_code),
    constraint mlb_player_hot_cold_zones_player_id_fkey
        foreign key (player_id) references public.mlb_players_hr(mlb_player_id) on delete cascade
);

create index if not exists idx_mlb_player_hot_cold_player_season_group
    on public.mlb_player_hot_cold_zones (player_id, season_year, stat_group);

create index if not exists idx_mlb_player_hot_cold_season_group_metric
    on public.mlb_player_hot_cold_zones (season_year, stat_group, metric_name);

create index if not exists idx_mlb_player_hot_cold_zone
    on public.mlb_player_hot_cold_zones (zone_code, zone_temp);

