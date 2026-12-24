{# Test générique : la colonne reste dans [min_value, max_value] ; les NULL sont acceptés. #}
{% test value_between(model, column_name, min_value, max_value) %}
select {{ column_name }} as valeur_hors_bornes
from {{ model }}
where {{ column_name }} is not null
  and ({{ column_name }} < {{ min_value }} or {{ column_name }} > {{ max_value }})
{% endtest %}
