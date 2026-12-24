{# Chaque jour observé, comparé au climat de sa ville et confronté aux trois critères du Chergui. #}
with w as (
    select w.*, (w.tmax_c - c.tmax_median_c)::real as tmax_anomaly_c, c.tmax_median_c, c.tmax_p90_c
    from {{ ref('stg_daily_weather') }} w
    join {{ ref('int_city_climatology') }} c
      on c.city_slug = w.city_slug and c.doy = extract(doy from w.day)::int
)

select
    w.city_slug,
    w.day,
    w.tmax_c,
    w.tmin_c,
    w.precip_mm,
    w.wind_max_kmh,
    w.wind_dir_deg,
    w.rh_min_pct,
    w.rh_mean_pct,
    w.tmax_median_c,
    w.tmax_p90_c,
    w.tmax_anomaly_c,
    {{ chergui_criteria('w.tmax_anomaly_c', 'w.rh_min_pct', 'w.wind_dir_deg') }},
    w.source_updated_at
from w
cross join {{ ref('chergui_rule') }} r
