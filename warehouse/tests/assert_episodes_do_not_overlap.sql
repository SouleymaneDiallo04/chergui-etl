-- Deux épisodes d'une même ville ne se chevauchent pas et ne se touchent pas.
select a.city_slug, a.start_day, a.end_day, b.start_day as next_start
from {{ ref('fct_chergui_episodes') }} a
join {{ ref('fct_chergui_episodes') }} b
  on a.city_slug = b.city_slug and b.start_day > a.start_day
where b.start_day <= a.end_day + 1
