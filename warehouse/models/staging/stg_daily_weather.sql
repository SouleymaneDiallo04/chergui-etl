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
    updated_at as source_updated_at
from {{ source('core', 'daily_weather') }}
