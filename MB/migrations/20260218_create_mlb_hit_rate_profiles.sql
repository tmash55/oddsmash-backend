create table if not exists public.mlb_hit_rate_profiles (
    id uuid primary key default gen_random_uuid(),
    player_id integer not null,
    team_id integer,
    market text not null,
    line numeric,
    opponent_team_id integer,
    game_id integer,
    game_date date,
    last_5_pct numeric,
    last_10_pct numeric,
    last_20_pct numeric,
    season_pct numeric,
    season_2024_pct numeric,
    season_2025_pct numeric,
    h2h_pct numeric,
    hit_streak integer,
    last_5_avg numeric,
    last_10_avg numeric,
    last_20_avg numeric,
    season_avg numeric,
    season_2024_avg numeric,
    season_2025_avg numeric,
    h2h_avg numeric,
    h2h_games integer default 0,
    sample_size_l5 integer,
    sample_size_l10 integer,
    sample_size_l20 integer,
    sample_size_season integer,
    sample_size_2024 integer,
    sample_size_2025 integer,
    rolling_window_mode text default 'cross_season_regular',
    spread numeric,
    total numeric,
    spread_clv numeric,
    total_clv numeric,
    injury_status text,
    injury_notes text,
    team_name text,
    team_abbr text,
    opponent_team_name text,
    opponent_team_abbr text,
    position text,
    jersey_number integer,
    game_logs jsonb,
    home_away text,
    national_broadcast text,
    is_primetime boolean default false,
    is_back_to_back boolean default false,
    odds_selection_id text,
    sel_key text,
    event_id text,
    over_price text,
    under_price text,
    over_price_decimal numeric,
    under_price_decimal numeric,
    line_quality text,
    book_count integer default 0,
    source_book text,
    has_live_odds boolean default false,
    over_sgp text,
    under_sgp text,
    player_name text,
    player_depth_chart_pos text,
    primary_color text,
    secondary_color text,
    accent_color text,
    home_team_name text,
    away_team_name text,
    game_status text,
    dvp_rank integer,
    dvp_label text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create unique index if not exists uniq_mlb_hit_rate_profiles_player_market_game
    on public.mlb_hit_rate_profiles (player_id, market, game_id);

create index if not exists idx_mlb_hit_rate_profiles_player_market
    on public.mlb_hit_rate_profiles (player_id, market);

create index if not exists idx_mlb_hit_rate_profiles_game
    on public.mlb_hit_rate_profiles (game_id);

create index if not exists idx_mlb_hit_rate_profiles_market
    on public.mlb_hit_rate_profiles (market);

create index if not exists idx_mlb_hit_rate_profiles_game_date
    on public.mlb_hit_rate_profiles (game_date);

create index if not exists idx_mlb_hit_rate_profiles_event_id
    on public.mlb_hit_rate_profiles (event_id)
    where event_id is not null;

create index if not exists idx_mlb_hit_rate_profiles_odds_selection_id
    on public.mlb_hit_rate_profiles (odds_selection_id)
    where odds_selection_id is not null;

create index if not exists idx_mlb_hit_rate_profiles_sel_key
    on public.mlb_hit_rate_profiles (sel_key)
    where sel_key is not null;

create index if not exists idx_mlb_hit_rate_profiles_event_sel
    on public.mlb_hit_rate_profiles (event_id, sel_key)
    where event_id is not null and sel_key is not null;

create index if not exists idx_mlb_hit_rate_profiles_line_quality
    on public.mlb_hit_rate_profiles (line_quality)
    where line_quality is not null;

create index if not exists idx_mlb_hit_rate_profiles_book_count
    on public.mlb_hit_rate_profiles (book_count)
    where book_count > 0;

create index if not exists idx_mlb_hit_rate_profiles_last_5_pct
    on public.mlb_hit_rate_profiles (game_date, market, last_5_pct desc nulls last);

create index if not exists idx_mlb_hit_rate_profiles_last_20_pct
    on public.mlb_hit_rate_profiles (game_date, market, last_20_pct desc nulls last);

create index if not exists idx_mlb_hit_rate_profiles_season_2024_pct
    on public.mlb_hit_rate_profiles (season_2024_pct desc nulls last)
    where season_2024_pct is not null;

create index if not exists idx_mlb_hit_rate_profiles_season_2025_pct
    on public.mlb_hit_rate_profiles (season_2025_pct desc nulls last)
    where season_2025_pct is not null;
