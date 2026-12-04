"""API REST FastAPI : données de mobilité pour le tableau de bord."""
from __future__ import annotations

import logging
import time
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.routing import Match

from backend.app import metrics, services
from backend.app.config import ApiSettings
from backend.app.repositories import (
    CassandraHistoryRepository,
    DataUnavailableError,
    PostgresRepository,
)
from core import rules

logger = logging.getLogger(__name__)

TAG_FLEET = "Flotte"
TAG_STATS = "Statistiques"
TAG_OPS = "Exploitation"


def get_filters(
    min_battery: Annotated[float | None, Query(ge=0, le=100, description="Batterie min (%)")] = None,
    max_battery: Annotated[float | None, Query(ge=0, le=100, description="Batterie max (%)")] = None,
    min_range_km: Annotated[float | None, Query(ge=0, description="Autonomie min (km)")] = None,
    max_range_km: Annotated[float | None, Query(ge=0, description="Autonomie max (km)")] = None,
    available: Annotated[bool | None, Query(description="Disponibles uniquement (true/false)")] = None,
    vehicle_type: Annotated[str | None, Query(description="Type de véhicule")] = None,
    battery_level: Annotated[
        str | None, Query(description="Niveau de batterie : critical, low ou ok")
    ] = None,
) -> services.VehicleFilters:
    return services.VehicleFilters(
        min_battery=min_battery,
        max_battery=max_battery,
        min_range_km=min_range_km,
        max_range_km=max_range_km,
        available=available,
        vehicle_type=vehicle_type,
        battery_level=battery_level,
    )


def _route_path(app: FastAPI, request: Request) -> str:
    """Gabarit de route (ex. /api/vehicles/{vehicle_id}) pour limiter la cardinalité."""
    route = request.scope.get("route")
    if route is not None:
        return getattr(route, "path", "unmatched")
    for candidate in app.router.routes:
        match, _ = candidate.matches(request.scope)
        if match == Match.FULL:
            return getattr(candidate, "path", "unmatched")
    return "unmatched"


FiltersDep = Annotated[services.VehicleFilters, Depends(get_filters)]


