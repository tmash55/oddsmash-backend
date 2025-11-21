create or replace function public.rpc_mlb_pitch_type_matchup_overlap(
    p_batter_id integer,
    p_pitcher_id integer,
    p_season_year integer default null
)
returns table (
    season_year integer,
    pitcher_hand text,
    batter_effective_hand text,
    pitch_type text,
    pitcher_pitch_percent double precision,
    batter_pitch_percent double precision,
    overlap_weight double precision,
    pitcher_woba double precision,
    batter_woba double precision,
    pitcher_xwoba double precision,
    batter_xwoba double precision,
    pitcher_hard_hit_percent double precision,
    batter_hard_hit_percent double precision,
    pitcher_barrel_percent double precision,
    batter_barrel_percent double precision,
    matchup_edge_score double precision
)
language sql
stable
as $$
with batter_info as (
    select
        p.mlb_player_id as batter_id,
        upper(coalesce(nullif(p.bat_hand, ''), 'R')) as batter_hand
    from public.mlb_players_hr p
    where p.mlb_player_id = p_batter_id
),
pitcher_info as (
    select
        p.mlb_player_id as pitcher_id,
        upper(coalesce(nullif(p.throw_hand, ''), 'R')) as pitcher_hand
    from public.mlb_players_hr p
    where p.mlb_player_id = p_pitcher_id
),
hands as (
    select
        case
            when b.batter_hand = 'S' and p.pitcher_hand = 'R' then 'L'
            when b.batter_hand = 'S' and p.pitcher_hand = 'L' then 'R'
            when b.batter_hand in ('L', 'R') then b.batter_hand
            else 'R'
        end as batter_effective_hand,
        p.pitcher_hand
    from batter_info b
    cross join pitcher_info p
),
resolved_season as (
    select
        coalesce(
            p_season_year,
            (
                select max(s.season_year)
                from (
                    select season_year
                    from public.mlb_batter_pitchtype_hand_splits
                    where player_id = p_batter_id
                    intersect
                    select season_year
                    from public.mlb_pitcher_pitchtype_hand_splits
                    where player_id = p_pitcher_id
                ) s
            )
        ) as season_year
),
batter as (
    select
        b.pitch_type,
        b.pitch_percent,
        b.woba,
        b.xwoba,
        b.hard_hit_percent,
        b.barrel_percent
    from public.mlb_batter_pitchtype_hand_splits b
    cross join resolved_season rs
    cross join hands h
    where b.player_id = p_batter_id
      and b.season_year = rs.season_year
      and b.opponent_hand = h.pitcher_hand
),
pitcher as (
    select
        p.pitch_type,
        p.pitch_percent,
        p.woba,
        p.xwoba,
        p.hard_hit_percent,
        p.barrel_percent
    from public.mlb_pitcher_pitchtype_hand_splits p
    cross join resolved_season rs
    cross join hands h
    where p.player_id = p_pitcher_id
      and p.season_year = rs.season_year
      and p.opponent_hand = h.batter_effective_hand
)
select
    rs.season_year,
    h.pitcher_hand,
    h.batter_effective_hand,
    p.pitch_type,
    p.pitch_percent as pitcher_pitch_percent,
    b.pitch_percent as batter_pitch_percent,
    coalesce(p.pitch_percent, 0) * coalesce(b.pitch_percent, 0) / 100.0 as overlap_weight,
    p.woba as pitcher_woba,
    b.woba as batter_woba,
    p.xwoba as pitcher_xwoba,
    b.xwoba as batter_xwoba,
    p.hard_hit_percent as pitcher_hard_hit_percent,
    b.hard_hit_percent as batter_hard_hit_percent,
    p.barrel_percent as pitcher_barrel_percent,
    b.barrel_percent as batter_barrel_percent,
    (coalesce(b.woba, 0) - coalesce(p.woba, 0)) * coalesce(p.pitch_percent, 0) / 100.0 as matchup_edge_score
from pitcher p
join batter b on b.pitch_type = p.pitch_type
cross join resolved_season rs
cross join hands h
order by overlap_weight desc, p.pitch_type;
$$;

