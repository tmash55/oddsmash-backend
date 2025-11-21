create table if not exists public.mlb_batting_postseason_stats (
    like public.mlb_batting_season_stats
        including defaults
        including generated
        including identity
        including comments
);

create table if not exists public.mlb_pitching_postseason_stats (
    like public.mlb_pitching_season_stats
        including defaults
        including generated
        including identity
        including comments
);

do $$
begin
    if not exists (
        select 1
        from pg_constraint
        where conname = 'mlb_batting_postseason_stats_pkey'
    ) then
        alter table public.mlb_batting_postseason_stats
            add constraint mlb_batting_postseason_stats_pkey
            primary key (person_id, season);
    end if;
end $$;

do $$
begin
    if not exists (
        select 1
        from pg_constraint
        where conname = 'mlb_batting_postseason_stats_person_id_fkey'
    ) then
        alter table public.mlb_batting_postseason_stats
            add constraint mlb_batting_postseason_stats_person_id_fkey
            foreign key (person_id) references public.mlb_players_hr(mlb_player_id);
    end if;
end $$;

do $$
begin
    if not exists (
        select 1
        from pg_constraint
        where conname = 'mlb_pitching_postseason_stats_pkey'
    ) then
        alter table public.mlb_pitching_postseason_stats
            add constraint mlb_pitching_postseason_stats_pkey
            primary key (person_id, season);
    end if;
end $$;

do $$
begin
    if not exists (
        select 1
        from pg_constraint
        where conname = 'mlb_pitching_postseason_stats_person_id_fkey'
    ) then
        alter table public.mlb_pitching_postseason_stats
            add constraint mlb_pitching_postseason_stats_person_id_fkey
            foreign key (person_id) references public.mlb_players_hr(mlb_player_id);
    end if;
end $$;

create index if not exists idx_mlb_batting_postseason_stats_season
    on public.mlb_batting_postseason_stats (season);

create index if not exists idx_mlb_pitching_postseason_stats_season
    on public.mlb_pitching_postseason_stats (season);

create or replace view public.mlb_batting_season_stats_all as
select *, 'regular'::text as season_phase
from public.mlb_batting_season_stats
union all
select *, 'postseason'::text as season_phase
from public.mlb_batting_postseason_stats;

create or replace view public.mlb_pitching_season_stats_all as
select *, 'regular'::text as season_phase
from public.mlb_pitching_season_stats
union all
select *, 'postseason'::text as season_phase
from public.mlb_pitching_postseason_stats;
