from collections import namedtuple
from datetime import datetime, timedelta

import pytest

from backend.app.repositories import (
    CassandraHistoryRepository,
    DataUnavailableError,
    PostgresRepository,
)
from tests.fakes import FakeConnection, FakeSession, UndefinedTable

VEHICLE_COLUMNS = [
    "vehicle_id", "vehicle_type", "lat", "lon", "battery_pct", "range_km", "is_disabled",
    "is_reserved", "is_available", "battery_level", "last_reported",
]
VEHICLE_ROW = ("v-1", "dott_bicycle", 48.85, 2.35, 15.0, 8.0, False, False, True, "critical", None)


def repo_with(results=None, **kwargs):
    conns = []

    def factory():
        conn = FakeConnection(results, **kwargs)
        conns.append(conn)
        return conn

    return PostgresRepository(connection_factory=factory), conns


def test_fetch_vehicles_returns_dataframe():
    repo, conns = repo_with({"FROM vehicles_current": (VEHICLE_COLUMNS, [VEHICLE_ROW])})
    df = repo.fetch_vehicles()
    assert list(df["vehicle_id"]) == ["v-1"]
    assert conns[0].closed


def test_fetch_vehicles_empty_when_no_rows():
    repo, _ = repo_with()
    df = repo.fetch_vehicles()
    assert df.empty
    assert "battery_pct" in df.columns


def test_fetch_vehicle_found_and_missing():
    repo, conns = repo_with({"WHERE vehicle_id": (VEHICLE_COLUMNS, [VEHICLE_ROW])})
    assert repo.fetch_vehicle("v-1")["battery_pct"] == 15.0
    assert conns[0].executed[0][1] == ("v-1",)
    empty_repo, _ = repo_with()
    assert empty_repo.fetch_vehicle("zzz") is None


def test_last_ingestion_and_weather(now):
    repo, _ = repo_with(
        {
            "FROM ingestion_runs": (["started_at", "status"], [(now, "success")]),
            "FROM weather_observations": (["temperature_c"], [(4.5,)]),
        }
    )
    assert repo.last_ingestion() == {"started_at": now, "status": "success"}
    assert repo.latest_weather() == {"temperature_c": 4.5}
    empty_repo, _ = repo_with()
    assert empty_repo.last_ingestion() is None
    assert empty_repo.latest_weather() is None


def test_missing_table_means_no_data():
    repo, _ = repo_with(fail_on="vehicles_current", error=UndefinedTable("absent"))
    assert repo.fetch_vehicles().empty


def test_query_error_raises_data_unavailable():
    repo, conns = repo_with(fail_on="vehicles_current", error=RuntimeError("syntax"))
    with pytest.raises(DataUnavailableError):
        repo.fetch_vehicles()
    assert conns[0].closed


def test_ping():
    ok_repo, _ = repo_with()
    assert ok_repo.ping() is True

    def broken():
        raise ConnectionError("refused")

    assert PostgresRepository(connection_factory=broken).ping() is False


KpiRow = namedtuple("KpiRow", ["snapshot_date", "snapshot_ts", "avg_battery_pct"])


def test_history_queries_each_day(now):
    early = now - timedelta(hours=30)
    session = FakeSession(rows=[KpiRow(now.date(), now, 50.0), KpiRow(early.date(), early, 40.0)])
    repo = CassandraHistoryRepository(keyspace="ks", session_factory=lambda: session)
    items = repo.fetch_kpi_history(36, now=now)
    assert len(session.executed) == 2  # deux partitions journalières interrogées
    assert "ks.fleet_kpis_by_day" in str(session.executed[0][0])
    assert [item["avg_battery_pct"] for item in items] == [40.0, 40.0, 50.0, 50.0]


def test_history_accepts_dict_rows_and_rejects_unknown(now):
    repo = CassandraHistoryRepository(
        session_factory=lambda: FakeSession(rows=[{"snapshot_ts": now, "avg_battery_pct": 1.0}])
    )
    assert repo.fetch_kpi_history(1, now=now)[0]["avg_battery_pct"] == 1.0
    bad = CassandraHistoryRepository(session_factory=lambda: FakeSession(rows=[42]))
    with pytest.raises(TypeError):
        bad.fetch_kpi_history(1, now=now)


def test_history_default_now_and_ping():
    session = FakeSession()
    repo = CassandraHistoryRepository(session_factory=lambda: session)
    assert repo.fetch_kpi_history(1) == []
    assert repo.ping() is True


def test_history_unavailable():
    def unreachable():
        raise ConnectionError("no host available")

    repo = CassandraHistoryRepository(session_factory=unreachable)
    assert repo.ping() is False
    with pytest.raises(DataUnavailableError):
        repo.fetch_kpi_history(1, now=datetime(2026, 1, 1))


def test_history_query_failure_resets_session(now):
    sessions = [FakeSession(fail=True), FakeSession()]
    repo = CassandraHistoryRepository(session_factory=lambda: sessions.pop(0))
    assert repo.ping() is False
    assert repo.ping() is True  # nouvelle session créée après l'échec
