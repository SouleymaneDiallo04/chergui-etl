select
    city_slug,
    name        as city_name,
    name_ar     as city_name_ar,
    region,
    lat         as latitude,
    lon         as longitude,
    coastal     as is_coastal
from {{ source('core', 'cities') }}
