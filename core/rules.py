"""Règles métier communes (seuils de batterie, disponibilité, KPI).

Ces fonctions sont utilisées à la fois par le pipeline ETL (calcul des KPI
historisés dans Cassandra) et par l'API (KPI temps réel), afin d'avoir une
seule définition de chaque règle.
"""
from __future__ import annotations

import math
from typing import Any

import pandas as pd

CRITICAL_BATTERY_PCT = 20.0
LOW_BATTERY_PCT = 40.0

LEVEL_CRITICAL = "critical"
LEVEL_LOW = "low"
LEVEL_OK = "ok"

STATUS_AVAILABLE = "available"
STATUS_DISABLED = "disabled"
STATUS_RESERVED = "reserved"
STATUS_DISABLED_RESERVED = "disabled_reserved"

VEHICLE_COLUMNS = [
    "vehicle_id",
    "vehicle_type",
    "lat",
    "lon",
    "battery_pct",
    "range_km",
    "is_disabled",
    "is_reserved",
    "is_available",
    "battery_level",
    "last_reported",
]


def battery_level(battery_pct: float | None) -> str | None:
    """Classe un niveau de batterie : critique (<20), faible (20-40), correct (>=40)."""
    if battery_pct is None or _is_nan(battery_pct):
        return None
    if battery_pct < CRITICAL_BATTERY_PCT:
        return LEVEL_CRITICAL
    if battery_pct < LOW_BATTERY_PCT:
        return LEVEL_LOW
    return LEVEL_OK


def is_available(is_disabled: bool, is_reserved: bool) -> bool:
    """Règle simplifiée : un véhicule ni désactivé ni réservé est considéré disponible.

    Ce n'est pas une garantie de disponibilité commerciale (le véhicule peut
    être dans une zone interdite, en maintenance non remontée, etc.).
    """
    return not bool(is_disabled) and not bool(is_reserved)


def vehicle_status(is_disabled: bool, is_reserved: bool) -> str:
    """Statut unique d'un véhicule, utilisé pour la répartition des statuts."""
    if is_disabled and is_reserved:
        return STATUS_DISABLED_RESERVED
    if is_disabled:
        return STATUS_DISABLED
    if is_reserved:
        return STATUS_RESERVED
    return STATUS_AVAILABLE


def empty_vehicles_frame() -> pd.DataFrame:
    return pd.DataFrame(columns=VEHICLE_COLUMNS)


def compute_kpis(df: pd.DataFrame) -> dict[str, Any]:
    """Calcule les 8 indicateurs du tableau de bord sur un ensemble de véhicules."""
    total = int(len(df))
    if total == 0:
        return {
            "total_vehicles": 0,
            "available_vehicles": 0,
            "avg_battery_pct": None,
            "critical_vehicles": 0,
            "low_battery_vehicles": 0,
            "disabled_vehicles": 0,
            "reserved_vehicles": 0,
            "avg_range_km": None,
        }
    battery = pd.to_numeric(df["battery_pct"], errors="coerce")
    range_km = pd.to_numeric(df["range_km"], errors="coerce")
    return {
        "total_vehicles": total,
        "available_vehicles": int(df["is_available"].astype(bool).sum()),
        "avg_battery_pct": _round_or_none(battery.mean()),
        "critical_vehicles": int((battery < CRITICAL_BATTERY_PCT).sum()),
        "low_battery_vehicles": int(
            ((battery >= CRITICAL_BATTERY_PCT) & (battery < LOW_BATTERY_PCT)).sum()
        ),
        "disabled_vehicles": int(df["is_disabled"].astype(bool).sum()),
        "reserved_vehicles": int(df["is_reserved"].astype(bool).sum()),
        "avg_range_km": _round_or_none(range_km.mean()),
    }


def histogram(values: pd.Series, bin_size: float, upper: float) -> list[dict[str, Any]]:
    """Répartit des valeurs numériques en classes [a, a+bin_size[.

    La dernière classe inclut la borne supérieure (ex. 100 % de batterie).
    Les valeurs au-delà de ``upper`` sont regroupées dans la dernière classe.
    """
    numeric = pd.to_numeric(values, errors="coerce").dropna()
    edges = []
    start = 0.0
    while start < upper:
        edges.append(start)
        start += bin_size
    buckets = []
    for index, low in enumerate(edges):
        high = low + bin_size
        last = index == len(edges) - 1
        if last:
            mask = numeric >= low
        else:
            mask = (numeric >= low) & (numeric < high)
        buckets.append(
            {
                "bucket": f"{_fmt(low)}-{_fmt(high)}",
                "min": low,
                "max": high,
                "count": int(mask.sum()),
            }
        )
    return buckets


def status_distribution(df: pd.DataFrame) -> list[dict[str, Any]]:
    counts = {
        STATUS_AVAILABLE: 0,
        STATUS_DISABLED: 0,
        STATUS_RESERVED: 0,
        STATUS_DISABLED_RESERVED: 0,
    }
    for disabled, reserved in zip(df["is_disabled"], df["is_reserved"]):
        counts[vehicle_status(bool(disabled), bool(reserved))] += 1
    return [{"status": key, "count": value} for key, value in counts.items()]


def battery_level_distribution(df: pd.DataFrame) -> list[dict[str, Any]]:
    battery = pd.to_numeric(df["battery_pct"], errors="coerce")
    levels = battery.map(lambda value: battery_level(None if pd.isna(value) else value))
    return [
        {"level": level, "count": int((levels == level).sum())}
        for level in (LEVEL_CRITICAL, LEVEL_LOW, LEVEL_OK)
    ]


def _round_or_none(value: Any, digits: int = 2) -> float | None:
    if value is None or _is_nan(value):
        return None
    return round(float(value), digits)


def _is_nan(value: Any) -> bool:
    try:
        return math.isnan(float(value))
    except (TypeError, ValueError):
        return True


def _fmt(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)
