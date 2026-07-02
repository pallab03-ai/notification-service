"""Dependency-injection tests for :func:`app.database.dependency.get_db`.

The generator must yield a session, roll back on exception, and
always close — exactly once. A mock session is used in place of
a real ``AsyncSession`` so the test does not require PostgreSQL.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import dependency
from app.database.session import set_session_factory


@pytest.fixture
def mock_session() -> AsyncMock:
    session = AsyncMock(spec=AsyncSession)
    session.rollback = AsyncMock()
    session.close = AsyncMock()
    session.commit = AsyncMock()
    return session


@pytest.fixture
def injected_factory(mock_session: AsyncMock) -> MagicMock:
    """Inject a session factory whose ``()`` returns the mock session."""

    def _factory() -> AsyncMock:
        return mock_session

    factory = MagicMock()
    factory.side_effect = _factory
    set_session_factory(factory)  # type: ignore[arg-type]
    return factory


class TestGetDbHappyPath:
    async def test_yields_a_session(self, injected_factory: MagicMock) -> None:
        gen = dependency.get_db()
        session = await gen.__anext__()
        assert isinstance(session, AsyncMock)
        await gen.aclose()

    async def test_does_not_rollback_on_success(
        self,
        injected_factory: MagicMock,
        mock_session: AsyncMock,
    ) -> None:
        gen = dependency.get_db()
        await gen.__anext__()
        await gen.aclose()
        mock_session.rollback.assert_not_awaited()

    async def test_closes_session_on_success(
        self,
        injected_factory: MagicMock,
        mock_session: AsyncMock,
    ) -> None:
        gen = dependency.get_db()
        await gen.__anext__()
        await gen.aclose()
        mock_session.close.assert_awaited_once()


class TestGetDbRollback:
    async def test_rolls_back_on_exception(
        self,
        injected_factory: MagicMock,
        mock_session: AsyncMock,
    ) -> None:
        gen = dependency.get_db()
        await gen.__anext__()

        with pytest.raises(RuntimeError, match="boom"):
            await gen.athrow(RuntimeError("boom"))

        mock_session.rollback.assert_awaited_once()
        mock_session.close.assert_awaited_once()

    async def test_propagates_exception(
        self,
        injected_factory: MagicMock,
    ) -> None:
        gen = dependency.get_db()
        await gen.__anext__()
        with pytest.raises(ValueError, match="bad"):
            await gen.athrow(ValueError("bad"))


class TestGetDbLifecycle:
    async def test_session_closed_even_if_commit_raises(
        self,
        injected_factory: MagicMock,
        mock_session: AsyncMock,
    ) -> None:
        # Simulate a caller that commits and the commit itself raises.
        gen = dependency.get_db()
        session = await gen.__anext__()
        session.commit.side_effect = RuntimeError("commit failed")
        with pytest.raises(RuntimeError, match="commit failed"):
            await session.commit()
        await gen.aclose()
        mock_session.close.assert_awaited_once()

    async def test_factory_called_once(
        self,
        injected_factory: MagicMock,
    ) -> None:
        gen = dependency.get_db()
        await gen.__anext__()
        await gen.aclose()
        assert injected_factory.call_count == 1

    async def test_dependency_is_async_generator(self) -> None:
        gen = dependency.get_db()
        assert hasattr(gen, "__anext__")
        assert hasattr(gen, "athrow")
        assert hasattr(gen, "aclose")
        await gen.aclose()


class TestGetDbWithoutFactory:
    async def test_propagates_factory_error(self, monkeypatch) -> None:
        def _boom() -> None:
            raise RuntimeError("boom")
        monkeypatch.setattr(
            "app.database.dependency.get_session_factory", _boom
        )
        set_session_factory(None)
        # The default factory creation will attempt to build a real
        # engine; the test environment lacks a live database. The
        # dependency is expected to surface the error.
        with pytest.raises(Exception):
            gen = dependency.get_db()
            await gen.__anext__()
