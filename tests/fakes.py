"""Doublures de test pour PostgreSQL et Cassandra (aucun serveur requis)."""
from __future__ import annotations

from typing import Any


class FakeCursor:
    def __init__(self, conn: "FakeConnection"):
        self.conn = conn
        self.description: list[tuple[str]] = []
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        self.conn.executed.append((sql, params))
        if self.conn.fail_on and self.conn.fail_on in sql:
            raise self.conn.error
        for fragment, (columns, rows) in self.conn.results.items():
            if fragment in sql:
                self.description = [(column,) for column in columns]
                self._rows = list(rows)
                return
        self.description = [("?column?",)]
        self._rows = []

    def executemany(self, sql: str, rows: list[Any]) -> None:
        self.conn.executemany_calls.append((sql, list(rows)))

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._rows


class FakeConnection:
    def __init__(
        self,
        results: dict[str, tuple[list[str], list[tuple[Any, ...]]]] | None = None,
        fail_on: str | None = None,
        error: Exception | None = None,
    ):
        self.results = results or {}
        self.fail_on = fail_on
        self.error = error or RuntimeError("boom")
        self.executed: list[tuple[str, Any]] = []
        self.executemany_calls: list[tuple[str, list[Any]]] = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def close(self) -> None:
        self.closed = True


class FakePrepared:
    def __init__(self, query: str):
        self.query = query
        self.consistency_level: Any = None


class FakeSession:
    def __init__(self, rows: list[Any] | None = None, fail: bool = False):
        self.rows = rows or []
        self.fail = fail
        self.executed: list[tuple[Any, Any]] = []
        self.prepared: list[FakePrepared] = []

    def prepare(self, query: str) -> FakePrepared:
        statement = FakePrepared(query)
        self.prepared.append(statement)
        return statement

    def execute(self, statement: Any, params: Any = None) -> list[Any]:
        if self.fail:
            raise RuntimeError("cassandra down")
        self.executed.append((statement, params))
        return list(self.rows)


class FakeCluster:
    def __init__(self) -> None:
        self.shutdown_called = False

    def shutdown(self) -> None:
        self.shutdown_called = True


class UndefinedTable(Exception):
    """Même nom que l'exception psycopg levée quand une table n'existe pas."""
