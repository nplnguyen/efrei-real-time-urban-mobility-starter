"""Chargement Cassandra : historisation des snapshots (véhicules + KPI agrégés)."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

import pandas as pd

from data_pipeline.load_postgres import clean_value

SNAPSHOT_COLUMNS = [
    "vehicle_id",
    "snapshot_ts",
    "vehicle_type",
    "lat",
    "lon",
    "battery_pct",
    "range_km",
    "is_disabled",
    "is_reserved",
    "is_available",
    "last_reported",
]

KPI_COLUMNS = [
    "snapshot_date",
    "snapshot_ts",
    "total_vehicles",
    "available_vehicles",
    "avg_battery_pct",
    "critical_vehicles",
    "low_battery_vehicles",
    "disabled_vehicles",
    "reserved_vehicles",
    "avg_range_km",
    "temperature_c",
    "precipitation_mm",
]


def schema_statements(keyspace: str, datacenter: str, replication_factor: int) -> list[str]:
    return [
        (
            f"CREATE KEYSPACE IF NOT EXISTS {keyspace} WITH replication = "
            f"{{'class': 'NetworkTopologyStrategy', '{datacenter}': {replication_factor}}}"
        ),
        (
            f"CREATE TABLE IF NOT EXISTS {keyspace}.vehicle_snapshots ("
            "vehicle_id text, snapshot_ts timestamp, vehicle_type text, lat double, lon double, "
            "battery_pct double, range_km double, is_disabled boolean, is_reserved boolean, "
            "is_available boolean, last_reported timestamp, "
            "PRIMARY KEY ((vehicle_id), snapshot_ts)) "
            "WITH CLUSTERING ORDER BY (snapshot_ts DESC) AND default_time_to_live = 1209600"
        ),
        (
            f"CREATE TABLE IF NOT EXISTS {keyspace}.fleet_kpis_by_day ("
            "snapshot_date date, snapshot_ts timestamp, total_vehicles int, "
            "available_vehicles int, avg_battery_pct double, critical_vehicles int, "
            "low_battery_vehicles int, disabled_vehicles int, reserved_vehicles int, "
            "avg_range_km double, temperature_c double, precipitation_mm double, "
            "PRIMARY KEY ((snapshot_date), snapshot_ts)) "
            "WITH CLUSTERING ORDER BY (snapshot_ts DESC)"
        ),
        (
            f"CREATE TABLE IF NOT EXISTS {keyspace}.consistency_test ("
            "id text PRIMARY KEY, value text, written_at timestamp)"
        ),
    ]


def connect(
    hosts: list[str], port: int, datacenter: str
) -> tuple[Any, Any]:  # pragma: no cover - dépend d'un cluster réel
    from cassandra.cluster import Cluster
    from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy

    cluster = Cluster(
        contact_points=hosts,
        port=port,
        load_balancing_policy=TokenAwarePolicy(DCAwareRoundRobinPolicy(local_dc=datacenter)),
        protocol_version=5,
        connect_timeout=15,
    )
    session = cluster.connect()
    # Petite VM : on laisse aux réplicas le temps de répondre en LOCAL_QUORUM.
    session.default_timeout = 30
    return cluster, session


def ensure_schema(session: Any, keyspace: str, datacenter: str, replication_factor: int) -> None:
    for statement in schema_statements(keyspace, datacenter, replication_factor):
        session.execute(statement)


def _insert_sql(keyspace: str, table: str, columns: list[str]) -> str:
    return (
        f"INSERT INTO {keyspace}.{table} ({', '.join(columns)}) "
        f"VALUES ({', '.join(['?'] * len(columns))})"
    )


def _default_executor(session: Any, statement: Any, parameters: list[tuple[Any, ...]]) -> Any:
    from cassandra.concurrent import execute_concurrent_with_args  # pragma: no cover

    return execute_concurrent_with_args(  # pragma: no cover
        session, statement, parameters, concurrency=8, raise_on_first_error=True
    )


def _consistency_value(name: str) -> Any:
    try:
        from cassandra import ConsistencyLevel
    except ImportError:  # driver absent (tests unitaires)
        return name
    return ConsistencyLevel.name_to_value[name.upper()]


def load_snapshot(
    session: Any,
    keyspace: str,
    df: pd.DataFrame,
    snapshot_ts: datetime,
    kpis: dict[str, Any],
    consistency: str = "LOCAL_QUORUM",
    executor: Callable[[Any, Any, list[tuple[Any, ...]]], Any] | None = None,
) -> int:
    """Écrit un snapshot complet ; renvoie le nombre de lignes véhicule écrites."""
    executor = executor or _default_executor
    level = _consistency_value(consistency)

    vehicle_stmt = session.prepare(_insert_sql(keyspace, "vehicle_snapshots", SNAPSHOT_COLUMNS))
    vehicle_stmt.consistency_level = level
    rows = []
    for record in df.to_dict(orient="records"):
        record["snapshot_ts"] = snapshot_ts
        rows.append(tuple(clean_value(record.get(column)) for column in SNAPSHOT_COLUMNS))
    if rows:
        executor(session, vehicle_stmt, rows)

    kpi_stmt = session.prepare(_insert_sql(keyspace, "fleet_kpis_by_day", KPI_COLUMNS))
    kpi_stmt.consistency_level = level
    session.execute(kpi_stmt, tuple(clean_value(kpis.get(column)) for column in KPI_COLUMNS))
    return len(rows)
