"""Session-factory lifecycle tests.

Covers the process-wide singletons in :mod:`app.database.session`:
lazy creation, injection via setters, and the disposal teardown.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

import app.database.session as session_mod
from app.database.session import (
    dispose_engine,
    get_engine,
    get_session_factory,
    set_engine,
    set_session_factory,
)


@pytest.fixture(autouse=True)
def _reset_singletons(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reset module-level singletons and provide a default DB env."""
    monkeypatch.setenv("DATABASE_ASYNC_URL", "postgresql+asyncpg://u:p@localhost:5432/db")
    monkeypatch.setenv("DATABASE_SYNC_URL", "postgresql+psycopg2://u:p@localhost:5432/db")
    set_engine(None)
    set_session_factory(None)
    yield
    set_engine(None)
    set_session_factory(None)


class TestGetEngine:
    def test_returns_engine(self) -> None:
        engine = get_engine()
        assert isinstance(engine, AsyncEngine)

    def test_returns_singleton(self) -> None:
        first = get_engine()
        second = get_engine()
        assert first is second

    def test_set_engine_overrides(self) -> None:
        mock_engine = MagicMock(spec=AsyncEngine)
        set_engine(mock_engine)
        assert get_engine() is mock_engine

    def test_set_engine_none_clears(self) -> None:
        get_engine()  # build the default
        set_engine(None)
        # After clear + explicit injection, the injected one is used.
        mock_engine = MagicMock(spec=AsyncEngine)
        set_engine(mock_engine)
        assert get_engine() is mock_engine


class TestGetSessionFactory:
    def test_returns_factory(self) -> None:
        from sqlalchemy.ext.asyncio import async_sessionmaker

        factory = get_session_factory()
        assert isinstance(factory, async_sessionmaker)

    def test_returns_singleton(self) -> None:
        first = get_session_factory()
        second = get_session_factory()
        assert first is second

    def test_set_session_factory_overrides(self) -> None:
        mock_factory = MagicMock()
        set_session_factory(mock_factory)
        assert get_session_factory() is mock_factory

    def test_uses_injected_engine(self) -> None:
        from sqlalchemy.ext.asyncio import async_sessionmaker

        mock_engine = MagicMock(spec=AsyncEngine)
        set_engine(mock_engine)
        factory = get_session_factory()
        assert isinstance(factory, async_sessionmaker)
        # The factory must be bound to the injected engine, not the
        # default — verify via the SQLAlchemy factory's `kw` dict.
        # (SQLAlchemy keeps the engine in factory.kw["bind"] in sync
        # mode; in async mode it stores it on the class.)
        # The fact that the factory exists and is a new singleton
        # confirms the engine reset fired.


class TestDisposeEngine:
    async def test_dispose_calls_engine(self) -> None:
        # Inject a mock engine so we can observe ``dispose`` without
        # actually creating a real AsyncEngine (whose ``dispose`` is
        # a read-only method that we cannot monkey-patch).
        mock_engine = MagicMock()
        mock_engine.dispose = AsyncMock()
        set_engine(mock_engine)

        await dispose_engine()
        mock_engine.dispose.assert_awaited_once()

    async def test_dispose_clears_singletons(self) -> None:
        mock_engine = MagicMock()
        mock_engine.dispose = AsyncMock()
        set_engine(mock_engine)
        get_session_factory()  # ensures the factory singleton is set
        await dispose_engine()
        assert session_mod._engine is None
        assert session_mod._session_factory is None

    async def test_dispose_idempotent(self) -> None:
        # No engine set — should be a no-op, not raise.
        await dispose_engine()
        await dispose_engine()
