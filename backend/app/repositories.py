"""Accès aux données : PostgreSQL (état courant) et Cassandra (historique)."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

import pandas as pd

from core import rules

logger = logging.getLogger(__name__)


class DataUnavailableError(RuntimeError):
    """La source de données ne répond pas."""


VEHICLES_SQL = (
    "SELECT vehicle_id, vehicle_type, lat, lon, battery_pct, range_km, is_disabled, "
    "is_reserved, is_available, battery_level, last_reported FROM vehicles_current"
)
VEHICLE_SQL = VEHICLES_SQL + " WHERE vehicle_id = %s"
LAST_RUN_SQL = (
    "SELECT started_at, finished_at, status, vehicles_raw, vehicles_valid, cassandra_status "
    "FROM ingestion_runs WHERE status IN ('success', 'partial') "
    "ORDER BY started_at DESC LIMIT 1"
)
WEATHER_SQL = (
    "SELECT observed_at, ingested_at, temperature_c, humidity_pct, precipitation_mm, "
    "wind_speed_kmh FROM weather_observations ORDER BY ingested_at DESC LIMIT 1"
)


def _postgres_factory(dsn: str) -> Callable[[], Any]:  # pragma: no cover - serveur réel
    def factory() -> Any:
        import psycopg

        return psycopg.connect(dsn, connect_timeout=3)

    return factory


class PostgresRepository:
    def __init__(self, dsn: str = "", connection_factory: Callable[[], Any] | None = None):
        self._factory = connection_factory or _postgres_factory(dsn)

    def _query(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        try:
            conn = self._factory()
        except Exception as exc:  # noqa: BLE001
            raise DataUnavailableError(f"PostgreSQL injoignable : {exc}") from exc
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                columns = [col[0] for col in cur.description]
                return [dict(zip(columns, row)) for row in cur.fetchall()]
        except Exception as exc:  # noqa: BLE001
            if type(exc).__name__ == "UndefinedTable":
                # Aucune ingestion n'a encore créé le schéma : pas de données.
                return []
            raise DataUnavailableError(f"Erreur PostgreSQL : {exc}") from exc
        finally:
            conn.close()

    def fetch_vehicles(self) -> pd.DataFrame:
        rows = self._query(VEHICLES_SQL)
        if not rows:
            return rules.empty_vehicles_frame()
        return pd.DataFrame(rows, columns=rules.VEHICLE_COLUMNS)

    def fetch_vehicle(self, vehicle_id: str) -> dict[str, Any] | None:
        rows = self._query(VEHICLE_SQL, (vehicle_id,))
        return rows[0] if rows else None

    def last_ingestion(self) -> dict[str, Any] | None:
        rows = self._query(LAST_RUN_SQL)
        return rows[0] if rows else None

    def latest_weather(self) -> dict[str, Any] | None:
        rows = self._query(WEATHER_SQL)
        return rows[0] if rows else None

    def ping(self) -> bool:
        try:
            self._query("SELECT 1")
            return True
        except DataUnavailableError:
            return False


def _cassandra_factory(
    hosts: list[str], port: int, datacenter: str
) -> Callable[[], Any]:  # pragma: no cover - cluster réel
    def factory() -> Any:
        from cassandra.cluster import Cluster
        from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy

        cluster = Cluster(
            contact_points=hosts,
            port=port,
            load_balancing_policy=TokenAwarePolicy(DCAwareRoundRobinPolicy(local_dc=datacenter)),
            protocol_version=5,
            connect_timeout=5,
        )
        return cluster.connect()

    return factory


class CassandraHistoryRepository:
    """Lecture des KPI historisés (table ``fleet_kpis_by_day``)."""

    def __init__(
        self,
        keyspace: str = "mobility",
        session_factory: Callable[[], Any] | None = None,
        hosts: list[str] | None = None,
        port: int = 9042,
        datacenter: str = "dc1",
        consistency: str = "LOCAL_ONE",
    ):
        self._keyspace = keyspace
        self._factory = session_factory or _cassandra_factory(hosts or ["localhost"], port, datacenter)
        self._consistency = consistency
        self._session: Any = None

    def _get_session(self) -> Any:
        if self._session is None:
            try:
                self._session = self._factory()
            except Exception as exc:  # noqa: BLE001
                raise DataUnavailableError(f"Cassandra injoignable : {exc}") from exc
        return self._session

    def _execute(self, query: str, params: tuple[Any, ...] = ()) -> list[Any]:
        session = self._get_session()
        try:
            statement = _simple_statement(query, self._consistency)
            return list(session.execute(statement, params))
        except Exception as exc:  # noqa: BLE001
            self._session = None  # forcer une reconnexion au prochain appel
            raise DataUnavailableError(f"Erreur Cassandra : {exc}") from exc

    def fetch_kpi_history(
        self, hours: int, now: datetime | None = None
    ) -> list[dict[str, Any]]:
        now = now or datetime.now(timezone.utc)
        since = now - timedelta(hours=hours)
        query = (
            f"SELECT * FROM {self._keyspace}.fleet_kpis_by_day "
            "WHERE snapshot_date = %s AND snapshot_ts >= %s"
        )
        items: list[dict[str, Any]] = []
        for day in _days_between(since.date(), now.date()):
            for row in self._execute(query, (day, since)):
                items.append(_row_to_dict(row))
        items.sort(key=lambda item: item["snapshot_ts"])
        return items

    def ping(self) -> bool:
        try:
            self._execute("SELECT release_version FROM system.local")
            return True
        except DataUnavailableError:
            return False


def _simple_statement(query: str, consistency: str) -> Any:
    try:
        from cassandra import ConsistencyLevel
        from cassandra.query import SimpleStatement
    except ImportError:  # driver absent : tests unitaires avec une session factice
        return query
    return SimpleStatement(  # pragma: no cover
        query, consistency_level=ConsistencyLevel.name_to_value[consistency.upper()]
    )


def _days_between(start: date, end: date) -> list[date]:
    days = []
    current = start
    while current <= end:
        days.append(current)
        current += timedelta(days=1)
    return days


def _row_to_dict(row: Any) -> dict[str, Any]:
    if isinstance(row, dict):
        return dict(row)
    if hasattr(row, "_asdict"):
        return dict(row._asdict())
    raise TypeError(f"Ligne Cassandra non supportée : {type(row)!r}")
