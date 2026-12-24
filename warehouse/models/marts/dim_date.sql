{# Calendrier continu : de la première mesure jusqu'à 16 jours après aujourd'hui (horizon des prévisions). #}
with bounds as (
    select min(day) as first_day from {{ ref('stg_daily_weather') }}
),

days as (
    select generate_series(first_day, current_date + 16, interval '1 day')::date as day
    from bounds
)

select
    to_char(day, 'YYYYMMDD')::int                      as date_key,
    day,
    extract(year from day)::int                        as year,
    extract(month from day)::int                       as month,
    (array['janvier','février','mars','avril','mai','juin','juillet',
           'août','septembre','octobre','novembre','décembre'])[extract(month from day)::int] as month_name,
    extract(doy from day)::int                         as day_of_year,
    extract(isodow from day)::int                      as iso_day_of_week,
    case
        when extract(month from day) in (12, 1, 2) then 'hiver'
        when extract(month from day) in (3, 4, 5)  then 'printemps'
        when extract(month from day) in (6, 7, 8)  then 'été'
        else 'automne'
    end                                                as season
from days
