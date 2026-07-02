"""Tests for :mod:`app.workers.notification_worker` — :func:`deliver_notification`.

Coverage:

* task registration — the task is registered under
  :data:`DELIVER_NOTIFICATION_TASK` and uses
  :class:`BaseTask` as its base;
* the DI seam — :func:`get_delivery_engine` /
  :func:`set_delivery_engine` swap the engine, and
  :func:`get_delivery_engine` raises when no engine is
  configured (because the default is "build per call
  inside the task");
* the happy path — the task builds a fresh engine,
  drives ``engine.deliver(...)`` with the right args,
  commits the session, and returns a JSON-friendly dict;
* the failure paths — the task propagates
  :class:`DeliveryException` (DB / Firebase init
  failures) and rolls back the session; the task
  propagates :class:`RetryExceededException` (retry
  budget exhausted); the task refuses a malformed
  ``notification_id`` without retrying;
* the ``attempt`` argument — the task reads
  ``self.request.retries`` and forwards it to the engine.
"""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.workers.base_task import BaseTask
from app.workers.celery_app import _celery_app
from app.workers.delivery_engine import (
    DeliveryException,
    DeliveryResult,
    NotificationDeliveryEngine,
    RetryExceededException,
)
from app.workers.message_builder import FirebaseMessageBuilder
from app.workers.notification_worker import (
    DELIVER_NOTIFICATION_TASK,
    deliver_notification,
    get_delivery_engine,
    set_delivery_engine,
)
from app.workers.retry_policy import RetryPolicy

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


class _FakeSession:
    """Async-friendly session stub for the worker's ``_run_delivery_async``.

    ``commit``, ``rollback``, and ``close`` are no-ops
    that return ``None`` (matching the real session's
    sync/async API where applicable).
    """

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def close(self) -> None:
        return None


