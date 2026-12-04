-- Schéma PostgreSQL : état courant de la flotte, météo et journal des ingestions.
-- Appliqué automatiquement (idempotent) par le pipeline ETL à chaque exécution.

CREATE TABLE IF NOT EXISTS vehicles_current (
    vehicle_id      TEXT PRIMARY KEY,
    vehicle_type    TEXT NOT NULL,
    lat             DOUBLE PRECISION NOT NULL,
    lon             DOUBLE PRECISION NOT NULL,
    battery_pct     DOUBLE PRECISION,
    range_km        DOUBLE PRECISION,
    is_disabled     BOOLEAN NOT NULL,
    is_reserved     BOOLEAN NOT NULL,
    is_available    BOOLEAN NOT NULL,
    battery_level   TEXT,
    last_reported   TIMESTAMPTZ,
    snapshot_ts     TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_vehicles_current_battery ON vehicles_current (battery_pct);

CREATE TABLE IF NOT EXISTS weather_observations (
    id                BIGSERIAL PRIMARY KEY,
    observed_at       TIMESTAMPTZ NOT NULL,
    ingested_at       TIMESTAMPTZ NOT NULL,
    temperature_c     DOUBLE PRECISION,
    humidity_pct      DOUBLE PRECISION,
    precipitation_mm  DOUBLE PRECISION,
    wind_speed_kmh    DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS ingestion_runs (
    id                BIGSERIAL PRIMARY KEY,
    started_at        TIMESTAMPTZ NOT NULL,
    finished_at       TIMESTAMPTZ,
    status            TEXT NOT NULL,
    vehicles_raw      INTEGER,
    vehicles_valid    INTEGER,
    cassandra_status  TEXT,
    message           TEXT
);
