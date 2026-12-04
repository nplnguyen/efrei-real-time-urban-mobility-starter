from __future__ import annotations

from datetime import datetime, timezone

import pytest

NOW = datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc)
NOW_EPOCH = int(NOW.timestamp())


def raw_vehicle(**overrides):
    vehicle = {
        "bike_id": "v-1",
        "vehicle_type_id": "dott_bicycle",
        "lat": 48.8566,
        "lon": 2.3522,
        "current_fuel_percent": 0.5,
        "current_range_meters": 30000,
        "is_disabled": False,
        "is_reserved": False,
        "last_reported": NOW_EPOCH - 60,
    }
    vehicle.update(overrides)
    return vehicle


@pytest.fixture
def now() -> datetime:
    return NOW


@pytest.fixture
def raw_fleet() -> list[dict]:
    return [
        raw_vehicle(bike_id="v-ok", current_fuel_percent=0.8, current_range_meters=60000),
        raw_vehicle(bike_id="v-low", current_fuel_percent=0.3, current_range_meters=20000),
        raw_vehicle(
            bike_id="v-crit",
            current_fuel_percent=0.1,
            current_range_meters=5000,
            is_disabled=True,
        ),
        raw_vehicle(bike_id="v-res", current_fuel_percent=0.55, is_reserved=True),
    ]


@pytest.fixture
def fleet_df(raw_fleet, now):
    from data_pipeline.transform import transform_vehicles

    df, _ = transform_vehicles(raw_fleet, now=now)
    return df
