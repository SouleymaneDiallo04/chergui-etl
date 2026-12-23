{# Chaque jour, comparé au climat de sa ville et confronté aux trois critères du Chergui. #}
with weather as (
    select * from {{ ref('stg_daily_weather') }}
),

climatology as (
    select * from {{ ref('int_city_climatology') }}
),

rule as (
    select * from {{ ref('chergui_rule') }}
),

joined as (
    select
        w.*,
        c.tmax_median_c,
        c.tmax_p90_c,
        (w.tmax_c - c.tmax_median_c)::real as tmax_anomaly_c,
        r.min_anomaly_c,
        r.max_rh_min_pct,
        r.wind_from_min_deg,
        r.wind_from_max_deg
    from weather w
    join climatology c
      on c.city_slug = w.city_slug and c.doy = extract(doy from w.day)::int
    cross join rule r
)

select
    city_slug,
    day,
    tmax_c,
    tmin_c,
    precip_mm,
    wind_max_kmh,
    wind_dir_deg,
    rh_min_pct,
    rh_mean_pct,
    tmax_median_c,
    tmax_p90_c,
    tmax_anomaly_c,
    coalesce(tmax_anomaly_c >= min_anomaly_c, false)                              as is_hot_anomaly,
    coalesce(rh_min_pct <= max_rh_min_pct, false)                                  as is_very_dry,
    coalesce(wind_dir_deg between wind_from_min_deg and wind_from_max_deg, false)  as is_continental_wind,
    coalesce(
        tmax_anomaly_c >= min_anomaly_c
        and rh_min_pct <= max_rh_min_pct
        and wind_dir_deg between wind_from_min_deg and wind_from_max_deg,
        false
    )                                                                              as is_chergui,
    source_updated_at
from joined
