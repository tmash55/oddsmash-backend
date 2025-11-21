alter table if exists public.mlb_pitcher_pitchtype_hand_splits
    add column if not exists in_zone_swings integer,
    add column if not exists out_zone_swings integer,
    add column if not exists in_zone_swing_misses integer,
    add column if not exists out_zone_swing_misses integer,
    add column if not exists xba_diff double precision,
    add column if not exists xslg_diff double precision,
    add column if not exists woba_diff double precision;

alter table if exists public.mlb_batter_pitchtype_hand_splits
    add column if not exists in_zone_swings integer,
    add column if not exists out_zone_swings integer,
    add column if not exists in_zone_swing_misses integer,
    add column if not exists out_zone_swing_misses integer,
    add column if not exists xba_diff double precision,
    add column if not exists xslg_diff double precision,
    add column if not exists woba_diff double precision;
