{# Jours de Chergui par ville et par mois, mois sans Chergui compris : la base du tableau de bord. #}
select
    f.city_slug,
    c.city_name,
    c.exposure,
    d.year,
    d.month,
    d.month_name,
    count(*)                                   as n_days_measured,
    count(*) filter (where f.is_chergui)       as n_chergui_days,
    max(f.tmax_c)                              as max_tmax_c,
    round(max(f.tmax_anomaly_c)::numeric, 1)   as max_anomaly_c
from {{ ref('fct_daily_weather') }} f
join {{ ref('dim_city') }} c using (city_key)
join {{ ref('dim_date') }} d using (date_key)
group by f.city_slug, c.city_name, c.exposure, d.year, d.month, d.month_name
