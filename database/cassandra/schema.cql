-- Schéma Cassandra : historisation des snapshots.
-- Le pipeline ETL applique ce schéma (IF NOT EXISTS) au démarrage.
-- RF = 3 sur le datacenter "dc1" : chaque ligne est répliquée sur les 3 nœuds du StatefulSet.

CREATE KEYSPACE IF NOT EXISTS mobility
  WITH replication = {'class': 'NetworkTopologyStrategy', 'dc1': 3};

-- Historique par véhicule : partition = un véhicule, lignes triées du plus récent au plus ancien.
-- Requête cible : "historique de la batterie du véhicule X". TTL 14 jours pour borner le volume.
CREATE TABLE IF NOT EXISTS mobility.vehicle_snapshots (
    vehicle_id     text,
    snapshot_ts    timestamp,
    vehicle_type   text,
    lat            double,
    lon            double,
    battery_pct    double,
    range_km       double,
    is_disabled    boolean,
    is_reserved    boolean,
    is_available   boolean,
    last_reported  timestamp,
    PRIMARY KEY ((vehicle_id), snapshot_ts)
) WITH CLUSTERING ORDER BY (snapshot_ts DESC)
  AND default_time_to_live = 1209600;

-- KPI agrégés de chaque snapshot : partition = un jour (≈ 288 lignes/jour à 5 min d'intervalle).
-- Requête cible : "évolution de la batterie moyenne / des véhicules critiques sur les N dernières heures".
CREATE TABLE IF NOT EXISTS mobility.fleet_kpis_by_day (
    snapshot_date         date,
    snapshot_ts           timestamp,
    total_vehicles        int,
    available_vehicles    int,
    avg_battery_pct       double,
    critical_vehicles     int,
    low_battery_vehicles  int,
    disabled_vehicles     int,
    reserved_vehicles     int,
    avg_range_km          double,
    temperature_c         double,
    precipitation_mm      double,
    PRIMARY KEY ((snapshot_date), snapshot_ts)
) WITH CLUSTERING ORDER BY (snapshot_ts DESC);

-- Table dédiée aux tests de cohérence ONE / QUORUM / ALL (scripts/cassandra-scenarios.sh).
CREATE TABLE IF NOT EXISTS mobility.consistency_test (
    id          text PRIMARY KEY,
    value       text,
    written_at  timestamp
);
