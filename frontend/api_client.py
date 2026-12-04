"""Client HTTP du tableau de bord vers l'API FastAPI."""
from __future__ import annotations

from typing import Any

import requests


class ApiError(RuntimeError):
    """L'API a renvoyé une erreur ou n'est pas joignable."""


class ApiClient:
    def __init__(self, base_url: str, timeout: float = 15, session: Any = None):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()

    def get(self, path: str, params: dict[str, Any] | None = None, allow_404: bool = False) -> Any:
        url = f"{self.base_url}{path}"
        try:
            response = self.session.get(url, params=clean_params(params), timeout=self.timeout)
        except requests.RequestException as exc:
            raise ApiError(f"API injoignable ({url}) : {exc}") from exc
        if allow_404 and response.status_code == 404:
            return None
        if response.status_code >= 400:
            detail = _detail(response)
            raise ApiError(f"Erreur API {response.status_code} sur {path} : {detail}")
        return response.json()

    def kpis(self, filters: dict[str, Any]) -> dict[str, Any]:
        return self.get("/api/kpis", filters)

    def vehicles(self, filters: dict[str, Any], limit: int = 20000) -> dict[str, Any]:
        return self.get("/api/vehicles", {**filters, "limit": limit})

    def vehicle(self, vehicle_id: str) -> dict[str, Any] | None:
        return self.get(f"/api/vehicles/{vehicle_id}", allow_404=True)

    def vehicle_types(self) -> list[str]:
        return self.get("/api/vehicle-types")

    def stats(self, name: str, filters: dict[str, Any]) -> list[dict[str, Any]]:
        return self.get(f"/api/stats/{name}", filters)

    def history(self, hours: int) -> dict[str, Any]:
        return self.get("/api/history", {"hours": hours})

    def weather(self) -> dict[str, Any] | None:
        return self.get("/api/weather", allow_404=True)


def clean_params(params: dict[str, Any] | None) -> dict[str, Any]:
    """Supprime les filtres vides et convertit les booléens au format attendu."""
    cleaned: dict[str, Any] = {}
    for key, value in (params or {}).items():
        if value is None or value == "":
            continue
        cleaned[key] = str(value).lower() if isinstance(value, bool) else value
    return cleaned


def _detail(response: Any) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text[:200]
    if isinstance(payload, dict) and "detail" in payload:
        return str(payload["detail"])
    return str(payload)[:200]
