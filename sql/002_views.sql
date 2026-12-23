-- Vues d'analyse. CREATE OR REPLACE : rejouable.

-- Climat de référence : médiane de tmax par ville et par mois calendaire, sur tout l'historique chargé.
CREATE OR REPLACE VIEW core.v_city_month_baseline AS
SELECT city_slug,
       extract(month FROM day)::int                                   AS month,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY tmax_c)::real      AS tmax_median_c,
       count(*)                                                       AS n_days
FROM core.daily_weather
WHERE tmax_c IS NOT NULL
GROUP BY city_slug, extract(month FROM day);

-- Jours de Chergui : chaleur anormale pour la ville et la saison, air très sec, vent venu de l'est.
CREATE OR REPLACE VIEW core.v_chergui_days AS
SELECT d.city_slug,
       d.day,
       d.tmax_c,
       d.rh_min_pct,
       d.wind_dir_deg,
       d.wind_max_kmh,
       b.tmax_median_c,
       (d.tmax_c - b.tmax_median_c)::real AS tmax_anomaly_c
FROM core.daily_weather d
JOIN core.v_city_month_baseline b
  ON b.city_slug = d.city_slug AND b.month = extract(month FROM d.day)
CROSS JOIN core.chergui_rule r
WHERE d.tmax_c - b.tmax_median_c >= r.min_anomaly_c
  AND d.rh_min_pct <= r.max_rh_min_pct
  AND d.wind_dir_deg BETWEEN r.wind_from_min_deg AND r.wind_from_max_deg;

-- Épisodes : jours de Chergui consécutifs dans une même ville (méthode « gaps and islands »).
CREATE OR REPLACE VIEW core.v_chergui_episodes AS
WITH numbered AS (
    SELECT c.*,
           c.day - (row_number() OVER (PARTITION BY c.city_slug ORDER BY c.day))::int AS island
    FROM core.v_chergui_days c
)
SELECT n.city_slug,
       ci.name                              AS city,
       min(n.day)                           AS start_day,
       max(n.day)                           AS end_day,
       count(*)                             AS n_days,
       max(n.tmax_c)                        AS peak_tmax_c,
       round(max(n.tmax_anomaly_c)::numeric, 1) AS peak_anomaly_c,
       min(n.rh_min_pct)                    AS driest_rh_pct
FROM numbered n
JOIN core.cities ci USING (city_slug)
GROUP BY n.city_slug, ci.name, n.island;
