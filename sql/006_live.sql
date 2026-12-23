-- Flux temps réel (Kafka) : observations courantes toutes les 15 minutes et alertes émises.
CREATE TABLE IF NOT EXISTS ops.live_observations (
    city_slug       text NOT NULL REFERENCES core.cities (city_slug),
    observed_at     timestamp NOT NULL,           -- heure locale du Maroc, telle que donnée par l'API
    temperature_c   real NOT NULL,
    rh_pct          real NOT NULL,
    wind_kmh        real,
    wind_dir_deg    real,
    anomaly_c       real,                         -- écart à la médiane des tmax du jour de l'année
    chergui_signal  boolean NOT NULL,
    received_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (city_slug, observed_at)
);

CREATE TABLE IF NOT EXISTS ops.live_alerts (
    alert_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    city_slug    text NOT NULL REFERENCES core.cities (city_slug),
    observed_at  timestamp NOT NULL,
    message      text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (city_slug, observed_at)
);
