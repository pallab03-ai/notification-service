"""Health-probe tests for :func:`app.database.health.check_database_health`.

The probe must return ``True`` for a successful round-trip and
``False`` on any error — and it must never surface the underlying
exception to the caller.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import health
from app.database.session import set_session_factory


def _factory_with_session(session: AsyncMock) -> MagicMock:
    """A factory whose ``()`` returns a context-manager-like object that
    yields ``session``."""

    class _CM:
        async def __aenter__(self) -> AsyncMock:
            return session

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

    factory = MagicMock()
    factory.return_value = _CM()
    return factory


class TestHealthy:
    async def test_returns_true_on_success(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        session.execute = AsyncMock(return_value=MagicMock())
        set_session_factory(_factory_with_session(session))

        assert await health.check_database_health() is True

    async def test_uses_select_1(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        session.execute = AsyncMock(return_value=MagicMock())
        set_session_factory(_factory_with_session(session))

        await health.check_database_health()
        session.execute.assert_awaited_once()
        call = session.execute.await_args
        # First positional arg is the statement; it should be a
        # ``text("SELECT 1")`` literal.
        stmt = call.args[0]
        rendered = str(stmt.compile(compile_kwargs={"literal_binds": True}))
        assert "SELECT 1" in rendered.upper()


class TestUnhealthy:
    async def test_returns_false_on_execute_error(self) -> None:
        session = AsyncMock(spec=AsyncSession)
        session.execute = AsyncMock(side_effect=RuntimeError("connection refused"))
        set_session_factory(_factory_with_session(session))

        assert await health.check_database_health() is False

    async def test_returns_false_on_factory_error(self) -> None:
        def _bad_factory() -> None:
            raise RuntimeError("factory init failed")

        factory = MagicMock(side_effect=_bad_factory)
        set_session_factory(factory)  # type: ignore[arg-type]

        assert await health.check_database_health() is False

    async def test_returns_false_when_get_session_factory_raises(self) -> None:
        # The probe must also handle a failure to resolve the factory
        # singleton itself (e.g. DatabaseSettings missing env vars).
        import app.database.health as health_mod
        from app.database.session import set_session_factory

        set_session_factory(None)
        original = health_mod.get_session_factory

        def _explode() -> None:
            raise RuntimeError("no env")

        health_mod.get_session_factory = _explode  # type: ignore[assignment]
        try:
            assert await health.check_database_health() is False
        finally:
            health_mod.get_session_factory = original  # type: ignore[assignment]

    async def test_returns_false_on_aexit_error(self) -> None:
        # If cleanup itself raises, the `async with` re-raises, the
        # outer ``try`` catches it, and the probe returns ``False``.
        # The contract is "never raise"; the test pins that.
        class _BrokenCM:
            async def __aenter__(self) -> AsyncMock:
                session = AsyncMock(spec=AsyncSession)
                session.execute = AsyncMock(return_value=MagicMock())
                return session

            async def __aexit__(self, exc_type, exc, tb) -> None:
                raise RuntimeError("cleanup failed")

        factory = MagicMock(return_value=_BrokenCM())
        set_session_factory(factory)  # type: ignore[arg-type]

        assert await health.check_database_health() is False

    async def test_does_not_leak_exception(self) -> None:
        # The probe must never re-raise the underlying execute error.
        session = AsyncMock(spec=AsyncSession)
        session.execute = AsyncMock(side_effect=ConnectionError("network down"))
        set_session_factory(_factory_with_session(session))

        # If this raises, the test fails — the contract is that the
        # caller only ever sees ``True`` or ``False``.
        result = await health.check_database_health()
        assert result is False
