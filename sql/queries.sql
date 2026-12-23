-- Requêtes d'exemple sur les données chargées.

-- 1. Les épisodes de Chergui les plus marqués (écart à la normale de la ville pour le mois).
SELECT city, start_day, end_day, n_days, peak_tmax_c, peak_anomaly_c, driest_rh_pct
FROM core.v_chergui_episodes
ORDER BY peak_anomaly_c DESC, n_days DESC
LIMIT 10;

-- 2. Jours de Chergui par année : villes côtières contre villes de l'intérieur.
SELECT extract(year FROM d.day)::int                     AS annee,
       count(*) FILTER (WHERE c.coastal)                 AS jours_cotes,
       count(*) FILTER (WHERE NOT c.coastal)             AS jours_interieur
FROM core.v_chergui_days d
JOIN core.cities c USING (city_slug)
GROUP BY 1
ORDER BY 1;

-- 3. Saisonnalité : à quels mois le Chergui frappe-t-il ?
SELECT (ARRAY['janvier','février','mars','avril','mai','juin','juillet','août',
               'septembre','octobre','novembre','décembre'])[m] AS mois,
       coalesce(n, 0) AS jours
FROM generate_series(1, 12) AS m
LEFT JOIN (
    SELECT extract(month FROM day)::int AS m, count(*) AS n
    FROM core.v_chergui_days GROUP BY 1
) s USING (m)
ORDER BY m;

-- 4. Les dix journées les plus chaudes de l'historique, toutes villes confondues.
SELECT c.name AS ville, w.day, w.tmax_c, w.rh_min_pct, w.wind_dir_deg
FROM core.daily_weather w
JOIN core.cities c USING (city_slug)
ORDER BY w.tmax_c DESC NULLS LAST
LIMIT 10;
