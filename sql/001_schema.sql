-- Schéma de chergui-etl. Rejouable : chaque objet n'est créé que s'il n'existe pas.

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS ops;

-- Réponses de l'API telles que reçues. Une même réponse (même empreinte) n'est stockée qu'une fois.
CREATE TABLE IF NOT EXISTS raw.weather_responses (
    response_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    city_slug       text        NOT NULL,
    request_start   date        NOT NULL,
    request_end     date        NOT NULL,
    url             text        NOT NULL,
    payload         jsonb       NOT NULL,
    payload_sha256  char(64)    NOT NULL UNIQUE,
    first_fetched_at timestamptz NOT NULL,
    last_fetched_at  timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS core.cities (
    city_slug  text PRIMARY KEY,
    name       text    NOT NULL,
    name_ar    text    NOT NULL,
    region     text    NOT NULL,
    lat        numeric(7,4) NOT NULL CHECK (lat BETWEEN 20 AND 37),
    lon        numeric(7,4) NOT NULL CHECK (lon BETWEEN -18 AND 0),
    coastal    boolean NOT NULL
);

-- Une ligne par ville et par jour : la clé (city_slug, day) rend le chargement idempotent.
CREATE TABLE IF NOT EXISTS core.daily_weather (
    city_slug     text NOT NULL REFERENCES core.cities (city_slug),
    day           date NOT NULL,
    tmax_c        real CHECK (tmax_c BETWEEN -25 AND 55),
    tmin_c        real CHECK (tmin_c BETWEEN -30 AND 45),
    precip_mm     real CHECK (precip_mm >= 0),
    wind_max_kmh  real CHECK (wind_max_kmh >= 0),
    wind_dir_deg  real CHECK (wind_dir_deg >= 0 AND wind_dir_deg < 360),
    rh_min_pct    real CHECK (rh_min_pct BETWEEN 0 AND 100),
    rh_mean_pct   real CHECK (rh_mean_pct BETWEEN 0 AND 100),
    response_id   bigint NOT NULL REFERENCES raw.weather_responses (response_id),
    loaded_at     timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (city_slug, day),
    CHECK (tmin_c IS NULL OR tmax_c IS NULL OR tmin_c <= tmax_c)
);

-- Journal des exécutions : ce qui a été lu, inséré, mis à jour, laissé tel quel.
CREATE TABLE IF NOT EXISTS ops.etl_runs (
    run_id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    started_at      timestamptz NOT NULL DEFAULT now(),
    finished_at     timestamptz,
    status          text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'success', 'failed')),
    cities          text[] NOT NULL,
    window_start    date,
    window_end      date,
    api_calls       integer NOT NULL DEFAULT 0,
    rows_received   integer NOT NULL DEFAULT 0,
    rows_inserted   integer NOT NULL DEFAULT 0,
    rows_updated    integer NOT NULL DEFAULT 0,
    rows_unchanged  integer NOT NULL DEFAULT 0,
    quality_notes   text,
    error           text
);

-- Seuils de la détection du Chergui, modifiables sans toucher aux vues.
CREATE TABLE IF NOT EXISTS core.chergui_rule (
    id                    boolean PRIMARY KEY DEFAULT true CHECK (id),
    min_anomaly_c         real NOT NULL DEFAULT 8,    -- tmax au moins 8 °C au-dessus de la médiane du mois pour la ville
    max_rh_min_pct        real NOT NULL DEFAULT 20,   -- air très sec
    wind_from_min_deg     real NOT NULL DEFAULT 0,    -- vent venu du secteur est : nord-est à sud
    wind_from_max_deg     real NOT NULL DEFAULT 180
);
INSERT INTO core.chergui_rule DEFAULT VALUES ON CONFLICT (id) DO NOTHING;
