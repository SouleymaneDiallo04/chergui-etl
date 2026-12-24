{#
  Les trois critères du Chergui, partagés par les observations et les prévisions.
  `r` est l'alias de la seed chergui_rule jointe en CROSS JOIN.
#}
{% macro chergui_criteria(anomaly, rh_min, wind_dir, r='r') -%}
    coalesce({{ anomaly }} >= {{ r }}.min_anomaly_c, false)                                           as is_hot_anomaly,
    coalesce({{ rh_min }} <= {{ r }}.max_rh_min_pct, false)                                           as is_very_dry,
    coalesce({{ wind_dir }} between {{ r }}.wind_from_min_deg and {{ r }}.wind_from_max_deg, false)   as is_continental_wind,
    coalesce(
        {{ anomaly }} >= {{ r }}.min_anomaly_c
        and {{ rh_min }} <= {{ r }}.max_rh_min_pct
        and {{ wind_dir }} between {{ r }}.wind_from_min_deg and {{ r }}.wind_from_max_deg,
        false
    )                                                                                                 as is_chergui
{%- endmacro %}
