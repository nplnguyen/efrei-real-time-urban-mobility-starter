"""Transformation : nettoyage, validation et normalisation des données.

Règles appliquées aux véhicules (documentées dans le README) :
- suppression des lignes sans identifiant ;
- dédoublonnage par identifiant (on garde la remontée la plus récente) ;
- coordonnées numériques et comprises dans une emprise Île-de-France ;
- batterie normalisée en pourcentage (0-1 -> x100, 0-100 conservé, sinon nul) ;
- autonomie convertie de mètres en kilomètres (négatif -> nul) ;
- indicateurs booléens convertis, valeur absente -> False ;
- date de remontée convertie depuis l'epoch (absente / future -> nulle) ;
- disponibilité = ni désactivé ni réservé (règle simplifiée).
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd

from core import rules

# Emprise large Île-de-France : le service Dott couvre Paris et la petite couronne.
LAT_MIN, LAT_MAX = 48.1, 49.3
LON_MIN, LON_MAX = 1.4, 3.6

_TRUE_VALUES = {"true", "1", "yes", "y", "t"}


@dataclass
class QualityReport:
    raw_count: int = 0
    missing_id: int = 0
    duplicates: int = 0
    invalid_coordinates: int = 0
    null_battery: int = 0
    null_range: int = 0
    null_last_reported: int = 0
    valid_count: int = 0

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


def normalize_battery(value: Any) -> float | None:
    """Convertit ``current_fuel_percent`` en pourcentage 0-100."""
    number = _to_float(value)
    if number is None or number < 0:
        return None
    if number <= 1:
        return round(number * 100, 2)
    if number <= 100:
        return round(number, 2)
    return None


def meters_to_km(value: Any) -> float | None:
    number = _to_float(value)
    if number is None or number < 0:
        return None
    return round(number / 1000, 3)


def to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return value == 1
    return str(value).strip().lower() in _TRUE_VALUES


def epoch_to_datetime(value: Any, now: datetime) -> datetime | None:
    number = _to_float(value)
    if number is None or number <= 0:
        return None
    moment = datetime.fromtimestamp(number, tz=timezone.utc)
    if moment > now + timedelta(hours=1):
        return None
    return moment


def transform_vehicles(
    raw: list[dict[str, Any]],
    now: datetime | None = None,
) -> tuple[pd.DataFrame, QualityReport]:
    """Nettoie la liste brute de véhicules et renvoie un DataFrame normalisé."""
    now = now or datetime.now(timezone.utc)
    report = QualityReport(raw_count=len(raw))
    records = []
    for item in raw:
        if not isinstance(item, dict):
            report.missing_id += 1
            continue
        vehicle_id = item.get("bike_id")
        if vehicle_id is None or str(vehicle_id).strip() == "":
            report.missing_id += 1
            continue
        lat = _to_float(item.get("lat"))
        lon = _to_float(item.get("lon"))
        if not _valid_coordinates(lat, lon):
            report.invalid_coordinates += 1
            continue
        disabled = to_bool(item.get("is_disabled"))
        reserved = to_bool(item.get("is_reserved"))
        battery = normalize_battery(item.get("current_fuel_percent"))
        records.append(
            {
                "vehicle_id": str(vehicle_id).strip(),
                "vehicle_type": str(item.get("vehicle_type_id") or "unknown"),
                "lat": lat,
                "lon": lon,
                "battery_pct": battery,
                "range_km": meters_to_km(item.get("current_range_meters")),
                "is_disabled": disabled,
                "is_reserved": reserved,
                "is_available": rules.is_available(disabled, reserved),
                "battery_level": rules.battery_level(battery),
                "last_reported": epoch_to_datetime(item.get("last_reported"), now),
            }
        )

    if not records:
        return rules.empty_vehicles_frame(), report

    df = pd.DataFrame.from_records(records, columns=rules.VEHICLE_COLUMNS)
    df["last_reported"] = pd.to_datetime(df["last_reported"], utc=True)
    before = len(df)
    df = (
        df.sort_values("last_reported", ascending=False, na_position="last", kind="stable")
        .drop_duplicates(subset="vehicle_id", keep="first")
        .sort_values("vehicle_id")
        .reset_index(drop=True)
    )
    report.duplicates = before - len(df)
    report.null_battery = int(df["battery_pct"].isna().sum())
    report.null_range = int(df["range_km"].isna().sum())
    report.null_last_reported = int(df["last_reported"].isna().sum())
    report.valid_count = len(df)
    return df, report


def transform_weather(payload: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    """Extrait et valide les mesures météo courantes d'une réponse Open-Meteo."""
    now = now or datetime.now(timezone.utc)
    current = payload.get("current") or {}
    observed_at = _parse_local_time(current.get("time"), payload.get("utc_offset_seconds"))
    humidity = _to_float(current.get("relative_humidity_2m"))
    if humidity is not None and not 0 <= humidity <= 100:
        humidity = None
    precipitation = _to_float(current.get("precipitation"))
    if precipitation is not None and precipitation < 0:
        precipitation = None
    wind = _to_float(current.get("wind_speed_10m"))
    if wind is not None and wind < 0:
        wind = None
    return {
        "observed_at": observed_at or now,
        "temperature_c": _to_float(current.get("temperature_2m")),
        "humidity_pct": humidity,
        "precipitation_mm": precipitation,
        "wind_speed_kmh": wind,
    }


def build_snapshot_kpis(
    df: pd.DataFrame,
    snapshot_ts: datetime,
    weather: dict[str, Any] | None,
) -> dict[str, Any]:
    """KPI agrégés d'un snapshot, historisés dans Cassandra pour les courbes."""
    kpis = rules.compute_kpis(df)
    weather = weather or {}
    return {
        "snapshot_date": snapshot_ts.date(),
        "snapshot_ts": snapshot_ts,
        **kpis,
        "temperature_c": weather.get("temperature_c"),
        "precipitation_mm": weather.get("precipitation_mm"),
    }


def _valid_coordinates(lat: float | None, lon: float | None) -> bool:
    if lat is None or lon is None:
        return False
    return LAT_MIN <= lat <= LAT_MAX and LON_MIN <= lon <= LON_MAX


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number):
        return None
    return number


def _parse_local_time(value: Any, utc_offset_seconds: Any) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if moment.tzinfo is None:
        offset = _to_float(utc_offset_seconds) or 0.0
        moment = moment.replace(tzinfo=timezone(timedelta(seconds=offset)))
    return moment.astimezone(timezone.utc)
