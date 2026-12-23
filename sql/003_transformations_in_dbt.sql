-- Les transformations (climat normal, règle, épisodes) sont désormais dans l'entrepôt dbt
-- (dossier warehouse/). Les anciennes vues et la table de règle sont retirées.
DROP VIEW IF EXISTS core.v_chergui_episodes;
DROP VIEW IF EXISTS core.v_chergui_days;
DROP VIEW IF EXISTS core.v_city_month_baseline;
DROP TABLE IF EXISTS core.chergui_rule;
