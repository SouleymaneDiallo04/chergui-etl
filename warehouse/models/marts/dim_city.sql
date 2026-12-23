select
    {{ surrogate_key(['city_slug']) }} as city_key,
    city_slug,
    city_name,
    city_name_ar,
    region,
    latitude,
    longitude,
    is_coastal,
    case when is_coastal then 'côte' else 'intérieur' end as exposure
from {{ ref('stg_cities') }}
