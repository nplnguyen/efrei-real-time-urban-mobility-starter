"""Configuration du pipeline, lue uniquement depuis les variables d'environnement."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


def _hosts(value: str) -> list[str]:
    return [host.strip() for host in value.split(",") if host.strip()]


@dataclass(frozen=True)
class Settings:
    postgres_dsn: str = field(
        default_factory=lambda: _env(
            "POSTGRES_DSN",
            "postgresql://mobility:mobility@localhost:5432/mobility",
        )
    )
    cassandra_hosts: list[str] = field(
        default_factory=lambda: _hosts(_env("CASSANDRA_HOSTS", "localhost"))
    )
    cassandra_port: int = field(default_factory=lambda: int(_env("CASSANDRA_PORT", "9042")))
    cassandra_keyspace: str = field(
        default_factory=lambda: _env("CASSANDRA_KEYSPACE", "mobility")
    )
    cassandra_dc: str = field(default_factory=lambda: _env("CASSANDRA_DC", "dc1"))
    cassandra_replication_factor: int = field(
        default_factory=lambda: int(_env("CASSANDRA_RF", "3"))
    )
    cassandra_write_consistency: str = field(
        default_factory=lambda: _env("CASSANDRA_WRITE_CONSISTENCY", "LOCAL_QUORUM")
    )
    cassandra_enabled: bool = field(
        default_factory=lambda: _env("CASSANDRA_ENABLED", "true").lower() == "true"
    )
    weather_latitude: float = field(
        default_factory=lambda: float(_env("WEATHER_LATITUDE", "48.8566"))
    )
    weather_longitude: float = field(
        default_factory=lambda: float(_env("WEATHER_LONGITUDE", "2.3522"))
    )
    interval_seconds: int = field(
        default_factory=lambda: int(_env("ETL_INTERVAL_SECONDS", "300"))
    )