def create_app(
    repository: Any = None,
    history: Any = None,
    settings: ApiSettings | None = None,
) -> FastAPI:
    settings = settings or ApiSettings()
    app = FastAPI(
        title="Urban Mobility Intelligence API",
        version=settings.app_version,
        description=(
            "API de supervision de la flotte Dott à Paris : état courant (PostgreSQL), "
            "historique des snapshots (Cassandra) et météo (Open-Meteo)."
        ),
    )
    app.state.repository = repository or PostgresRepository(settings.postgres_dsn)
    app.state.history = history or CassandraHistoryRepository(
        keyspace=settings.cassandra_keyspace,
        hosts=settings.cassandra_hosts,
        port=settings.cassandra_port,
        datacenter=settings.cassandra_dc,
        consistency=settings.cassandra_read_consistency,
    )

    @app.middleware("http")
    async def prometheus_middleware(request: Request, call_next: Any) -> Response:
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            path = _route_path(app, request)
            metrics.HTTP_REQUESTS.labels(request.method, path, str(status)).inc()
            metrics.HTTP_LATENCY.labels(request.method, path).observe(time.perf_counter() - start)

    @app.exception_handler(DataUnavailableError)
    async def data_unavailable_handler(_: Request, exc: DataUnavailableError) -> JSONResponse:
        logger.error("Source de données indisponible : %s", exc)
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.exception_handler(services.InvalidFilterError)
    async def invalid_filter_handler(_: Request, exc: services.InvalidFilterError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    def filtered(filters: services.VehicleFilters) -> Any:
        return services.apply_filters(app.state.repository.fetch_vehicles(), filters)

    @app.get("/api/health/live", tags=[TAG_OPS], summary="Liveness : le processus répond")
    def live() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/api/health", tags=[TAG_OPS], summary="Santé de l'API et de ses dépendances")
    def health() -> JSONResponse:
        postgres_ok = app.state.repository.ping()
        cassandra_ok = app.state.history.ping()
        metrics.update_dependency("postgres", postgres_ok)
        metrics.update_dependency("cassandra", cassandra_ok)
        if not postgres_ok:
            status = "down"
        elif cassandra_ok:
            status = "ok"
        else:
            status = "degraded"
        body = {
            "status": status,
            "version": settings.app_version,
            "dependencies": {"postgres": postgres_ok, "cassandra": cassandra_ok},
        }
        return JSONResponse(status_code=200 if postgres_ok else 503, content=body)

    @app.get("/api/kpis", tags=[TAG_FLEET], summary="Indicateurs clés de la flotte filtrée")
    def kpis(filters: FiltersDep) -> dict[str, Any]:
        result = rules.compute_kpis(filtered(filters))
        result["last_ingestion"] = services.serialize(app.state.repository.last_ingestion())
        return result

    @app.get("/api/vehicles", tags=[TAG_FLEET], summary="Liste des véhicules (filtrable)")
    def vehicles(
        filters: FiltersDep,
        limit: Annotated[int, Query(ge=1, le=20000)] = 5000,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        df = filtered(filters)
        page = df.iloc[offset : offset + limit]
        return {"total": int(len(df)), "count": int(len(page)), "items": services.to_records(page)}

    @app.get("/api/vehicles/{vehicle_id}", tags=[TAG_FLEET], summary="Fiche d'un véhicule")
    def vehicle(vehicle_id: str) -> dict[str, Any]:
        record = app.state.repository.fetch_vehicle(vehicle_id)
        if record is None:
            raise HTTPException(status_code=404, detail=f"Véhicule {vehicle_id} introuvable")
        return services.serialize(record)

    @app.get("/api/vehicle-types", tags=[TAG_FLEET], summary="Types de véhicules présents")
    def types() -> list[str]:
        return services.vehicle_types(app.state.repository.fetch_vehicles())

    @app.get("/api/stats/battery", tags=[TAG_STATS], summary="Répartition des niveaux de batterie")
    def battery_stats(
        filters: FiltersDep,
        bin_size: Annotated[float, Query(gt=0, le=50)] = 10,
    ) -> list[dict[str, Any]]:
        return rules.histogram(filtered(filters)["battery_pct"], bin_size, 100)

    @app.get("/api/stats/range", tags=[TAG_STATS], summary="Distribution des autonomies (km)")
    def range_stats(
        filters: FiltersDep,
        bin_size: Annotated[float, Query(gt=0, le=50)] = 5,
        upper: Annotated[float, Query(gt=0, le=500)] = 100,
    ) -> list[dict[str, Any]]:
        return rules.histogram(filtered(filters)["range_km"], bin_size, upper)

    @app.get("/api/stats/status", tags=[TAG_STATS], summary="Répartition des statuts")
    def status_stats(filters: FiltersDep) -> list[dict[str, Any]]:
        return rules.status_distribution(filtered(filters))

    @app.get("/api/stats/battery-levels", tags=[TAG_STATS], summary="Critique / faible / correct")
    def battery_levels(filters: FiltersDep) -> list[dict[str, Any]]:
        return rules.battery_level_distribution(filtered(filters))

    @app.get("/api/history", tags=[TAG_STATS], summary="KPI historisés (Cassandra)")
    def kpi_history(hours: Annotated[int, Query(ge=1, le=168)] = 24) -> dict[str, Any]:
        items = app.state.history.fetch_kpi_history(hours)
        return {"hours": hours, "count": len(items), "items": [services.serialize(i) for i in items]}

    @app.get("/api/weather", tags=[TAG_FLEET], summary="Dernière observation météo à Paris")
    def weather() -> dict[str, Any]:
        record = app.state.repository.latest_weather()
        if record is None:
            raise HTTPException(status_code=404, detail="Aucune donnée météo ingérée")
        return services.serialize(record)

    @app.get("/api/ingestion", tags=[TAG_OPS], summary="Dernière ingestion réussie")
    def ingestion() -> dict[str, Any]:
        record = app.state.repository.last_ingestion()
        if record is None:
            raise HTTPException(status_code=404, detail="Aucune ingestion réussie")
        return services.serialize(record)

    @app.get("/metrics", include_in_schema=False)
    def prometheus_metrics() -> Response:
        try:
            metrics.update_ingestion_metrics(app.state.repository.last_ingestion())
            metrics.update_dependency("postgres", True)
        except DataUnavailableError:
            metrics.update_dependency("postgres", False)
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


app = create_app()
