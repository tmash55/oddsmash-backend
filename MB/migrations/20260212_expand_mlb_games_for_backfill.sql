alter table public.mlb_games
    add column if not exists game_guid text,
    add column if not exists source_link text,
    add column if not exists season integer,
    add column if not exists official_date date,
    add column if not exists schedule_date date,
    add column if not exists odds_game_id text,
    add column if not exists is_tie boolean,
    add column if not exists public_facing boolean,
    add column if not exists gameday_type text,
    add column if not exists tiebreaker text,
    add column if not exists calendar_event_id text,
    add column if not exists season_display text,
    add column if not exists day_night text,
    add column if not exists description text,
    add column if not exists scheduled_innings integer,
    add column if not exists reverse_home_away_status boolean,
    add column if not exists inning_break_length integer,
    add column if not exists games_in_series integer,
    add column if not exists series_game_number integer,
    add column if not exists series_description text,
    add column if not exists record_source text,
    add column if not exists if_necessary text,
    add column if not exists if_necessary_description text,
    add column if not exists status_abstract_game_state text,
    add column if not exists status_coded_game_state text,
    add column if not exists status_detailed_state text,
    add column if not exists status_code text,
    add column if not exists status_start_time_tbd boolean,
    add column if not exists status_reason text,
    add column if not exists home_is_winner boolean,
    add column if not exists away_is_winner boolean,
    add column if not exists home_probable_pitcher_id integer,
    add column if not exists away_probable_pitcher_id integer,
    add column if not exists home_probable_pitcher_link text,
    add column if not exists away_probable_pitcher_link text,
    add column if not exists home_split_squad boolean,
    add column if not exists away_split_squad boolean,
    add column if not exists home_series_number integer,
    add column if not exists away_series_number integer,
    add column if not exists winning_pitcher_id integer,
    add column if not exists losing_pitcher_id integer,
    add column if not exists save_pitcher_id integer,
    add column if not exists venue_link text,
    add column if not exists venue_active boolean,
    add column if not exists venue_season integer,
    add column if not exists reschedule_date timestamp with time zone,
    add column if not exists reschedule_game_date date,
    add column if not exists rescheduled_from timestamp with time zone,
    add column if not exists rescheduled_from_date date,
    add column if not exists resume_date timestamp with time zone,
    add column if not exists resume_game_date date,
    add column if not exists resumed_from timestamp with time zone,
    add column if not exists resumed_from_date date,
    add column if not exists created_at timestamp with time zone not null default now(),
    add column if not exists updated_at timestamp with time zone not null default now();

do $$
begin
    if not exists (
        select 1
        from pg_constraint
        where conname = 'mlb_games_venue_id_mlb_venues_fkey'
    ) then
        alter table public.mlb_games
            add constraint mlb_games_venue_id_mlb_venues_fkey
            foreign key (venue_id) references public.mlb_venues(venue_id);
    end if;
end $$;

create index if not exists idx_mlb_games_official_date on public.mlb_games (official_date);
create index if not exists idx_mlb_games_schedule_date on public.mlb_games (schedule_date);
create index if not exists idx_mlb_games_game_datetime on public.mlb_games (game_datetime);
create index if not exists idx_mlb_games_status_code on public.mlb_games (status_code);
create index if not exists idx_mlb_games_venue_id on public.mlb_games (venue_id);
create index if not exists idx_mlb_games_season on public.mlb_games (season);
create index if not exists idx_mlb_games_odds_game_id on public.mlb_games (odds_game_id);
