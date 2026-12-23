-- Chaque événement documenté doit être reconnu comme jour de Chergui.
select k.city_slug, k.day, k.reference
from {{ ref('known_chergui_events') }} k
left join {{ ref('fct_daily_weather') }} f
  on f.city_slug = k.city_slug and f.day = k.day
where not coalesce(f.is_chergui, false)
