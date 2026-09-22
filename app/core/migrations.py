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


@register(2)
def _customer_store_credit(conn) -> None:
    """Add the store-credit balance column to customers (phase 8).

    Fresh databases already have the column via ``create_all``; this
    migration only patches older databases that predate the model change.
    """
    columns = [
        row[1]
        for row in conn.execute(text("PRAGMA table_info(customers)")).fetchall()
    ]
    if "store_credit" not in columns:
        conn.execute(
            text(
                "ALTER TABLE customers ADD COLUMN store_credit NUMERIC(14, 2) "
                "NOT NULL DEFAULT 0"
            )
        )


@register(3)
def _repair_profit_columns(conn) -> None:
    """Add other-cost and profit columns to repairs (phase 9).

    Idempotent: fresh databases get the columns from ``create_all``.
    """
    columns = [
        row[1]
        for row in conn.execute(text("PRAGMA table_info(repairs)")).fetchall()
    ]
    if "other_costs" not in columns:
        conn.execute(
            text(
                "ALTER TABLE repairs ADD COLUMN other_costs NUMERIC(14, 2) "
                "NOT NULL DEFAULT 0"
            )
        )
    if "profit" not in columns:
        conn.execute(
            text(
                "ALTER TABLE repairs ADD COLUMN profit NUMERIC(14, 2) "
                "NOT NULL DEFAULT 0"
            )
        )


@register(4)
def _sale_change_column(conn) -> None:
    """Add the change-given column to sales (checkout change / receipt).

    Idempotent: fresh databases get the column from ``create_all``.
    """
    columns = [
        row[1]
        for row in conn.execute(text("PRAGMA table_info(sales)")).fetchall()
    ]
    if "change" not in columns:
        conn.execute(
            text(
                "ALTER TABLE sales ADD COLUMN change NUMERIC(14, 2) "
                "NOT NULL DEFAULT 0"
            )
        )


@register(5)
def _return_warranty_deduction(conn) -> None:
    """Add warranty_deduction column to returns.

    Tracks the amount deducted when a product is returned after warranty expiry.
    Idempotent: fresh databases get the column from ``create_all``.
    """
    columns = [
        row[1]
        for row in conn.execute(text("PRAGMA table_info(returns)")).fetchall()
    ]
    if "warranty_deduction" not in columns:
        conn.execute(
            text(
                "ALTER TABLE returns ADD COLUMN warranty_deduction NUMERIC(14, 2) "
                "NOT NULL DEFAULT 0"
            )
        )
