{# Clé de substitution stable : md5 des colonnes, séparées pour éviter les collisions ('a','bc' / 'ab','c'). #}
{% macro surrogate_key(columns) -%}
    md5({% for c in columns %}coalesce(cast({{ c }} as text), '∅'){% if not loop.last %} || '|' || {% endif %}{% endfor %})
{%- endmacro %}
