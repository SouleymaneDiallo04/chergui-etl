-- Rôle en lecture seule pour le tableau de bord public. À lancer une fois, avec le rôle propriétaire :
--   psql "$DATABASE_URL" -v reader_password="'un-mot-de-passe-long'" -f scripts/create_readonly_role.sql
-- dbt recrée les tables à chaque passage : les privilèges par défaut les couvrent automatiquement.
SELECT format('CREATE ROLE chergui_reader LOGIN PASSWORD %s', :reader_password)
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'chergui_reader') \gexec

GRANT USAGE ON SCHEMA marts, ops, reference TO chergui_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA marts, ops, reference TO chergui_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA marts GRANT SELECT ON TABLES TO chergui_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA ops GRANT SELECT ON TABLES TO chergui_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA reference GRANT SELECT ON TABLES TO chergui_reader;
