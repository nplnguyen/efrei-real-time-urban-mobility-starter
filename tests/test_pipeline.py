from data_pipeline import pipeline
from data_pipeline.config import Settings
from data_pipeline.extract import ExtractionError
from tests.fakes import FakeCluster, FakeConnection, FakeSession

WEATHER = {"current": {"time": "2026-12-04T19:00", "temperature_2m": 6.0}}


def make_deps(now, raw_fleet, conn, cassandra=None, weather_error=False, dott_error=False):
    def vehicles():
        if dott_error:
            raise ExtractionError("dott down")
        return raw_fleet

    def weather():
        if weather_error:
            raise ExtractionError("meteo down")
        return WEATHER

    return pipeline.Dependencies(
        extract_vehicles=vehicles,
        extract_weather=weather,
        postgres_connect=lambda: conn,
        cassandra_connect=cassandra,
        clock=lambda: now,
    )


def test_run_once_success(now, raw_fleet, monkeypatch):
    monkeypatch.setattr(pipeline.load_cassandra, "_default_executor", lambda *args: None)
    conn = FakeConnection()
    cluster, session = FakeCluster(), FakeSession()
    deps = make_deps(now, raw_fleet, conn, cassandra=lambda: (cluster, session))
    run = pipeline.run_once(Settings(), deps)
    assert run["status"] == pipeline.STATUS_SUCCESS
    assert run["cassandra_status"] == "ok"
    assert run["vehicles_valid"] == 4
    assert conn.closed
    assert cluster.shutdown_called
    assert any("ingestion_runs" in sql for sql, _ in conn.executed)


def test_run_once_partial_when_cassandra_fails(now, raw_fleet):
    conn = FakeConnection()
    cluster = FakeCluster()
    deps = make_deps(now, raw_fleet, conn, cassandra=lambda: (cluster, FakeSession(fail=True)))
    run = pipeline.run_once(Settings(), deps)
    assert run["status"] == pipeline.STATUS_PARTIAL
    assert run["cassandra_status"].startswith("error")
    assert cluster.shutdown_called


def test_run_once_partial_when_cassandra_unreachable(now, raw_fleet):
    def unreachable():
        raise ConnectionError("no host")

    run = pipeline.run_once(Settings(), make_deps(now, raw_fleet, FakeConnection(), cassandra=unreachable))
    assert run["status"] == pipeline.STATUS_PARTIAL


def test_run_once_without_cassandra_and_weather(now, raw_fleet):
    conn = FakeConnection()
    run = pipeline.run_once(Settings(), make_deps(now, raw_fleet, conn, weather_error=True))
    assert run["status"] == pipeline.STATUS_SUCCESS
    assert run["cassandra_status"] == "skipped"
    assert "weather" in run["message"]
    assert not any("INSERT INTO weather_observations" in sql for sql, _ in conn.executed)


def test_run_once_dott_failure_is_logged(now, raw_fleet):
    conn = FakeConnection()
    run = pipeline.run_once(Settings(), make_deps(now, raw_fleet, conn, dott_error=True))
    assert run["status"] == pipeline.STATUS_FAILED
    assert "dott" in run["message"]
    assert any("ingestion_runs" in sql for sql, _ in conn.executed)


def test_run_once_dott_failure_with_postgres_down(now, raw_fleet):
    def no_postgres():
        raise ConnectionError("pg down")

    deps = make_deps(now, raw_fleet, None, dott_error=True)
    deps.postgres_connect = no_postgres
    run = pipeline.run_once(Settings(), deps)
    assert run["status"] == pipeline.STATUS_FAILED


def test_settings_from_environment(monkeypatch):
    monkeypatch.setenv("CASSANDRA_HOSTS", "a, b,")
    monkeypatch.setenv("CASSANDRA_ENABLED", "false")
    monkeypatch.setenv("CASSANDRA_RF", "3")
    settings = Settings()
    assert settings.cassandra_hosts == ["a", "b"]
    assert settings.cassandra_enabled is False
    assert settings.cassandra_replication_factor == 3
