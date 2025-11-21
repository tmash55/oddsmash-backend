-- Expand MLB pitch-type summary tables with additional Savant metrics.

alter table if exists public.mlb_pitcher_pitchtype_summary
    add column if not exists obp double precision,
    add column if not exists iso double precision,
    add column if not exists babip double precision,
    add column if not exists xba double precision,
    add column if not exists xslg double precision,
    add column if not exists xwoba double precision,
    add column if not exists launch_angle_avg double precision,
    add column if not exists exit_velocity_avg double precision,
    add column if not exists sweet_spot_percent double precision,
    add column if not exists barrel_batted_rate double precision,
    add column if not exists total_pitches integer;

alter table if exists public.mlb_batter_pitchtype_summary
    add column if not exists obp double precision,
    add column if not exists iso double precision,
    add column if not exists babip double precision,
    add column if not exists xba double precision,
    add column if not exists xslg double precision,
    add column if not exists xwoba double precision,
    add column if not exists launch_angle_avg double precision,
    add column if not exists exit_velocity_avg double precision,
    add column if not exists sweet_spot_percent double precision,
    add column if not exists barrel_batted_rate double precision,
    add column if not exists total_pitches integer;
