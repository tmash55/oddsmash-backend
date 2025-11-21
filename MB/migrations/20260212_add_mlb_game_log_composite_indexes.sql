create index if not exists idx_mlb_batting_game_logs_player_date_desc
    on public.mlb_batting_game_logs (player_id, official_date desc);

create index if not exists idx_mlb_batting_game_logs_team_date_desc
    on public.mlb_batting_game_logs (team_id, official_date desc);

create index if not exists idx_mlb_batting_game_logs_season_type_date_desc
    on public.mlb_batting_game_logs (season, game_type, official_date desc);

create index if not exists idx_mlb_pitching_game_logs_player_date_desc
    on public.mlb_pitching_game_logs (player_id, official_date desc);

create index if not exists idx_mlb_pitching_game_logs_team_date_desc
    on public.mlb_pitching_game_logs (team_id, official_date desc);

create index if not exists idx_mlb_pitching_game_logs_season_type_date_desc
    on public.mlb_pitching_game_logs (season, game_type, official_date desc);
