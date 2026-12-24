select city_slug, day, tmin_c, tmax_c
from {{ ref('fct_daily_weather') }}
where tmin_c > tmax_c
