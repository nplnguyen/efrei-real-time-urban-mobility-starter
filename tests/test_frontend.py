import pytest
import requests

from frontend import view_helpers as vh
from frontend.api_client import ApiClient, ApiError, clean_params


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text="", invalid_json=False):
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self._invalid = invalid_json

    def json(self):
        if self._invalid:
            raise ValueError("not json")
        return self._payload


class FakeHttp:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        if self.error:
            raise self.error
        return self.response


def client_with(response=None, error=None):
    http = FakeHttp(response, error)
    return ApiClient("http://api:8000/", session=http), http


def test_clean_params():
    assert clean_params({"a": None, "b": "", "c": True, "d": 5}) == {"c": "true", "d": 5}
    assert clean_params(None) == {}


def test_client_endpoints_build_urls():
    client, http = client_with(FakeResponse(payload={"ok": 1}))
    client.kpis({"available": False})
    client.vehicles({}, limit=10)
    client.vehicle("v-1")
    client.vehicle_types()
    client.stats("battery", {})
    client.history(24)
    client.weather()
    urls = [call[0] for call in http.calls]
    assert urls == [
        "http://api:8000/api/kpis",
        "http://api:8000/api/vehicles",
        "http://api:8000/api/vehicles/v-1",
        "http://api:8000/api/vehicle-types",
        "http://api:8000/api/stats/battery",
        "http://api:8000/api/history",
        "http://api:8000/api/weather",
    ]
    assert http.calls[0][1] == {"available": "false"}
    assert http.calls[1][1] == {"limit": 10}


def test_client_404_allowed_returns_none():
    client, _ = client_with(FakeResponse(status_code=404, payload={"detail": "absent"}))
    assert client.vehicle("nope") is None
    with pytest.raises(ApiError, match="absent"):
        client.kpis({})


def test_client_error_messages():
    client, _ = client_with(FakeResponse(status_code=503, payload=["x"]))
    with pytest.raises(ApiError, match="503"):
        client.kpis({})
    client, _ = client_with(FakeResponse(status_code=500, text="boom", invalid_json=True))
    with pytest.raises(ApiError, match="boom"):
        client.kpis({})
    client, _ = client_with(error=requests.ConnectionError("refused"))
    with pytest.raises(ApiError, match="injoignable"):
        client.kpis({})


@pytest.mark.parametrize(
    ("battery", "expected"),
    [(10, [214, 39, 40, 200]), (30, [255, 127, 14, 200]), (80, [44, 160, 44, 200]),
     (None, [127, 127, 127, 200])],
)
def test_battery_rgba(battery, expected):
    assert vh.battery_rgba(battery) == expected


def test_build_filters_defaults_are_empty():
    filters = vh.build_filters((0, 100), (0, 100), "Tous", "Tous", False)
    assert all(value is None for value in filters.values())


def test_build_filters_with_values():
    filters = vh.build_filters((10, 90), (5, 50), "Disponibles", "dott_bicycle", True)
    assert filters == {
        "min_battery": 10,
        "max_battery": 90,
        "min_range_km": 5,
        "max_range_km": 50,
        "available": True,
        "vehicle_type": "dott_bicycle",
        "battery_level": "critical",
    }


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "—"),
        ("2026-12-04T17:00:00+00:00", "04/12/2026 18:00:00"),
        ("2026-12-04T17:00:00Z", "04/12/2026 18:00:00"),
        ("2026-12-04T17:00:00", "04/12/2026 18:00:00"),
        ("garbage", "garbage"),
    ],
)
def test_format_datetime(value, expected):
    assert vh.format_datetime(value) == expected


def test_format_number():
    assert vh.format_number(None) == "—"
    assert vh.format_number(12.345, " %") == "12.3 %"
    assert vh.format_number(7, " km") == "7 km"


def test_rows_and_points():
    assert vh.status_rows([{"status": "available", "count": 3}]) == [
        {"statut": "Disponible", "véhicules": 3}
    ]
    assert vh.level_rows([{"level": "critical", "count": 1}])[0]["couleur"] == "#d62728"
    points = vh.map_points(
        [{"vehicle_id": "v", "lat": 1, "lon": 2, "battery_pct": 15.0, "range_km": None,
          "is_available": True}]
    )
    assert points[0]["color"][0] == 214
    assert points[0]["range_label"] == "—"
    assert points[0]["status_label"] == "Disponible"
