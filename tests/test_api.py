from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from backend.app.config import ApiSettings
from backend.app.main import create_app
from backend.app.repositories import DataUnavailableError

RUN = {
    "started_at": datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc),
    "status": "success",
    "vehicles_valid": 4,
}


class FakeRepository:
    def __init__(self, df, up=True, weather=True, run=True):
        self.df = df
        self.up = up
        self.weather = weather
        self.run = run

    def _check(self):
        if not self.up:
            raise DataUnavailableError("PostgreSQL injoignable")

    def fetch_vehicles(self):
        self._check()
        return self.df

    def fetch_vehicle(self, vehicle_id):
        self._check()
        match = self.df[self.df["vehicle_id"] == vehicle_id]
        return None if match.empty else match.iloc[0].to_dict()

    def last_ingestion(self):
        self._check()
        return RUN if self.run else None

    def latest_weather(self):
        self._check()
        return {"temperature_c": 6.5} if self.weather else None

    def ping(self):
        return self.up


class FakeHistory:
    def __init__(self, up=True):
        self.up = up

    def fetch_kpi_history(self, hours):
        if not self.up:
            raise DataUnavailableError("Cassandra injoignable")
        return [{"snapshot_ts": RUN["started_at"], "avg_battery_pct": 42.0, "hours": hours}]

    def ping(self):
        return self.up


def make_client(df, repo_kwargs=None, history_up=True):
    app = create_app(
        repository=FakeRepository(df, **(repo_kwargs or {})),
        history=FakeHistory(up=history_up),
        settings=ApiSettings(app_version="test"),
    )
    return TestClient(app)


@pytest.fixture
def client(fleet_df):
    return make_client(fleet_df)


def test_live(client):
    assert client.get("/api/health/live").json() == {"status": "alive"}


def test_health_ok(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"] == "test"
    assert body["dependencies"] == {"postgres": True, "cassandra": True}


def test_health_degraded_and_down(fleet_df):
    degraded = make_client(fleet_df, history_up=False).get("/api/health")
    assert degraded.status_code == 200
    assert degraded.json()["status"] == "degraded"
    down = make_client(fleet_df, {"up": False}).get("/api/health")
    assert down.status_code == 503
    assert down.json()["status"] == "down"


def test_kpis(client):
    body = client.get("/api/kpis").json()
    assert body["total_vehicles"] == 4
    assert body["critical_vehicles"] == 1
    assert body["last_ingestion"]["status"] == "success"
    assert body["last_ingestion"]["started_at"].startswith("2026-12-04T18:00:00")


def test_kpis_with_filters(client):
    body = client.get("/api/kpis", params={"max_battery": 19.99}).json()
    assert body["total_vehicles"] == 1
    assert client.get("/api/kpis", params={"available": "true"}).json()["total_vehicles"] == 2


def test_invalid_filters(client):
    assert client.get("/api/kpis", params={"min_battery": 80, "max_battery": 10}).status_code == 400
    assert client.get("/api/kpis", params={"battery_level": "xx"}).status_code == 400
    assert client.get("/api/kpis", params={"min_battery": 150}).status_code == 422


def test_vehicles_pagination(client):
    body = client.get("/api/vehicles", params={"limit": 2, "offset": 1}).json()
    assert body["total"] == 4
    assert body["count"] == 2
    assert {"vehicle_id", "battery_pct", "lat", "lon"} <= set(body["items"][0])


def test_vehicle_detail(client):
    assert client.get("/api/vehicles/v-crit").json()["battery_level"] == "critical"
    assert client.get("/api/vehicles/unknown").status_code == 404


def test_vehicle_types(client):
    assert client.get("/api/vehicle-types").json() == ["dott_bicycle"]


def test_stats_endpoints(client):
    battery = client.get("/api/stats/battery").json()
    assert sum(bucket["count"] for bucket in battery) == 4
    ranges = client.get("/api/stats/range", params={"bin_size": 10, "upper": 100}).json()
    assert len(ranges) == 10
    statuses = {s["status"]: s["count"] for s in client.get("/api/stats/status").json()}
    assert statuses["available"] == 2
    levels = {s["level"]: s["count"] for s in client.get("/api/stats/battery-levels").json()}
    assert levels == {"critical": 1, "low": 1, "ok": 2}


def test_history(client, fleet_df):
    body = client.get("/api/history", params={"hours": 6}).json()
    assert body["count"] == 1
    assert body["items"][0]["avg_battery_pct"] == 42.0
    unavailable = make_client(fleet_df, history_up=False).get("/api/history")
    assert unavailable.status_code == 503


def test_weather_and_ingestion(client, fleet_df):
    assert client.get("/api/weather").json() == {"temperature_c": 6.5}
    assert client.get("/api/ingestion").json()["vehicles_valid"] == 4
    empty = make_client(fleet_df, {"weather": False, "run": False})
    assert empty.get("/api/weather").status_code == 404
    assert empty.get("/api/ingestion").status_code == 404


def test_postgres_down_returns_503(fleet_df):
    response = make_client(fleet_df, {"up": False}).get("/api/kpis")
    assert response.status_code == 503
    assert "PostgreSQL" in response.json()["detail"]


def test_metrics_endpoint(client, fleet_df):
    client.get("/api/kpis")
    client.get("/does-not-exist")
    text = client.get("/metrics").text
    assert "http_requests_total" in text
    assert 'path="/api/kpis"' in text
    assert "mobility_last_ingestion_timestamp_seconds" in text
    down = make_client(fleet_df, {"up": False}).get("/metrics")
    assert down.status_code == 200
    assert 'mobility_dependency_up{dependency="postgres"} 0.0' in down.text


def test_openapi_documents_endpoints(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert "/api/vehicles" in paths
    assert "/api/history" in paths
