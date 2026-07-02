"""Tests for :mod:`app.services.base` — the :class:`BaseService` infrastructure.

These tests verify the contract every concrete service inherits:

* the abstract ``execute`` entry point cannot be bypassed
* the optional dependency slots (repository / session / context)
  are exposed as read-only properties and default to ``None``
* the logger is auto-named from the concrete class
* the transaction helpers delegate to the bound session
* the helpers raise a clear error when no session was supplied
"""

from __future__ import annotations

import logging
import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.base import BaseService
from app.services.context import ServiceContext


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


class _FakeService(BaseService[Any]):
    """A minimal concrete service for testing the base."""

    async def execute(self, *args: Any, **kwargs: Any) -> Any:  # type: ignore[override]
        return None


@pytest.fixture
def fake_service() -> _FakeService:
    """A bare service with no dependencies."""
    return _FakeService()


@pytest.fixture
def fake_session() -> AsyncSession:
    """A mocked AsyncSession — every method is an AsyncMock."""
    session = MagicMock(spec=AsyncSession)
    session.flush = AsyncMock()
    session.refresh = AsyncMock()
    session.rollback = AsyncMock()
    session.begin = MagicMock()
    return session


# ---------------------------------------------------------------------------
# Abstract contract
# ---------------------------------------------------------------------------


def test_base_service_cannot_be_instantiated_directly() -> None:
    with pytest.raises(TypeError):
        BaseService()  # type: ignore[abstract]


def test_subclass_without_execute_cannot_be_instantiated() -> None:
    class Incomplete(BaseService[Any]):
        pass

    with pytest.raises(TypeError):
        Incomplete()


def test_subclass_with_execute_can_be_instantiated() -> None:
    class Complete(BaseService[Any]):
        async def execute(self, *args: Any, **kwargs: Any) -> Any:
            return "ok"

    s = Complete()
    assert s is not None


# ---------------------------------------------------------------------------
# Optional dependency slots
# ---------------------------------------------------------------------------


def test_default_repository_is_none(fake_service: _FakeService) -> None:
    assert fake_service.repository is None


def test_default_session_is_none(fake_service: _FakeService) -> None:
    assert fake_service.session is None


def test_default_context_is_none(fake_service: _FakeService) -> None:
    assert fake_service.context is None


def test_repository_slot_accepts_arbitrary_object() -> None:
    """The base does not narrow the repository type — see 3.2+ for typed slots."""
    repo_stub: Any = object()
    s = _FakeService(repository=repo_stub)
    assert s.repository is repo_stub


def test_session_slot_accepts_async_session(fake_session: AsyncSession) -> None:
    s = _FakeService(session=fake_session)
    assert s.session is fake_session


def test_context_slot_accepts_service_context() -> None:
    ctx = ServiceContext()
    s = _FakeService(context=ctx)
    assert s.context is ctx


def test_all_optional_slots_independent() -> None:
    repo: Any = object()
    session = MagicMock(spec=AsyncSession)
    ctx = ServiceContext()
    s = _FakeService(repository=repo, session=session, context=ctx)
    assert s.repository is repo
    assert s.session is session
    assert s.context is ctx


# ---------------------------------------------------------------------------
# Logger
# ---------------------------------------------------------------------------


def test_logger_is_named_after_concrete_class() -> None:
    s = _FakeService()
    assert s.logger.name == _FakeService.__module__ + "." + _FakeService.__name__


def test_logger_returns_a_logger_instance() -> None:
    s = _FakeService()
    assert isinstance(s.logger, logging.Logger)


def test_logger_is_the_same_object_on_repeated_access() -> None:
    s = _FakeService()
    assert s.logger is s.logger


def test_different_subclasses_get_different_loggers() -> None:
    class A(BaseService[Any]):
        async def execute(self, *args: Any, **kwargs: Any) -> Any:
            return None

    class B(BaseService[Any]):
        async def execute(self, *args: Any, **kwargs: Any) -> Any:
            return None

    a, b = A(), B()
    assert a.logger.name != b.logger.name


# ---------------------------------------------------------------------------
# Transaction helpers
# ---------------------------------------------------------------------------


async def test_flush_delegates_to_session(fake_session: AsyncSession) -> None:
    s = _FakeService(session=fake_session)
    await s.flush()
    fake_session.flush.assert_awaited_once_with()


async def test_refresh_delegates_to_session(fake_session: AsyncSession) -> None:
    s = _FakeService(session=fake_session)
    instance = object()
    await s.refresh(instance)
    fake_session.refresh.assert_awaited_once_with(instance)


async def test_rollback_delegates_to_session(fake_session: AsyncSession) -> None:
    s = _FakeService(session=fake_session)
    await s.rollback()
    fake_session.rollback.assert_awaited_once_with()


def test_begin_returns_context_manager_from_session(
    fake_session: AsyncSession,
) -> None:
    s = _FakeService(session=fake_session)
    sentinel = MagicMock(name="session.begin()")
    fake_session.begin.return_value = sentinel
    assert s.begin() is sentinel
    fake_session.begin.assert_called_once_with()


# ---------------------------------------------------------------------------
# Transaction helpers - missing session
# ---------------------------------------------------------------------------


async def test_flush_without_session_raises() -> None:
    s = _FakeService()
    with pytest.raises(RuntimeError, match="AsyncSession"):
        await s.flush()


async def test_refresh_without_session_raises() -> None:
    s = _FakeService()
    with pytest.raises(RuntimeError, match="AsyncSession"):
        await s.refresh(object())


async def test_rollback_without_session_raises() -> None:
    s = _FakeService()
    with pytest.raises(RuntimeError, match="AsyncSession"):
        await s.rollback()


def test_begin_without_session_raises() -> None:
    s = _FakeService()
    with pytest.raises(RuntimeError, match="AsyncSession"):
        s.begin()


# ---------------------------------------------------------------------------
# Command-pattern entry point
# ---------------------------------------------------------------------------


async def test_execute_is_callable_on_subclass() -> None:
    captured: dict[str, Any] = {}

    class Recorder(BaseService[Any]):
        async def execute(self, *args: Any, **kwargs: Any) -> Any:  # type: ignore[override]
            captured["args"] = args
            captured["kwargs"] = kwargs
            return "result"

    s = Recorder()
    out = await s.execute(1, 2, three=4)
    assert out == "result"
    assert captured["args"] == (1, 2)
    assert captured["kwargs"] == {"three": 4}


# ---------------------------------------------------------------------------
# Service is part of the Service Protocol family
# ---------------------------------------------------------------------------


def test_concrete_service_satisfies_service_protocol() -> None:
    from app.interfaces.service import Service

    assert isinstance(_FakeService(), Service)
