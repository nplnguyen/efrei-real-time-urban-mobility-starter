"""Métriques Prometheus exposées sur ``/metrics``."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS = Counter(
    "http_requests",
    "Nombre de requêtes HTTP traitées par l'API",
    ["method", "path", "status"],
)
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "Latence des requêtes HTTP",
    ["method", "path"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
LAST_INGESTION = Gauge(
    "mobility_last_ingestion_timestamp_seconds",
    "Horodatage (epoch) de la dernière ingestion réussie",
)
LAST_INGESTION_VEHICLES = Gauge(
    "mobility_last_ingestion_vehicles",
    "Nombre de véhicules valides lors de la dernière ingestion",
)
DEPENDENCY_UP = Gauge(
    "mobility_dependency_up",
    "Disponibilité des dépendances vue par l'API (1 = joignable)",
    ["dependency"],
)


def update_ingestion_metrics(run: dict[str, Any] | None) -> None:
    if not run:
        return
    started_at = run.get("started_at")
    if isinstance(started_at, datetime):
        LAST_INGESTION.set(started_at.timestamp())
    if run.get("vehicles_valid") is not None:
        LAST_INGESTION_VEHICLES.set(float(run["vehicles_valid"]))


def update_dependency(name: str, up: bool) -> None:
    DEPENDENCY_UP.labels(dependency=name).set(1 if up else 0)
