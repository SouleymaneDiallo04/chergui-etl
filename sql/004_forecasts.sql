-- Prévisions numériques du jour (Open-Meteo) et probabilités du modèle, gardées pour être
-- vérifiées plus tard contre les observations ERA5.
CREATE SCHEMA IF NOT EXISTS forecast;

CREATE TABLE IF NOT EXISTS forecast.daily_forecasts (
    issued_on     date NOT NULL,
    city_slug     text NOT NULL REFERENCES core.cities (city_slug),
    day           date NOT NULL,
    lead_days     integer GENERATED ALWAYS AS (day - issued_on) STORED,
    tmax_c        real,
    tmin_c        real,
    precip_mm     real,
    wind_max_kmh  real,
    wind_dir_deg  real,
    rh_min_pct    real,
    rh_mean_pct   real,
    fetched_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (issued_on, city_slug, day)
);

CREATE TABLE IF NOT EXISTS forecast.ml_predictions (
    issued_on      date NOT NULL,
    city_slug      text NOT NULL REFERENCES core.cities (city_slug),
    horizon        integer NOT NULL CHECK (horizon BETWEEN 1 AND 7),
    target_day     date NOT NULL,
    probability    real NOT NULL CHECK (probability BETWEEN 0 AND 1),
    threshold      real NOT NULL,
    alert          boolean NOT NULL,
    model_version  text NOT NULL,
    features       jsonb NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (issued_on, city_slug, horizon)
);

CREATE TABLE IF NOT EXISTS ops.drift_reports (
    report_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at     timestamptz NOT NULL DEFAULT now(),
    window_start   date NOT NULL,
    window_end     date NOT NULL,
    n_live_rows    integer NOT NULL,
    max_psi        real NOT NULL,
    drifted        text[] NOT NULL,
    psi            jsonb NOT NULL
);
