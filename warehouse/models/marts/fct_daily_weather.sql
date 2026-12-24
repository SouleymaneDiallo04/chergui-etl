{#
  Grain : une ville × un jour. Table reconstruite à chaque passage (52 000 lignes, moins
  d'une seconde) : un modèle incrémental garderait d'anciens verdicts après un changement
  de la règle ou de la période de référence.
#}
select
    {{ surrogate_key(['e.city_slug', 'e.day']) }} as weather_day_key,
    c.city_key,
    to_char(e.day, 'YYYYMMDD')::int               as date_key,
    e.city_slug,
    e.day,
    e.tmax_c,
    e.tmin_c,
    e.precip_mm,
    e.wind_max_kmh,
    e.wind_dir_deg,
    e.rh_min_pct,
    e.rh_mean_pct,
    e.tmax_median_c,
    e.tmax_p90_c,
    e.tmax_anomaly_c,
    e.is_hot_anomaly,
    e.is_very_dry,
    e.is_continental_wind,
    e.is_chergui,
    e.source_updated_at
from {{ ref('int_daily_weather_enriched') }} e
join {{ ref('dim_city') }} c using (city_slug)
