"""Shared fixtures for real-DB integration tests.

These tests run against a real PostgreSQL instance — by default the
local instance on ``localhost:5432`` that the developer provides. The
suite is opt-in (``@pytest.mark.integration``) and does not run as part
of the default ``pytest`` invocation. The developer workflow is:

    1. Provide connection info via ``TEST_DATABASE_URL`` (or the
       ``TEST_DATABASE_*`` env-var family) so the suite can find the
       instance.
    2. Run ``pytest -m integration`` to exercise the real-DB paths.
    3. The default ``pytest`` invocation (no marker) is unchanged: the
       2160 mock-based tests still ship green without Postgres.

Isolation
--------
The ``engine`` fixture creates the schema **once per session** (synchronous
setup via ``asyncio.run``). Each test runs inside a single transaction
that is rolled back at teardown — no TRUNCATE / DROP overhead per test.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

from app.database.config import DatabaseSettings
from sqlalchemy.ext.asyncio import create_async_engine

import app.models  # noqa: F401  - register ORM models on Base.metadata


# ---------------------------------------------------------------------------
# Connection URL
# ---------------------------------------------------------------------------


def _build_test_database_url() -> str:
    """Return the async test-database URL, honouring ``TEST_DATABASE_URL`` first.

    The default falls back to ``DATABASE_ASYNC_URL`` (i.e. the same
    Postgres the app uses). ``tests/integration/_create_test_db.py``
    creates ``push_notifications_test`` on that instance so the
    integration suite has a known-good database to talk to.
    """
    explicit = os.environ.get("TEST_DATABASE_URL")
    if explicit:
        return explicit
    return DatabaseSettings().async_url


def pytest_collection_modifyitems(config, items):
    """Skip every integration test when no real-DB env var is configured.

    The integration suite is opt-in: it runs only when the developer
    sets ``TEST_DATABASE_URL`` (or ``DATABASE_ASYNC_URL``). On a clean
    checkout the default ``pytest`` invocation skips them silently
    rather than erroring out with a connection failure.
    """
    if os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_ASYNC_URL"):
        return
    skip_marker = pytest.mark.skip(
        reason="integration suite requires TEST_DATABASE_URL or DATABASE_ASYNC_URL"
    )
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip_marker)


@pytest.fixture(scope="session")
def database_url() -> str:
    """The async SQLAlchemy URL the integration suite talks to."""
    return _build_test_database_url()


# ---------------------------------------------------------------------------
# Engine + schema (session scope, sync setup)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def engine(database_url: str) -> AsyncEngine:
    """Create the schema once via ``asyncio.run``, then yield an :class:`AsyncEngine` for the suite.

    Uses ``NullPool`` so connections do not survive between pytest-asyncio
    event loops (avoids the Windows asyncpg "Event loop is closed" bug).
    Each test pays the cost of opening one TCP connection — slow only in
    absolute terms, fast relative to a typical CI run.
    """
    from sqlalchemy.pool import NullPool

    from app.database.base import Base

    settings = DatabaseSettings()
    eng = create_async_engine(
        settings.async_url,
        echo=settings.echo,
        connect_args={
            "server_settings": {
                "application_name": settings.application_name,
                "TimeZone": settings.timezone,
                "client_encoding": settings.client_encoding,
                "statement_timeout": str(settings.statement_timeout * 1000),
            },
            "timeout": settings.connect_timeout,
        },
        poolclass=NullPool,
    )

    async def _setup_schema() -> None:
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_setup_schema())
    return eng


@pytest.fixture(scope="session")
def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """A session factory bound to the integration engine."""
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture(scope="session", autouse=True)
def _close_engine_on_session_end(engine: AsyncEngine) -> None:
    """Tear the engine down at the end of the session."""
    yield
    asyncio.run(engine.dispose())


# ---------------------------------------------------------------------------
# Per-test transaction (function scope, async)
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def db_connection(engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """Open a connection and wrap the test in a single rolled-back transaction.

    The connection's outer transaction is rolled back at teardown, which
    discards every change the test made (INSERT / UPDATE / DELETE). The
    next test starts from a clean slate on the same schema.
    """
    async with engine.connect() as connection:
        transaction = await connection.begin()
        try:
            yield connection
        finally:
            await transaction.rollback()


@pytest_asyncio.fixture
async def db_session(db_connection: AsyncConnection) -> AsyncIterator[AsyncSession]:
    """An :class:`AsyncSession` bound to the per-test connection."""
    session = AsyncSession(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )
    try:
        yield session
    finally:
        await session.close()