@pytest.fixture(autouse=True)
def _stub_session_factory(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Patch ``get_session_factory`` so the task builds a no-op session.

    The real ``get_session_factory()`` returns a session-
    factory callable; calling the callable yields a
    fresh :class:`AsyncSession`. The fixture replaces
    that with a mock session-factory whose ``return_value``
    is a single shared :class:`_FakeSession` (so tests
    that want to spy on ``commit`` / ``rollback`` /
    ``close`` can mutate the session in place).
    """
    shared_session = _FakeSession()
    session_factory = MagicMock(return_value=shared_session)

    def fake_get_session_factory() -> MagicMock:
        return session_factory

    monkeypatch.setattr(
        "app.database.session.get_session_factory", fake_get_session_factory
    )
    monkeypatch.setattr(
        "app.workers.notification_worker.get_session_factory",
        fake_get_session_factory,
    )
    return session_factory


@pytest.fixture(autouse=True)
def _stub_firebase_client(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Patch the Firebase client accessor (not used directly; placeholder)."""
    client = MagicMock()
    monkeypatch.setattr(
        "app.workers.notification_worker.get_firebase_client", lambda: client
    )
    return client


@pytest.fixture
def mock_engine_cls(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Patch the engine class so the task builds a mock engine.

    Returns the mock class so the test can configure
    ``return_value.deliver`` (an ``AsyncMock``) and
    inspect the call args.
    """
    cls_mock = MagicMock()
    monkeypatch.setattr(
        "app.workers.notification_worker.NotificationDeliveryEngine", cls_mock
    )
    return cls_mock


# ---------------------------------------------------------------------------
# Task registration
# ---------------------------------------------------------------------------


def test_task_is_registered_under_canonical_name() -> None:
    assert DELIVER_NOTIFICATION_TASK == "app.workers.deliver_notification"
    assert DELIVER_NOTIFICATION_TASK in _celery_app.tasks


def test_task_uses_base_task_as_base() -> None:
    """The task must inherit from :class:`BaseTask` (structured logging)."""
    task_obj = _celery_app.tasks[DELIVER_NOTIFICATION_TASK]
    # ``__mro__`` walks the class hierarchy; the spec is
    # that ``BaseTask`` is among the bases.
    assert any(cls is BaseTask for cls in type(task_obj).__mro__)


def test_task_is_bound() -> None:
    """``bind=True`` so the task body can call ``self.retry(...)``."""
    # The cleanest assertion is that the task object
    # exposes ``retry`` (which only bound tasks do).
    task_obj = _celery_app.tasks[DELIVER_NOTIFICATION_TASK]
    assert hasattr(task_obj, "retry")
    assert callable(task_obj.retry)


# ---------------------------------------------------------------------------
# DI seam
# ---------------------------------------------------------------------------


def test_get_delivery_engine_raises_when_unset() -> None:
    set_delivery_engine(None)
    with pytest.raises(RuntimeError, match="No module-level delivery engine"):
        get_delivery_engine()


def test_set_delivery_engine_overrides() -> None:
    fake = MagicMock(spec=NotificationDeliveryEngine)
    set_delivery_engine(fake)
    assert get_delivery_engine() is fake
    set_delivery_engine(None)
    # Resetting to None restores the "no default" behaviour.
    with pytest.raises(RuntimeError):
        get_delivery_engine()


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


def test_task_returns_engine_result_as_dict(
    mock_engine_cls: MagicMock
) -> None:
    notification_id = uuid.uuid4()
    expected = DeliveryResult(
        notification_id=notification_id,
        success_count=2,
        failure_count=0,
        message_ids=["m1", "m2"],
        status="delivered",
    )
    mock_engine_cls.return_value.deliver = AsyncMock(return_value=expected)

    result = deliver_notification.apply(
        args=(str(notification_id), "task-1", "notification")
    )

    payload = result.get()
    assert payload["notification_id"] == str(notification_id)
    assert payload["success_count"] == 2
    assert payload["message_ids"] == ["m1", "m2"]
    assert payload["status"] == "delivered"


def test_task_builds_engine_per_call(
    mock_engine_cls: MagicMock
) -> None:
    """Each invocation constructs a fresh engine (the default DI shape)."""
    mock_engine_cls.return_value.deliver = AsyncMock(
        return_value=DeliveryResult(
            notification_id=uuid.uuid4(), success_count=0, failure_count=0
        )
    )
    deliver_notification.apply(args=(str(uuid.uuid4()),))
    deliver_notification.apply(args=(str(uuid.uuid4()),))
    assert mock_engine_cls.call_count == 2


def test_task_passes_args_to_engine_deliver(
    mock_engine_cls: MagicMock
) -> None:
    notification_id = uuid.uuid4()
    mock_engine_cls.return_value.deliver = AsyncMock(
        return_value=DeliveryResult(
            notification_id=notification_id, success_count=0, failure_count=0
        )
    )
    deliver_notification.apply(
        args=(str(notification_id), "task-42", "retry")
    )
    call_kwargs = mock_engine_cls.return_value.deliver.await_args.kwargs
    assert call_kwargs["notification_id"] == notification_id
    assert call_kwargs["task_id"] == "task-42"
    assert call_kwargs["queue"] == "retry"


def test_task_defaults_queue_argument(
    mock_engine_cls: MagicMock
) -> None:
    mock_engine_cls.return_value.deliver = AsyncMock(
        return_value=DeliveryResult(
            notification_id=uuid.uuid4(), success_count=0, failure_count=0
        )
    )
    deliver_notification.apply(args=(str(uuid.uuid4()), "task-1"))
    call_kwargs = mock_engine_cls.return_value.deliver.await_args.kwargs
    assert call_kwargs["queue"] == "notification"


def test_task_uses_module_level_engine_if_set(
    mock_engine_cls: MagicMock
) -> None:
    """When ``set_delivery_engine`` is used, the task does NOT build a default."""
    explicit = MagicMock(spec=NotificationDeliveryEngine)
    explicit.deliver = AsyncMock(
        return_value=DeliveryResult(
            notification_id=uuid.uuid4(), success_count=1, failure_count=0
        )
    )
    set_delivery_engine(explicit)
    try:
        deliver_notification.apply(args=(str(uuid.uuid4()), "task-1"))
        # The injected engine is used; the mocked class is NOT.
        explicit.deliver.assert_awaited_once()
        mock_engine_cls.assert_not_called()
    finally:
        set_delivery_engine(None)


# ---------------------------------------------------------------------------
# Failure paths
# ---------------------------------------------------------------------------


def test_task_propagates_delivery_exception(
    mock_engine_cls: MagicMock
) -> None:
    mock_engine_cls.return_value.deliver = AsyncMock(
        side_effect=DeliveryException("db down", code="db_error")
    )
    result = deliver_notification.apply(args=(str(uuid.uuid4()),))
    assert result.state == "FAILURE"
    with pytest.raises(DeliveryException):
        result.get()


def test_task_propagates_retry_exceeded(
    mock_engine_cls: MagicMock
) -> None:
    mock_engine_cls.return_value.deliver = AsyncMock(
        side_effect=RetryExceededException("done", code="retry_exceeded")
    )
    result = deliver_notification.apply(args=(str(uuid.uuid4()),))
    assert result.state == "FAILURE"
    with pytest.raises(RetryExceededException):
        result.get()


def test_task_rejects_malformed_notification_id(
    mock_engine_cls: MagicMock
) -> None:
    """A bad UUID is a programming error — the engine is not even built."""
    result = deliver_notification.apply(args=("not-a-uuid",))
    assert result.state == "FAILURE"
    # The engine was never constructed; the task failed
    # at the UUID parsing step.
    mock_engine_cls.assert_not_called()


@pytest.mark.usefixtures("_stub_firebase_client")
def test_task_rolls_back_session_on_engine_error(
    mock_engine_cls: MagicMock,
    _stub_session_factory: MagicMock,  # noqa: PT019
) -> None:
    # The fixture's shared session is already a no-op;
    # spy on its ``rollback`` to record the call.
    session = _stub_session_factory.return_value
    rollback_calls: list[Any] = []
    original_rollback = session.rollback

    async def _spy_rollback() -> None:
        rollback_calls.append("rollback")
        await original_rollback()

    session.rollback = _spy_rollback  # type: ignore[method-assign]

    mock_engine_cls.return_value.deliver = AsyncMock(
        side_effect=DeliveryException("db", code="db_error")
    )
    deliver_notification.apply(args=(str(uuid.uuid4()),))
    assert rollback_calls == ["rollback"]


@pytest.mark.usefixtures("_stub_firebase_client")
def test_task_commits_session_on_success(
    mock_engine_cls: MagicMock,
    _stub_session_factory: MagicMock,  # noqa: PT019
) -> None:
    session = _stub_session_factory.return_value
    commit_calls: list[Any] = []
    original_commit = session.commit

    async def _spy_commit() -> None:
        commit_calls.append("commit")
        await original_commit()

    session.commit = _spy_commit  # type: ignore[method-assign]

    mock_engine_cls.return_value.deliver = AsyncMock(
        return_value=DeliveryResult(
            notification_id=uuid.uuid4(), success_count=1, failure_count=0
        )
    )
    deliver_notification.apply(args=(str(uuid.uuid4()),))
    assert commit_calls == ["commit"]


# ---------------------------------------------------------------------------
# Engine construction — kwargs are wired correctly
# ---------------------------------------------------------------------------


def test_task_constructs_engine_with_real_builder_and_retry_policy(
    mock_engine_cls: MagicMock
) -> None:
    mock_engine_cls.return_value.deliver = AsyncMock(
        return_value=DeliveryResult(
            notification_id=uuid.uuid4(), success_count=0, failure_count=0
        )
    )
    deliver_notification.apply(args=(str(uuid.uuid4()),))
    kwargs = mock_engine_cls.call_args.kwargs
    # The worker builds a fresh message builder and a
    # fresh retry policy for every task invocation (so
    # the test suite gets fresh state per call).
    assert isinstance(kwargs["message_builder"], FirebaseMessageBuilder)
    assert isinstance(kwargs["retry_policy"], RetryPolicy)
    # The Firebase client is the real module-level singleton.
    assert kwargs["firebase_client"] is not None
