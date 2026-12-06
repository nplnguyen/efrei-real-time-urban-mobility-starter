"""Logique applicative de l'API : filtres, sérialisation et agrégats."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

import pandas as pd

from core import rules


class InvalidFilterError(ValueError):
    """Combinaison de filtres incohérente (ex. min > max)."""


@dataclass(frozen=True)
class VehicleFilters:
    min_battery: float | None = None
    max_battery: float | None = None
    min_range_km: float | None = None
    max_range_km: float | None = None
    available: bool | None = None
    vehicle_type: str | None = None
    battery_level: str | None = None

    def validate(self) -> None:
        _check_bounds(self.min_battery, self.max_battery, "batterie")
        _check_bounds(self.min_range_km, self.max_range_km, "autonomie")
        allowed = {rules.LEVEL_CRITICAL, rules.LEVEL_LOW, rules.LEVEL_OK}
        if self.battery_level is not None and self.battery_level not in allowed:
            raise InvalidFilterError(
                f"battery_level doit valoir {', '.join(sorted(allowed))}"
            )


def apply_filters(df: pd.DataFrame, filters: VehicleFilters) -> pd.DataFrame:
    filters.validate()
    if df.empty:
        return df
    mask = pd.Series(True, index=df.index)
    battery = pd.to_numeric(df["battery_pct"], errors="coerce")
    range_km = pd.to_numeric(df["range_km"], errors="coerce")
    if filters.min_battery is not None:
        mask &= battery >= filters.min_battery
    if filters.max_battery is not None:
        mask &= battery <= filters.max_battery
    if filters.min_range_km is not None:
        mask &= range_km >= filters.min_range_km
    if filters.max_range_km is not None:
        mask &= range_km <= filters.max_range_km
    if filters.available is not None:
        mask &= df["is_available"].astype(bool) == filters.available
    if filters.vehicle_type:
        mask &= df["vehicle_type"] == filters.vehicle_type
    if filters.battery_level:
        mask &= df["battery_level"] == filters.battery_level
    return df[mask]


def to_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    return [serialize(record) for record in df.to_dict(orient="records")]


def serialize(record: dict[str, Any] | None) -> dict[str, Any] | None:
    if record is None:
        return None
    return {key: json_value(value) for key, value in record.items()}


def json_value(value: Any) -> Any:
    if value is None or value is pd.NaT:
        return None
    if isinstance(value, pd.Timestamp):
        if pd.isna(value):
            return None
        value = value.to_pydatetime()
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if callable(getattr(value, "date", None)):
        # Type `date` de Cassandra (cassandra.util.Date) : converti en datetime.date
        return value.date().isoformat()
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        value = value.item()
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def vehicle_types(df: pd.DataFrame) -> list[str]:
    if df.empty:
        return []
    return sorted(str(value) for value in df["vehicle_type"].dropna().unique())


def _check_bounds(low: float | None, high: float | None, label: str) -> None:
    if low is not None and high is not None and low > high:
        raise InvalidFilterError(f"Filtre {label} : le minimum est supérieur au maximum")
