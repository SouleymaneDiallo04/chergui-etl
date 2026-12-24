{#
  Climat « normal » de chaque ville pour chaque jour de l'année : médiane et 90e centile
  de tmax sur une fenêtre glissante de ±N jours, calculés sur une période de référence fixe.
  La fenêtre glissante évite le saut d'un mois à l'autre qu'aurait une médiane mensuelle.
#}
{% set w = var('climatology_window_days') %}

with reference as (
    select city_slug, extract(doy from day)::int as doy, tmax_c
    from {{ ref('stg_daily_weather') }}
    where day between '{{ var("climatology_start") }}'::date and '{{ var("climatology_end") }}'::date
      and tmax_c is not null
),

days_of_year as (
    select generate_series(1, 366) as doy
),

windowed as (
    select r.city_slug, d.doy, r.tmax_c
    from days_of_year d
    join reference r
      -- distance circulaire : le 2 janvier est voisin du 30 décembre
      on least(abs(r.doy - d.doy), 366 - abs(r.doy - d.doy)) <= {{ w }}
)

select
    city_slug,
    doy,
    percentile_cont(0.5) within group (order by tmax_c)::real as tmax_median_c,
    percentile_cont(0.9) within group (order by tmax_c)::real as tmax_p90_c,
    count(*)                                                  as n_reference_days
from windowed
group by city_slug, doy
