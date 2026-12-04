"""Chargement PostgreSQL : état courant (remplacé à chaque snapshot) + météo + journal."""
from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "database" / "postgres" / "schema.sql"

VEHICLE_INSERT_COLUMNS = [
    "vehicle_id",
    "vehicle_type",
    "lat",
    "lon",
    "battery_pct",
    "range_km",
    "is_disabled",
    "is_reserved",
    "is_available",
    "battery_level",
    "last_reported",
    "snapshot_ts",
]

INSERT_VEHICLE_SQL = (
    f"INSERT INTO vehicles_current ({', '.join(VEHICLE_INSERT_COLUMNS)}) "
    f"VALUES ({', '.join(['%s'] * len(VEHICLE_INSERT_COLUMNS))})"
)

INSERT_WEATHER_SQL = (
    "INSERT INTO weather_observations "
    "(observed_at, ingested_at, temperature_c, humidity_pct, precipitation_mm, wind_speed_kmh) "
    "VALUES (%s, %s, %s, %s, %s, %s)"
)

INSERT_RUN_SQL = (
    "INSERT INTO ingestion_runs "
    "(started_at, finished_at, status, vehicles_raw, vehicles_valid, cassandra_status, message) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s)"
)


def connect(dsn: str) -> Any:  # pragma: no cover - dépend d'un serveur réel
    import psycopg

    return psycopg.connect(dsn, connect_timeout=10)


def ensure_schema(conn: Any, schema_path: Path = SCHEMA_PATH) -> None:
    sql = schema_path.read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()


def vehicle_rows(df: pd.DataFrame, snapshot_ts: datetime) -> list[tuple[Any, ...]]:
    rows = []
    for record in df.to_dict(orient="records"):
        record["snapshot_ts"] = snapshot_ts
        rows.append(tuple(clean_value(record.get(column)) for column in VEHICLE_INSERT_COLUMNS))
    return rows


def load_snapshot(
    conn: Any,
    df: pd.DataFrame,
    snapshot_ts: datetime,
    weather: dict[str, Any] | None,
) -> int:
    """Remplace l'état courant de la flotte dans une seule transaction."""
    rows = vehicle_rows(df, snapshot_ts)
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM vehicles_current")
            if rows:
                cur.executemany(INSERT_VEHICLE_SQL, rows)
            if weather:
                cur.execute(
                    INSERT_WEATHER_SQL,
                    (
                        weather.get("observed_at"),
                        snapshot_ts,
                        weather.get("temperature_c"),
                        weather.get("humidity_pct"),
                        weather.get("precipitation_mm"),
                        weather.get("wind_speed_kmh"),
                    ),
                )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return len(rows)


def record_run(conn: Any, run: dict[str, Any]) -> None:
    with conn.cursor() as cur:
        cur.execute(
            INSERT_RUN_SQL,
            (
                run.get("started_at"),
                run.get("finished_at"),
                run.get("status"),
                run.get("vehicles_raw"),
                run.get("vehicles_valid"),
                run.get("cassandra_status"),
                (run.get("message") or "")[:1000],
            ),
        )
    conn.commit()


def clean_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, pd.Timestamp):
        return None if pd.isna(value) else value.to_pydatetime()
    if isinstance(value, float) and math.isnan(value):
        return None
    if value is pd.NaT:
        return None
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        return value.item()
    return value
