{# Un épisode = des jours de Chergui consécutifs dans une même ville (« gaps and islands »). #}
with chergui_days as (
    select *,
           day - (row_number() over (partition by city_slug order by day))::int as island
    from {{ ref('fct_daily_weather') }}
    where is_chergui
)

select
    {{ surrogate_key(['city_slug', 'min(day)']) }}   as episode_key,
    city_key,
    city_slug,
    to_char(min(day), 'YYYYMMDD')::int               as start_date_key,
    min(day)                                         as start_day,
    max(day)                                         as end_day,
    count(*)::int                                    as n_days,
    max(tmax_c)                                      as peak_tmax_c,
    round(max(tmax_anomaly_c)::numeric, 1)           as peak_anomaly_c,
    min(rh_min_pct)                                  as driest_rh_pct,
    round(avg(wind_max_kmh)::numeric, 1)             as mean_wind_max_kmh
from chergui_days
group by city_key, city_slug, island
