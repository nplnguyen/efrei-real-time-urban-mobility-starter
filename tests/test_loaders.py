import math

import numpy as np
import pandas as pd
import pytest

from data_pipeline import load_cassandra, load_postgres
from tests.fakes import FakeConnection, FakeSession


def test_ensure_schema_executes_sql_file():
    conn = FakeConnection()
    load_postgres.ensure_schema(conn)
    sql, _ = conn.executed[0]
    assert "CREATE TABLE IF NOT EXISTS vehicles_current" in sql
    assert conn.commits == 1


def test_load_snapshot_replaces_current_state(fleet_df, now):
    conn = FakeConnection()
    weather = {"observed_at": now, "temperature_c": 5.0}
    count = load_postgres.load_snapshot(conn, fleet_df, now, weather)
    assert count == 4
    assert conn.executed[0][0] == "DELETE FROM vehicles_current"
    insert_sql, rows = conn.executemany_calls[0]
    assert insert_sql.startswith("INSERT INTO vehicles_current")
    assert len(rows) == 4
    assert rows[0][-1] == now  # snapshot_ts
    assert "weather_observations" in conn.executed[1][0]
    assert conn.commits == 1


def test_load_snapshot_without_rows_or_weather(now):
    conn = FakeConnection()
    assert load_postgres.load_snapshot(conn, pd.DataFrame(columns=["vehicle_id"]), now, None) == 0
    assert conn.executemany_calls == []
    assert len(conn.executed) == 1


def test_load_snapshot_rolls_back_on_error(fleet_df, now):
    conn = FakeConnection(fail_on="DELETE")
    with pytest.raises(RuntimeError):
        load_postgres.load_snapshot(conn, fleet_df, now, None)
    assert conn.rollbacks == 1
    assert conn.commits == 0


def test_record_run_truncates_message(now):
    conn = FakeConnection()
    load_postgres.record_run(conn, {"started_at": now, "status": "success", "message": "x" * 5000})
    _, params = conn.executed[0]
    assert params[2] == "success"
    assert len(params[-1]) == 1000


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        (float("nan"), None),
        (pd.NaT, None),
        (np.int64(3), 3),
        (np.bool_(True), True),
        ("txt", "txt"),
    ],
)
def test_clean_value(value, expected):
    assert load_postgres.clean_value(value) == expected


def test_clean_value_timestamp(now):
    assert load_postgres.clean_value(pd.Timestamp(now)) == now


def test_cassandra_schema_statements_use_replication_factor():
    statements = load_cassandra.schema_statements("ks", "dc1", 3)
    assert "'dc1': 3" in statements[0]
    assert any("fleet_kpis_by_day" in s for s in statements)
    session = FakeSession()
    load_cassandra.ensure_schema(session, "ks", "dc1", 3)
    assert len(session.executed) == len(statements)


def test_cassandra_load_snapshot(fleet_df, now):
    session = FakeSession()
    batches = []
    kpis = {"snapshot_date": now.date(), "snapshot_ts": now, "total_vehicles": 4,
            "avg_battery_pct": math.nan}
    count = load_cassandra.load_snapshot(
        session, "ks", fleet_df, now, kpis, consistency="QUORUM",
        executor=lambda s, stmt, rows: batches.append((stmt, rows)),
    )
    assert count == 4
    statement, rows = batches[0]
    assert "ks.vehicle_snapshots" in statement.query
    assert statement.consistency_level is not None
    assert rows[0][1] == now
    kpi_statement, kpi_params = session.executed[0]
    assert "ks.fleet_kpis_by_day" in kpi_statement.query
    assert kpi_params[2] == 4
    assert kpi_params[4] is None  # NaN converti en null


def test_cassandra_load_snapshot_empty_frame(now):
    session = FakeSession()
    batches = []
    count = load_cassandra.load_snapshot(
        session, "ks", pd.DataFrame(columns=["vehicle_id"]), now, {},
        executor=lambda *args: batches.append(args),
    )
    assert count == 0
    assert batches == []
