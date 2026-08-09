"""Minimal versioned migration runner.

A ``schema_migrations`` table records the highest applied version.
Migrate functions run inside the same transaction as the version bump.
For now the initial schema is created with ``Base.metadata.create_all``;
future schema changes are appended here as new versioned steps.
"""

from __future__ import annotations

from typing import Callable

from sqlalchemy import Engine, text

MIGRATIONS: dict[int, Callable] = {}


def register(version: int):
    def decorator(fn: Callable):
        MIGRATIONS[version] = fn
        return fn
    return decorator


def run_migrations(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS schema_migrations "
                "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL "
                "DEFAULT (datetime('now')))"
            )
        )
        current = conn.execute(
            text("SELECT COALESCE(MAX(version), 0) FROM schema_migrations")
        ).scalar()
        for version in sorted(MIGRATIONS):
            if version > current:
                MIGRATIONS[version](conn)
                conn.execute(
                    text("INSERT INTO schema_migrations (version) VALUES (:v)"),
                    {"v": version},
                )


@register(1)
def _initial(conn) -> None:
    # Nothing to do: the initial schema is created by Base.metadata.create_all().
    pass
