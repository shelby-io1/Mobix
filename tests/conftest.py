"""Pytest fixtures: isolated temp database + seeded roles/settings."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="mobix_test_")
os.environ["MOBIX_DATABASE_FILE"] = str(Path(_tmp) / "test.db")
os.environ["MOBIX_LOG_LEVEL"] = "ERROR"

import pytest  # noqa: E402

from app.core.database import create_session, dispose_engine, init_database  # noqa: E402
from app.services.initialization_service import InitializationService  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database():
    init_database()
    with create_session() as session:
        InitializationService(session).initialize()
    yield
    dispose_engine()


@pytest.fixture()
def session(database):
    session = create_session()
    yield session
    session.rollback()
    session.close()
