from datetime import timedelta, timezone

import pytest

from data_pipeline import transform
from tests.conftest import NOW_EPOCH, raw_vehicle


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0.42, 42.0), (1, 100.0), (0, 0.0), (55, 55.0), (100, 100.0), (150, None),
     (-0.1, None), (None, None), ("abc", None), ("0.5", 50.0), (True, None), (float("nan"), None)],
)
def test_normalize_battery(value, expected):
    assert transform.normalize_battery(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"), [(12345, 12.345), (0, 0.0), (-5, None), (None, None), ("x", None)]
)
def test_meters_to_km(value, expected):
    assert transform.meters_to_km(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [(True, True), (False, False), (None, False), (1, True), (0, False), ("true", True),
     ("False", False), ("yes", True)],
)
def test_to_bool(value, expected):
    assert transform.to_bool(value) is expected


def test_epoch_to_datetime(now):
    assert transform.epoch_to_datetime(NOW_EPOCH, now) == now
    assert transform.epoch_to_datetime(None, now) is None
    assert transform.epoch_to_datetime(0, now) is None
    future = (now + timedelta(hours=2)).timestamp()
    assert transform.epoch_to_datetime(future, now) is None


def test_transform_vehicles_normalizes(raw_fleet, now):
    df, report = transform.transform_vehicles(raw_fleet, now=now)
    assert report.raw_count == 4
    assert report.valid_count == 4
    row = df.set_index("vehicle_id").loc["v-crit"]
    assert row["battery_pct"] == 10.0
    assert row["range_km"] == 5.0
    assert row["battery_level"] == "critical"
    assert bool(row["is_available"]) is False
    assert row["last_reported"].tzinfo == timezone.utc


def test_transform_vehicles_cleans_invalid_rows(now):
    raw = [
        raw_vehicle(bike_id="dup", last_reported=NOW_EPOCH - 600, current_fuel_percent=0.9),
        raw_vehicle(bike_id="dup", last_reported=NOW_EPOCH - 60, current_fuel_percent=0.2),
        raw_vehicle(bike_id=None),
        raw_vehicle(bike_id="   "),
        raw_vehicle(bike_id="far", lat=40.0),
        raw_vehicle(bike_id="nolat", lat=None),
        raw_vehicle(bike_id="nodata", current_fuel_percent=None, current_range_meters=None,
                    last_reported=None, vehicle_type_id=None),
        "not-a-dict",
    ]
    df, report = transform.transform_vehicles(raw, now=now)
    assert report.missing_id == 3
    assert report.invalid_coordinates == 2
    assert report.duplicates == 1
    assert report.null_battery == 1
    assert report.null_range == 1
    assert report.null_last_reported == 1
    assert report.valid_count == 2
    by_id = df.set_index("vehicle_id")
    assert by_id.loc["dup", "battery_pct"] == 20.0  # la remontée la plus récente est conservée
    assert by_id.loc["nodata", "vehicle_type"] == "unknown"
    assert report.as_dict()["raw_count"] == 8


def test_transform_vehicles_empty(now):
    df, report = transform.transform_vehicles([], now=now)
    assert df.empty
    assert list(df.columns)[0] == "vehicle_id"
    assert report.valid_count == 0


def test_transform_weather(now):
    payload = {
        "utc_offset_seconds": 3600,
        "current": {
            "time": "2026-12-04T19:00",
            "temperature_2m": 7.5,
            "relative_humidity_2m": 85,
            "precipitation": 0.2,
            "wind_speed_10m": 12,
        },
    }
    weather = transform.transform_weather(payload, now=now)
    assert weather["observed_at"] == now
    assert weather["temperature_c"] == 7.5
    assert weather["humidity_pct"] == 85
    assert weather["precipitation_mm"] == 0.2
    assert weather["wind_speed_kmh"] == 12


def test_transform_weather_invalid_values(now):
    payload = {
        "current": {
            "time": "not-a-date",
            "relative_humidity_2m": 140,
            "precipitation": -1,
            "wind_speed_10m": -3,
        }
    }
    weather = transform.transform_weather(payload, now=now)
    assert weather["observed_at"] == now
    assert weather["humidity_pct"] is None
    assert weather["precipitation_mm"] is None
    assert weather["wind_speed_kmh"] is None
    assert weather["temperature_c"] is None


def test_transform_weather_aware_time_and_missing_current(now):
    weather = transform.transform_weather({"current": {"time": "2026-12-04T18:00+00:00"}}, now=now)
    assert weather["observed_at"] == now
    assert transform.transform_weather({}, now=now)["observed_at"] == now


def test_build_snapshot_kpis(fleet_df, now):
    kpis = transform.build_snapshot_kpis(fleet_df, now, {"temperature_c": 5.0})
    assert kpis["snapshot_date"] == now.date()
    assert kpis["total_vehicles"] == 4
    assert kpis["temperature_c"] == 5.0
    assert kpis["precipitation_mm"] is None
    assert transform.build_snapshot_kpis(fleet_df, now, None)["temperature_c"] is None
