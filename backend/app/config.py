"""Configuration de l'API (variables d'environnement uniquement)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ApiSettings:
    app_version: str = field(default_factory=lambda: os.getenv("APP_VERSION", "dev"))
    postgres_dsn: str = field(
        default_factory=lambda: os.getenv(
            "POSTGRES_DSN", "postgresql://mobility:mobility@localhost:5432/mobility"
        )
    )
    cassandra_hosts: list[str] = field(
        default_factory=lambda: [
            host.strip()
            for host in os.getenv("CASSANDRA_HOSTS", "localhost").split(",")
            if host.strip()
        ]
    )
    cassandra_port: int = field(default_factory=lambda: int(os.getenv("CASSANDRA_PORT", "9042")))
    cassandra_keyspace: str = field(
        default_factory=lambda: os.getenv("CASSANDRA_KEYSPACE", "mobility")
    )
    cassandra_dc: str = field(default_factory=lambda: os.getenv("CASSANDRA_DC", "dc1"))
    cassandra_read_consistency: str = field(
        default_factory=lambda: os.getenv("CASSANDRA_READ_CONSISTENCY", "LOCAL_ONE")
    )
