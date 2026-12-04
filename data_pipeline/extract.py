"""Extraction : réutilise les clients du starter kit, avec ré-essais."""
from __future__ import annotations

import logging
import time
from typing import Any, Callable, TypeVar

from starter.api.dott_api import GBFSError, get_vehicles
from starter.api.weather_api import WeatherAPIError, get_current_weather

logger = logging.getLogger(__name__)

T = TypeVar("T")


class ExtractionError(RuntimeError):
    """Une source n'a pas pu être lue après plusieurs tentatives."""


def with_retries(
    func: Callable[[], T],
    errors: tuple[type[Exception], ...],
    attempts: int = 3,
    backoff_seconds: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Exécute ``func`` avec un backoff exponentiel simple."""
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return func()
        except errors as exc:
            last_error = exc
            logger.warning("Tentative %s/%s échouée : %s", attempt, attempts, exc)
            if attempt < attempts:
                sleep(backoff_seconds * (2 ** (attempt - 1)))
    raise ExtractionError(str(last_error)) from last_error


def extract_vehicles(**retry_kwargs: Any) -> list[dict[str, Any]]:
    return with_retries(get_vehicles, (GBFSError,), **retry_kwargs)


def extract_weather(latitude: float, longitude: float, **retry_kwargs: Any) -> dict[str, Any]:
    return with_retries(
        lambda: get_current_weather(latitude=latitude, longitude=longitude),
        (WeatherAPIError,),
        **retry_kwargs,
    )
