"""Fonctions de présentation du tableau de bord (sans dépendance à Streamlit)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from core import rules

PARIS = ZoneInfo("Europe/Paris")

LEVEL_COLORS = {
    "critical": "#d62728",
    "low": "#ff7f0e",
    "ok": "#2ca02c",
    None: "#7f7f7f",
}
LEVEL_LABELS = {
    "critical": "Critique (< 20 %)",
    "low": "Faible (20-40 %)",
    "ok": "Correct (≥ 40 %)",
}
STATUS_LABELS = {
    "available": "Disponible",
    "disabled": "Désactivé",
    "reserved": "Réservé",
    "disabled_reserved": "Désactivé et réservé",
}
AVAILABILITY_CHOICES = {"Tous": None, "Disponibles": True, "Non disponibles": False}


def battery_rgba(battery_pct: float | None, alpha: int = 200) -> list[int]:
    """Couleur RGBA (pour PyDeck) selon le niveau de batterie."""
    hex_color = LEVEL_COLORS[rules.battery_level(battery_pct)]
    red, green, blue = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    return [red, green, blue, alpha]


def build_filters(
    battery_range: tuple[float, float],
    range_km: tuple[float, float],
    availability: str,
    vehicle_type: str,
    critical_only: bool,
) -> dict[str, Any]:
    """Traduit les contrôles de la barre latérale en paramètres d'API."""
    min_battery, max_battery = battery_range
    filters: dict[str, Any] = {
        "min_battery": min_battery if min_battery > 0 else None,
        "max_battery": max_battery if max_battery < 100 else None,
        "min_range_km": range_km[0] if range_km[0] > 0 else None,
        "max_range_km": range_km[1] if range_km[1] < 100 else None,
        "available": AVAILABILITY_CHOICES.get(availability),
        "vehicle_type": None if vehicle_type in ("", "Tous") else vehicle_type,
    }
    if critical_only:
        filters["battery_level"] = "critical"
    return filters


def format_datetime(value: str | None) -> str:
    """ISO 8601 -> date/heure lisible à Paris."""
    if not value:
        return "—"
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(PARIS).strftime("%d/%m/%Y %H:%M:%S")


def format_number(value: Any, suffix: str = "", digits: int = 1) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.{digits}f}{suffix}"
    return f"{value}{suffix}"


def status_rows(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"statut": STATUS_LABELS.get(item["status"], item["status"]), "véhicules": item["count"]}
        for item in items
    ]


def level_rows(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "niveau": LEVEL_LABELS.get(item["level"], item["level"]),
            "véhicules": item["count"],
            "couleur": LEVEL_COLORS.get(item["level"], LEVEL_COLORS[None]),
        }
        for item in items
    ]


def map_points(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Prépare les points de la carte (couleur + libellés du survol)."""
    points = []
    for item in items:
        battery = item.get("battery_pct")
        points.append(
            {
                "vehicle_id": item.get("vehicle_id"),
                "lat": item.get("lat"),
                "lon": item.get("lon"),
                "color": battery_rgba(battery),
                "battery_label": format_number(battery, " %"),
                "range_label": format_number(item.get("range_km"), " km"),
                "status_label": "Disponible" if item.get("is_available") else "Indisponible",
            }
        )
    return points
