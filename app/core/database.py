"""SQLite engine, session management and schema initialization.

Foreign keys are enforced via PRAGMA. WAL journal mode improves
concurrency for the desktop app.
"""

from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from ..models.base import Base
from .config import database_url
from .logging_config import get_logger

logger = get_logger(__name__)

_engine: Engine | None = None
_session_maker: sessionmaker | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = create_engine(
            database_url(),
            connect_args={"check_same_thread": False, "timeout": 30},
            future=True,
            # Desktop app: every session uses its own SQLite connection.
            # A capped pool (default 15) would be exhausted once enough
            # long-lived page sessions each hold an open connection.
            poolclass=NullPool,
        )

        @event.listens_for(_engine, "connect")
        def _on_connect(dbapi_connection, connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

        logger.info("SQLite engine created (%s)", database_url())
    return _engine


def get_session_maker() -> sessionmaker:
    global _session_maker
    if _session_maker is None:
        _session_maker = sessionmaker(
            bind=get_engine(),
            expire_on_commit=False,
            autoflush=False,
            future=True,
        )
    return _session_maker


def create_session() -> Session:
    return get_session_maker()()


@contextmanager
def session_scope():
    """Transactional context manager: commit on success, rollback on error."""
    session = create_session()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_database() -> None:
    """Create tables and apply migrations. Safe to call on every startup."""
    # Import all model modules so every table is registered on Base.metadata.
    from .. import models  # noqa: F401

    engine = get_engine()
    logger.info("Creating tables if missing...")
    Base.metadata.create_all(engine)
    from .migrations import run_migrations

    run_migrations(engine)
    logger.info("Database ready.")


def clear_business_data() -> None:
    """Delete all business data while preserving users, roles, permissions,
    settings and schema metadata."""
    _KEEP = {
        "users",
        "roles",
        "permissions",
        "role_permissions",
        "settings",
        "schema_migrations",
    }
    engine = get_engine()
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    with engine.begin() as conn:
        conn.execute(text("PRAGMA foreign_keys = OFF"))
        for table in tables:
            if table not in _KEEP:
                conn.execute(text(f'DELETE FROM "{table}"'))
        conn.execute(text("PRAGMA foreign_keys = ON"))
    logger.info("Business data cleared.")


def dispose_engine() -> None:
    global _engine, _session_maker
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_maker = None
