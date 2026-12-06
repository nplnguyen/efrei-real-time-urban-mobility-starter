from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest

from backend.app import services
from core import rules


def ids(df):
    return sorted(df["vehicle_id"])


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        (services.VehicleFilters(), ["v-crit", "v-low", "v-ok", "v-res"]),
        (services.VehicleFilters(max_battery=19.99), ["v-crit"]),
        (services.VehicleFilters(min_battery=50), ["v-ok", "v-res"]),
        (services.VehicleFilters(min_range_km=25, max_range_km=40), ["v-res"]),
        (services.VehicleFilters(available=True), ["v-low", "v-ok"]),
        (services.VehicleFilters(available=False), ["v-crit", "v-res"]),
        (services.VehicleFilters(vehicle_type="dott_bicycle"), ["v-crit", "v-low", "v-ok", "v-res"]),
        (services.VehicleFilters(vehicle_type="scooter"), []),
        (services.VehicleFilters(battery_level="low"), ["v-low"]),
    ],
)
def test_apply_filters(fleet_df, filters, expected):
    assert ids(services.apply_filters(fleet_df, filters)) == expected


def test_apply_filters_on_empty_frame():
    empty = rules.empty_vehicles_frame()
    assert services.apply_filters(empty, services.VehicleFilters(min_battery=10)).empty


@pytest.mark.parametrize(
    "filters",
    [
        services.VehicleFilters(min_battery=50, max_battery=10),
        services.VehicleFilters(min_range_km=30, max_range_km=1),
        services.VehicleFilters(battery_level="empty"),
    ],
)
def test_invalid_filters(fleet_df, filters):
    with pytest.raises(services.InvalidFilterError):
        services.apply_filters(fleet_df, filters)


def test_to_records_serializes_json_values(fleet_df):
    records = services.to_records(fleet_df)
    assert len(records) == 4
    assert isinstance(records[0]["last_reported"], str)
    assert isinstance(records[0]["is_available"], bool)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        (pd.NaT, None),
        (float("nan"), None),
        (np.float64(1.5), 1.5),
        (np.int64(2), 2),
        (date(2026, 12, 4), "2026-12-04"),
        (datetime(2026, 12, 4, 18, 0), "2026-12-04T18:00:00+00:00"),
        (pd.Timestamp("2026-12-04T18:00:00Z"), "2026-12-04T18:00:00+00:00"),
        (datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc), "2026-12-04T18:00:00+00:00"),
        ("abc", "abc"),
    ],
)
def test_json_value(value, expected):
    assert services.json_value(value) == expected


class CassandraDate:
    """Imite cassandra.util.Date (type CQL `date`)."""

    def date(self):
        return date(2026, 12, 6)


def test_json_value_cassandra_date():
    assert services.json_value(CassandraDate()) == "2026-12-06"


def test_serialize_none():
    assert services.serialize(None) is None


def test_vehicle_types(fleet_df):
    assert services.vehicle_types(fleet_df) == ["dott_bicycle"]
    assert services.vehicle_types(rules.empty_vehicles_frame()) == []
