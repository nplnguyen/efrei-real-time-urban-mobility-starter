"""Orchestration d'une exécution ETL (un snapshot)."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from data_pipeline import extract, load_cassandra, load_postgres, transform
from data_pipeline.config import Settings

logger = logging.getLogger(__name__)

STATUS_SUCCESS = "success"
STATUS_PARTIAL = "partial"
STATUS_FAILED = "failed"


@dataclass
class Dependencies:
    """Points d'entrée externes, injectables pour les tests."""

    extract_vehicles: Callable[[], list[dict[str, Any]]]
    extract_weather: Callable[[], dict[str, Any]]
    postgres_connect: Callable[[], Any]
    cassandra_connect: Callable[[], tuple[Any, Any]] | None
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)


def default_dependencies(settings: Settings) -> Dependencies:  # pragma: no cover
    cassandra_connect = None
    if settings.cassandra_enabled:
        cassandra_connect = lambda: load_cassandra.connect(  # noqa: E731
            settings.cassandra_hosts, settings.cassandra_port, settings.cassandra_dc
        )
    return Dependencies(
        extract_vehicles=extract.extract_vehicles,
        extract_weather=lambda: extract.extract_weather(
            settings.weather_latitude, settings.weather_longitude
        ),
        postgres_connect=lambda: load_postgres.connect(settings.postgres_dsn),
        cassandra_connect=cassandra_connect,
    )


def run_once(settings: Settings, deps: Dependencies) -> dict[str, Any]:
    started_at = deps.clock()
    run: dict[str, Any] = {
        "started_at": started_at,
        "finished_at": None,
        "status": STATUS_FAILED,
        "vehicles_raw": 0,
        "vehicles_valid": 0,
        "cassandra_status": "skipped",
        "message": "",
    }

    try:
        raw_vehicles = deps.extract_vehicles()
    except extract.ExtractionError as exc:
        logger.error("Extraction Dott impossible : %s", exc)
        run["message"] = f"dott: {exc}"
        run["finished_at"] = deps.clock()
        _record_failure(deps, run)
        return run

    weather = None
    try:
        weather = transform.transform_weather(deps.extract_weather(), now=started_at)
    except extract.ExtractionError as exc:
        logger.warning("Météo indisponible, snapshot enregistré sans météo : %s", exc)
        run["message"] = f"weather: {exc}"

    df, quality = transform.transform_vehicles(raw_vehicles, now=started_at)
    logger.info("Qualité des données : %s", quality.as_dict())
    run["vehicles_raw"] = quality.raw_count
    run["vehicles_valid"] = quality.valid_count
    kpis = transform.build_snapshot_kpis(df, started_at, weather)

    conn = deps.postgres_connect()
    try:
        load_postgres.ensure_schema(conn)
        load_postgres.load_snapshot(conn, df, started_at, weather)
        run["cassandra_status"] = _load_cassandra(settings, deps, df, started_at, kpis)
        run["status"] = STATUS_SUCCESS if run["cassandra_status"] in ("ok", "skipped") else STATUS_PARTIAL
        run["finished_at"] = deps.clock()
        load_postgres.record_run(conn, run)
    finally:
        conn.close()

    logger.info(
        "Snapshot %s : %s véhicules valides, statut=%s, cassandra=%s",
        started_at.isoformat(),
        run["vehicles_valid"],
        run["status"],
        run["cassandra_status"],
    )
    return run


def _load_cassandra(
    settings: Settings,
    deps: Dependencies,
    df: Any,
    snapshot_ts: datetime,
    kpis: dict[str, Any],
) -> str:
    if deps.cassandra_connect is None:
        return "skipped"
    cluster = None
    try:
        cluster, session = deps.cassandra_connect()
        load_cassandra.ensure_schema(
            session,
            settings.cassandra_keyspace,
            settings.cassandra_dc,
            settings.cassandra_replication_factor,
        )
        load_cassandra.load_snapshot(
            session,
            settings.cassandra_keyspace,
            df,
            snapshot_ts,
            kpis,
            consistency=settings.cassandra_write_consistency,
        )
        return "ok"
    except Exception as exc:  # noqa: BLE001 - Cassandra ne doit pas bloquer l'état courant
        logger.error("Écriture Cassandra impossible : %s", exc)
        return f"error: {exc}"[:200]
    finally:
        if cluster is not None:
            cluster.shutdown()


def _record_failure(deps: Dependencies, run: dict[str, Any]) -> None:
    try:
        conn = deps.postgres_connect()
    except Exception as exc:  # noqa: BLE001
        logger.error("Journalisation impossible dans PostgreSQL : %s", exc)
        return
    try:
        load_postgres.ensure_schema(conn)
        load_postgres.record_run(conn, run)
    finally:
        conn.close()
