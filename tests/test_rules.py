import math

import pandas as pd
import pytest

from core import rules


@pytest.mark.parametrize(
    ("battery", "expected"),
    [
        (0, rules.LEVEL_CRITICAL),
        (19.99, rules.LEVEL_CRITICAL),
        (20, rules.LEVEL_LOW),
        (39.9, rules.LEVEL_LOW),
        (40, rules.LEVEL_OK),
        (100, rules.LEVEL_OK),
        (None, None),
        (math.nan, None),
    ],
)
def test_battery_level_thresholds(battery, expected):
    assert rules.battery_level(battery) == expected


@pytest.mark.parametrize(
    ("disabled", "reserved", "available", "status"),
    [
        (False, False, True, rules.STATUS_AVAILABLE),
        (True, False, False, rules.STATUS_DISABLED),
        (False, True, False, rules.STATUS_RESERVED),
        (True, True, False, rules.STATUS_DISABLED_RESERVED),
    ],
)
def test_availability_and_status(disabled, reserved, available, status):
    assert rules.is_available(disabled, reserved) is available
    assert rules.vehicle_status(disabled, reserved) == status


def test_compute_kpis(fleet_df):
    kpis = rules.compute_kpis(fleet_df)
    assert kpis["total_vehicles"] == 4
    assert kpis["available_vehicles"] == 2
    assert kpis["critical_vehicles"] == 1
    assert kpis["low_battery_vehicles"] == 1
    assert kpis["disabled_vehicles"] == 1
    assert kpis["reserved_vehicles"] == 1
    assert kpis["avg_battery_pct"] == pytest.approx((80 + 30 + 10 + 55) / 4)
    assert kpis["avg_range_km"] == pytest.approx((60 + 20 + 5 + 30) / 4)


def test_compute_kpis_empty():
    kpis = rules.compute_kpis(rules.empty_vehicles_frame())
    assert kpis["total_vehicles"] == 0
    assert kpis["avg_battery_pct"] is None
    assert kpis["avg_range_km"] is None


def test_compute_kpis_all_battery_missing(fleet_df):
    df = fleet_df.assign(battery_pct=None)
    assert rules.compute_kpis(df)["avg_battery_pct"] is None


def test_histogram_includes_upper_bound_in_last_bucket():
    buckets = rules.histogram(pd.Series([0, 5, 10, 99.5, 100, 150, None]), 10, 100)
    assert len(buckets) == 10
    assert buckets[0] == {"bucket": "0-10", "min": 0.0, "max": 10.0, "count": 2}
    assert buckets[1]["count"] == 1
    assert buckets[-1]["count"] == 3
    assert sum(b["count"] for b in buckets) == 6


def test_histogram_decimal_bins():
    buckets = rules.histogram(pd.Series([0.1, 0.6]), 0.5, 1)
    assert [b["bucket"] for b in buckets] == ["0-0.5", "0.5-1"]


def test_status_distribution(fleet_df):
    counts = {item["status"]: item["count"] for item in rules.status_distribution(fleet_df)}
    assert counts == {
        rules.STATUS_AVAILABLE: 2,
        rules.STATUS_DISABLED: 1,
        rules.STATUS_RESERVED: 1,
        rules.STATUS_DISABLED_RESERVED: 0,
    }


def test_battery_level_distribution(fleet_df):
    counts = {item["level"]: item["count"] for item in rules.battery_level_distribution(fleet_df)}
    assert counts == {rules.LEVEL_CRITICAL: 1, rules.LEVEL_LOW: 1, rules.LEVEL_OK: 2}
