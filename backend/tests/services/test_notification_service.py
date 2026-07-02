"""Tests for :mod:`app.services.notification_service` — the production :class:`NotificationService`.

These tests verify:

* the twelve spec methods exist, are async, and return the
  expected types
* business rules: title/body required, enums required,
  schedule / expiry validation, state-machine transitions,
  cancel / expire eligibility, soft-delete awareness
* exception mapping: SQLAlchemy errors are translated into the
  service-layer hierarchy; repository errors are never leaked
* transaction policy: the service never calls ``commit()``;
  ``flush`` / ``refresh`` / ``rollback`` are wired correctly
* the service satisfies the :class:`NotificationServiceProtocol`
  structurally (the runtime-checkable contract)

The tests use a hand-rolled in-memory ``FakeNotificationRepository``
plus a mocked session, so the whole suite runs without a live
PostgreSQL.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError

from app.models.notification import (
    Notification,
    NotificationStatus,
    NotificationType,
    Priority,
)
from app.services.exceptions import (
    ConflictException,
    InfrastructureException,
    NotFoundException,
    ValidationException,
)
from app.services.interfaces import NotificationServiceProtocol
from app.services.notification_service import NotificationService


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeSession:
    """Minimal AsyncSession stand-in.

    The real session is the unit of work; the service interacts
    with it only via ``flush()`` / ``refresh()`` / ``rollback()``
    (and ``begin()``). For the test we just need those four
    methods to be callable, with ``flush`` / ``refresh``
    optionally raising on demand.
    """

    def __init__(self) -> None:
        self.flush = AsyncMock()
        self.refresh = AsyncMock()
        self.rollback = AsyncMock()
        self.begin = MagicMock()


class FakeNotificationRepository:
    """In-memory :class:`NotificationRepository` stand-in.

    Mirrors the real repository's surface (the methods the
    service actually calls) so the service can be exercised
    without a real DB.
    """

    def __init__(
        self,
        session: FakeSession,
        *,
        create_raises: BaseException | None = None,
        soft_delete_raises: BaseException | None = None,
    ) -> None:
        self._notifications: dict[uuid.UUID, Notification] = {}
        self._session = session
        self._create_raises = create_raises
        self._soft_delete_raises = soft_delete_raises

    @property
    def model(self) -> type[Notification]:
        return Notification

    async def get_by_id(
        self, notification_id: uuid.UUID
    ) -> Notification | None:
        return self._notifications.get(notification_id)

    async def get_by_user(
        self,
        user_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[Notification]:
        owned = [
            n for n in self._notifications.values() if n.user_id == user_id
        ]
        return owned[skip : skip + limit]

    async def list_pending(
        self, *, skip: int = 0, limit: int = 100
    ) -> list[Notification]:
        pending = [
            n for n in self._notifications.values()
            if n.status is NotificationStatus.PENDING
        ]
        return pending[skip : skip + limit]

    async def list_scheduled(
        self,
        before: datetime | None = None,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[Notification]:
        cutoff = before or datetime.now(timezone.utc)
        due = [
            n for n in self._notifications.values()
            if n.scheduled_at is not None and n.scheduled_at <= cutoff
        ]
        return due[skip : skip + limit]

    async def update_status(
        self,
        notification_id: uuid.UUID,
        status: NotificationStatus,
    ) -> Notification | None:
        notification = self._notifications.get(notification_id)
        if notification is None:
            return None
        notification.status = status
        return notification

    async def count(self) -> int:
        return len(self._notifications)

    async def create(self, obj: Notification) -> Notification:
        if self._create_raises is not None:
            raise self._create_raises
        if obj.id is None:
            obj.id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        if obj.created_at is None:
            obj.created_at = now
        if obj.updated_at is None:
            obj.updated_at = now
        if obj.status is None:
            obj.status = NotificationStatus.PENDING
        self._notifications[obj.id] = obj
        return obj

    async def delete(self, notification_id: uuid.UUID) -> bool:
        if notification_id in self._notifications:
            del self._notifications[notification_id]
            return True
        return False

    async def soft_delete(
        self, notification_id: uuid.UUID
    ) -> Notification | None:
        if self._soft_delete_raises is not None:
            raise self._soft_delete_raises
        existing = self._notifications.get(notification_id)
        if existing is None or existing.is_deleted:
            return None
        existing.is_deleted = True
        existing.deleted_at = datetime.now(timezone.utc)
        return existing


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def session() -> FakeSession:
    return FakeSession()


@pytest.fixture
def repo(session: FakeSession) -> FakeNotificationRepository:
    return FakeNotificationRepository(session)


@pytest.fixture
def service(
    session: FakeSession, repo: FakeNotificationRepository
) -> NotificationService:
    return NotificationService(repository=repo, session=session)


@pytest.fixture
def make_notification() -> Any:
    """Factory: build a live, persisted Notification with optional overrides."""

    def _make(
        *,
        id: uuid.UUID | None = None,
        user_id: uuid.UUID | None = None,
        title: str = "Hello",
        body: str = "World",
        data_payload: dict[str, Any] | None = None,
        notification_type: NotificationType = NotificationType.TRANSACTIONAL,
        priority: Priority = Priority.NORMAL,
        status: NotificationStatus = NotificationStatus.PENDING,
        scheduled_at: datetime | None = None,
        expires_at: datetime | None = None,
        is_deleted: bool = False,
    ) -> Notification:
        return Notification(
            id=id or uuid.uuid4(),
            user_id=user_id or uuid.uuid4(),
            title=title,
            body=body,
            data_payload=data_payload if data_payload is not None else {},
            notification_type=notification_type,
            priority=priority,
            status=status,
            scheduled_at=scheduled_at,
            expires_at=expires_at,
            is_deleted=is_deleted,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )

    return _make


# ---------------------------------------------------------------------------
# Protocol satisfaction
# ---------------------------------------------------------------------------


def test_notification_service_satisfies_protocol(
    service: NotificationService,
) -> None:
    assert isinstance(service, NotificationServiceProtocol)


def test_notification_service_is_base_service_subclass(
    service: NotificationService,
) -> None:
    from app.services.base import BaseService

    assert isinstance(service, BaseService)


# ---------------------------------------------------------------------------
# create_notification
# ---------------------------------------------------------------------------


async def test_create_notification_happy_path(
    service: NotificationService,
) -> None:
    user_id = uuid.uuid4()
    notification = await service.create_notification(
        user_id=user_id,
        title="Hello",
        body="World",
        notification_type=NotificationType.TRANSACTIONAL,
        priority=Priority.NORMAL,
    )
    assert notification.user_id == user_id
    assert notification.title == "Hello"
    assert notification.body == "World"
    assert notification.notification_type is NotificationType.TRANSACTIONAL
    assert notification.priority is Priority.NORMAL
    assert notification.status is NotificationStatus.PENDING
    assert notification.data_payload == {}
    assert notification.id is not None


async def test_create_notification_strips_title_and_body(
    service: NotificationService,
) -> None:
    notification = await service.create_notification(
        user_id=uuid.uuid4(),
        title="  Padded  ",
        body="\nHello\n",
        notification_type=NotificationType.MARKETING,
        priority=Priority.HIGH,
    )
    assert notification.title == "Padded"
    assert notification.body == "Hello"


async def test_create_notification_preserves_payload(
    service: NotificationService,
) -> None:
    payload = {"action": "open_settings", "id": 42}
    notification = await service.create_notification(
        user_id=uuid.uuid4(),
        title="X",
        body="Y",
        notification_type=NotificationType.SYSTEM,
        priority=Priority.LOW,
        data_payload=payload,
    )
    assert notification.data_payload == payload


async def test_create_notification_with_schedule(
    service: NotificationService,
) -> None:
    when = datetime.now(timezone.utc) + timedelta(hours=1)
    notification = await service.create_notification(
        user_id=uuid.uuid4(),
        title="X",
        body="Y",
        notification_type=NotificationType.CUSTOM,
        priority=Priority.NORMAL,
        scheduled_at=when,
    )
    assert notification.scheduled_at == when


async def test_create_notification_with_schedule_and_expiry(
    service: NotificationService,
) -> None:
    """Both fields set, expires > scheduled — success path of the cross-field check."""
    when = datetime.now(timezone.utc) + timedelta(hours=1)
    notification = await service.create_notification(
        user_id=uuid.uuid4(),
        title="X",
        body="Y",
        notification_type=NotificationType.CUSTOM,
        priority=Priority.NORMAL,
        scheduled_at=when,
        expires_at=when + timedelta(hours=2),
    )
    assert notification.scheduled_at == when
    assert notification.expires_at == when + timedelta(hours=2)


async def test_create_notification_empty_title_raises(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.create_notification(
            user_id=uuid.uuid4(),
            title="",
            body="Y",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.NORMAL,
        )
    assert exc_info.value.code == "empty_title"


async def test_create_notification_whitespace_title_raises(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.create_notification(
            user_id=uuid.uuid4(),
            title="   ",
            body="Y",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.NORMAL,
        )
    assert exc_info.value.code == "empty_title"


async def test_create_notification_empty_body_raises(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.create_notification(
            user_id=uuid.uuid4(),
            title="X",
            body="",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.NORMAL,
        )
    assert exc_info.value.code == "empty_body"


async def test_create_notification_invalid_type_raises(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.create_notification(
            user_id=uuid.uuid4(),
            title="X",
            body="Y",
            notification_type="marketing",  # type: ignore[arg-type]
            priority=Priority.NORMAL,
        )
    assert exc_info.value.code == "invalid_notification_type"


async def test_create_notification_invalid_priority_raises(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.create_notification(
            user_id=uuid.uuid4(),
            title="X",
            body="Y",
            notification_type=NotificationType.SYSTEM,
            priority="high",  # type: ignore[arg-type]
        )
    assert exc_info.value.code == "invalid_priority"


async def test_create_notification_non_uuid_user_raises(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.create_notification(
            user_id="not-a-uuid",  # type: ignore[arg-type]
            title="X",
            body="Y",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.NORMAL,
        )
    assert exc_info.value.code == "invalid_user_id"


async def test_create_notification_scheduled_at_in_past_raises(
    service: NotificationService,
) -> None:
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    with pytest.raises(ValidationException) as exc_info:
        await service.create_notification(
            user_id=uuid.uuid4(),
            title="X",
            body="Y",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.NORMAL,
            scheduled_at=past,
        )
    assert exc_info.value.code == "scheduled_at_in_past"


async def test_create_notification_expires_before_scheduled_raises(
    service: NotificationService,
) -> None:
    when = datetime.now(timezone.utc) + timedelta(hours=2)
    with pytest.raises(ValidationException) as exc_info:
        await service.create_notification(
            user_id=uuid.uuid4(),
            title="X",
            body="Y",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.NORMAL,
            scheduled_at=when,
            expires_at=when - timedelta(minutes=1),
        )
    assert exc_info.value.code == "expires_at_before_scheduled_at"


async def test_create_notification_expires_equal_scheduled_raises(
    service: NotificationService,
) -> None:
    """``expires_at == scheduled_at`` is rejected (``<=`` check)."""
    when = datetime.now(timezone.utc) + timedelta(hours=2)
    with pytest.raises(ValidationException) as exc_info:
        await service.create_notification(
            user_id=uuid.uuid4(),
            title="X",
            body="Y",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.NORMAL,
            scheduled_at=when,
            expires_at=when,
        )
    assert exc_info.value.code == "expires_at_before_scheduled_at"


async def test_create_notification_naive_scheduled_treated_as_utc(
    service: NotificationService,
) -> None:
    """A naive ``scheduled_at`` is treated as UTC (defensive coercion)."""
    when = (datetime.now(timezone.utc) + timedelta(hours=1)).replace(tzinfo=None)
    notification = await service.create_notification(
        user_id=uuid.uuid4(),
        title="X",
        body="Y",
        notification_type=NotificationType.SYSTEM,
        priority=Priority.NORMAL,
        scheduled_at=when,
    )
    assert notification.scheduled_at is not None
    assert notification.scheduled_at.tzinfo is not None


async def test_create_notification_naive_expires_against_naive_scheduled(
    service: NotificationService,
) -> None:
    """Same defensive coercion, exercised on the expires_at branch."""
    now_utc = datetime.now(timezone.utc)
    scheduled = (now_utc + timedelta(hours=2)).replace(tzinfo=None)
    expires = (now_utc + timedelta(hours=1)).replace(tzinfo=None)
    with pytest.raises(ValidationException) as exc_info:
        await service.create_notification(
            user_id=uuid.uuid4(),
            title="X",
            body="Y",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.NORMAL,
            scheduled_at=scheduled,
            expires_at=expires,
        )
    assert exc_info.value.code == "expires_at_before_scheduled_at"


async def test_create_notification_fk_violation_translates_to_conflict(
    session: FakeSession,
) -> None:
    repo = FakeNotificationRepository(
        session,
        create_raises=IntegrityError("INSERT", {}, Exception("fk")),
    )
    service = NotificationService(repository=repo, session=session)
    with pytest.raises(ConflictException) as exc_info:
        await service.create_notification(
            user_id=uuid.uuid4(),
            title="X",
            body="Y",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.NORMAL,
        )
    assert exc_info.value.code == "unknown_user"
    session.rollback.assert_awaited_once()


async def test_create_notification_db_error_translates_to_infra(
    session: FakeSession,
) -> None:
    repo = FakeNotificationRepository(
        session,
        create_raises=OperationalError("INSERT", {}, Exception("db down")),
    )
    service = NotificationService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.create_notification(
            user_id=uuid.uuid4(),
            title="X",
            body="Y",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.NORMAL,
        )
    assert exc_info.value.code == "db_error_create_notification"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# get_notification_by_id
# ---------------------------------------------------------------------------


async def test_get_notification_by_id_returns(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification()
    repo._notifications[n.id] = n
    found = await service.get_notification_by_id(n.id)
    assert found is not None
    assert found.id == n.id


async def test_get_notification_by_id_returns_none_when_missing(
    service: NotificationService,
) -> None:
    assert await service.get_notification_by_id(uuid.uuid4()) is None


async def test_get_notification_by_id_returns_none_for_soft_deleted(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification(is_deleted=True)
    repo._notifications[n.id] = n
    assert await service.get_notification_by_id(n.id) is None


async def test_get_notification_by_id_rejects_non_uuid(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.get_notification_by_id("nope")  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_notification_id"


# ---------------------------------------------------------------------------
# list_user_notifications
# ---------------------------------------------------------------------------


async def test_list_user_notifications_returns_only_owned(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    user_id = uuid.uuid4()
    a = make_notification(user_id=user_id, title="A")
    b = make_notification(user_id=user_id, title="B")
    c = make_notification(user_id=uuid.uuid4(), title="C")
    for n in (a, b, c):
        repo._notifications[n.id] = n
    result = await service.list_user_notifications(user_id)
    assert {n.id for n in result} == {a.id, b.id}


async def test_list_user_notifications_filters_soft_deleted(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    user_id = uuid.uuid4()
    live = make_notification(user_id=user_id, title="live")
    gone = make_notification(user_id=user_id, title="gone", is_deleted=True)
    for n in (live, gone):
        repo._notifications[n.id] = n
    result = await service.list_user_notifications(user_id)
    assert {n.id for n in result} == {live.id}


async def test_list_user_notifications_pagination(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    user_id = uuid.uuid4()
    items = [make_notification(user_id=user_id, title=f"n{i}") for i in range(5)]
    for n in items:
        repo._notifications[n.id] = n
    page1 = await service.list_user_notifications(user_id, skip=0, limit=2)
    page2 = await service.list_user_notifications(user_id, skip=2, limit=2)
    assert len(page1) == 2
    assert len(page2) == 2
    assert {n.id for n in page1}.isdisjoint({n.id for n in page2})


async def test_list_user_notifications_rejects_non_uuid(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_user_notifications(123)  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_user_id"


async def test_list_user_notifications_negative_skip_raises(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_user_notifications(uuid.uuid4(), skip=-1)
    assert exc_info.value.code == "invalid_skip"


async def test_list_user_notifications_zero_limit_raises(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_user_notifications(uuid.uuid4(), limit=0)
    assert exc_info.value.code == "invalid_limit"


# ---------------------------------------------------------------------------
# list_pending_notifications
# ---------------------------------------------------------------------------


async def test_list_pending_returns_only_pending(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    p = make_notification(status=NotificationStatus.PENDING)
    q = make_notification(status=NotificationStatus.QUEUED)
    done = make_notification(status=NotificationStatus.COMPLETED)
    for n in (p, q, done):
        repo._notifications[n.id] = n
    result = await service.list_pending_notifications()
    assert {n.id for n in result} == {p.id}


async def test_list_pending_filters_soft_deleted(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    live = make_notification(status=NotificationStatus.PENDING)
    gone = make_notification(
        status=NotificationStatus.PENDING, is_deleted=True
    )
    for n in (live, gone):
        repo._notifications[n.id] = n
    result = await service.list_pending_notifications()
    assert {n.id for n in result} == {live.id}


async def test_list_pending_negative_skip_raises(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_pending_notifications(skip=-1)
    assert exc_info.value.code == "invalid_skip"


async def test_list_pending_zero_limit_raises(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_pending_notifications(limit=0)
    assert exc_info.value.code == "invalid_limit"


# ---------------------------------------------------------------------------
# list_scheduled_notifications
# ---------------------------------------------------------------------------


async def test_list_scheduled_returns_due(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    future = datetime.now(timezone.utc) + timedelta(hours=1)
    due = make_notification(scheduled_at=past)
    waiting = make_notification(scheduled_at=future)
    immediate = make_notification(scheduled_at=None)
    for n in (due, waiting, immediate):
        repo._notifications[n.id] = n
    result = await service.list_scheduled_notifications()
    assert {n.id for n in result} == {due.id}


async def test_list_scheduled_filters_soft_deleted(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    live = make_notification(scheduled_at=past)
    gone = make_notification(scheduled_at=past, is_deleted=True)
    for n in (live, gone):
        repo._notifications[n.id] = n
    result = await service.list_scheduled_notifications()
    assert {n.id for n in result} == {live.id}


async def test_list_scheduled_negative_skip_raises(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_scheduled_notifications(skip=-1)
    assert exc_info.value.code == "invalid_skip"


async def test_list_scheduled_zero_limit_raises(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_scheduled_notifications(limit=0)
    assert exc_info.value.code == "invalid_limit"


# ---------------------------------------------------------------------------
# notification_exists
# ---------------------------------------------------------------------------


async def test_notification_exists_true_for_live(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification()
    repo._notifications[n.id] = n
    assert await service.notification_exists(n.id) is True


async def test_notification_exists_false_for_soft_deleted(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification(is_deleted=True)
    repo._notifications[n.id] = n
    assert await service.notification_exists(n.id) is False


async def test_notification_exists_false_for_missing(
    service: NotificationService,
) -> None:
    assert await service.notification_exists(uuid.uuid4()) is False


async def test_notification_exists_rejects_non_uuid(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.notification_exists(42)  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_notification_id"


# ---------------------------------------------------------------------------
# count_notifications
# ---------------------------------------------------------------------------


async def test_count_notifications_includes_soft_deleted(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    for i in range(3):
        n = make_notification(
            title=f"n{i}", is_deleted=(i == 0)
        )
        repo._notifications[n.id] = n
    assert await service.count_notifications() == 3


async def test_count_notifications_empty(service: NotificationService) -> None:
    assert await service.count_notifications() == 0


# ---------------------------------------------------------------------------
# update_notification
# ---------------------------------------------------------------------------


async def test_update_notification_changes_title(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification()
    repo._notifications[n.id] = n
    updated = await service.update_notification(n.id, title="New title")
    assert updated.title == "New title"


async def test_update_notification_strips_title(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification()
    repo._notifications[n.id] = n
    updated = await service.update_notification(n.id, title="  Padded  ")
    assert updated.title == "Padded"


async def test_update_notification_changes_multiple_fields(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification()
    repo._notifications[n.id] = n
    when = datetime.now(timezone.utc) + timedelta(hours=1)
    updated = await service.update_notification(
        n.id,
        body="New body",
        data_payload={"k": "v"},
        priority=Priority.HIGH,
        scheduled_at=when,
    )
    assert updated.body == "New body"
    assert updated.data_payload == {"k": "v"}
    assert updated.priority is Priority.HIGH
    assert updated.scheduled_at == when


async def test_update_notification_can_clear_schedule(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    when = datetime.now(timezone.utc) + timedelta(hours=1)
    n = make_notification(scheduled_at=when)
    repo._notifications[n.id] = n
    updated = await service.update_notification(
        n.id, scheduled_at=None
    )
    assert updated.scheduled_at is None


async def test_update_notification_no_changes_returns_unchanged(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification(title="Keep")
    repo._notifications[n.id] = n
    updated = await service.update_notification(n.id)
    assert updated.title == "Keep"


async def test_update_notification_empty_title_raises(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification()
    repo._notifications[n.id] = n
    with pytest.raises(ValidationException) as exc_info:
        await service.update_notification(n.id, title="   ")
    assert exc_info.value.code == "empty_title"


async def test_update_notification_invalid_priority_raises(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification()
    repo._notifications[n.id] = n
    with pytest.raises(ValidationException) as exc_info:
        await service.update_notification(
            n.id, priority="high"  # type: ignore[arg-type]
        )
    assert exc_info.value.code == "invalid_priority"


async def test_update_notification_scheduled_in_past_raises(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification()
    repo._notifications[n.id] = n
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    with pytest.raises(ValidationException) as exc_info:
        await service.update_notification(n.id, scheduled_at=past)
    assert exc_info.value.code == "scheduled_at_in_past"


async def test_update_notification_missing_raises(
    service: NotificationService,
) -> None:
    with pytest.raises(NotFoundException) as exc_info:
        await service.update_notification(uuid.uuid4(), title="X")
    assert exc_info.value.code == "notification_not_found"


async def test_update_notification_soft_deleted_raises(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification(is_deleted=True)
    repo._notifications[n.id] = n
    with pytest.raises(NotFoundException):
        await service.update_notification(n.id, title="X")


async def test_update_notification_rejects_non_uuid(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.update_notification("nope")  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_notification_id"


async def test_update_notification_calls_flush_and_refresh(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
    session: FakeSession,
) -> None:
    n = make_notification()
    repo._notifications[n.id] = n
    await service.update_notification(n.id, title="X")
    session.flush.assert_awaited()
    session.refresh.assert_awaited()


async def test_update_notification_db_error_translates_to_infra(
    session: FakeSession,
    make_notification: Any,
) -> None:
    n = make_notification()
    repo = FakeNotificationRepository(session)
    repo._notifications[n.id] = n
    session.flush.side_effect = OperationalError(
        "UPDATE", {}, Exception("db down")
    )
    service = NotificationService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.update_notification(n.id, title="X")
    assert exc_info.value.code == "db_error_update_notification"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# update_notification_status — state machine
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "current,target",
    [
        (NotificationStatus.PENDING, NotificationStatus.QUEUED),
        (NotificationStatus.QUEUED, NotificationStatus.PROCESSING),
        (NotificationStatus.PROCESSING, NotificationStatus.COMPLETED),
        (NotificationStatus.PROCESSING, NotificationStatus.FAILED),
    ],
)
async def test_update_notification_status_valid_transitions(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
    current: NotificationStatus,
    target: NotificationStatus,
) -> None:
    n = make_notification(status=current)
    repo._notifications[n.id] = n
    updated = await service.update_notification_status(n.id, target)
    assert updated.status is target


@pytest.mark.parametrize(
    "current,target",
    [
        (NotificationStatus.PENDING, NotificationStatus.COMPLETED),
        (NotificationStatus.PENDING, NotificationStatus.FAILED),
        (NotificationStatus.PENDING, NotificationStatus.PROCESSING),
        (NotificationStatus.QUEUED, NotificationStatus.COMPLETED),
        (NotificationStatus.QUEUED, NotificationStatus.FAILED),
        (NotificationStatus.QUEUED, NotificationStatus.PENDING),
        (NotificationStatus.PROCESSING, NotificationStatus.QUEUED),
        (NotificationStatus.PROCESSING, NotificationStatus.PENDING),
        (NotificationStatus.COMPLETED, NotificationStatus.PROCESSING),
        (NotificationStatus.COMPLETED, NotificationStatus.FAILED),
        (NotificationStatus.FAILED, NotificationStatus.PROCESSING),
        (NotificationStatus.FAILED, NotificationStatus.COMPLETED),
        (NotificationStatus.CANCELLED, NotificationStatus.PROCESSING),
        (NotificationStatus.PROCESSING, NotificationStatus.CANCELLED),
    ],
)
async def test_update_notification_status_invalid_transitions(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
    current: NotificationStatus,
    target: NotificationStatus,
) -> None:
    n = make_notification(status=current)
    repo._notifications[n.id] = n
    with pytest.raises(ValidationException) as exc_info:
        await service.update_notification_status(n.id, target)
    assert exc_info.value.code == "invalid_status_transition"


async def test_update_notification_status_invalid_enum_raises(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification()
    repo._notifications[n.id] = n
    with pytest.raises(ValidationException) as exc_info:
        await service.update_notification_status(
            n.id, "queued"  # type: ignore[arg-type]
        )
    assert exc_info.value.code == "invalid_status"


async def test_update_notification_status_missing_raises(
    service: NotificationService,
) -> None:
    with pytest.raises(NotFoundException) as exc_info:
        await service.update_notification_status(
            uuid.uuid4(), NotificationStatus.QUEUED
        )
    assert exc_info.value.code == "notification_not_found"


async def test_update_notification_status_soft_deleted_raises(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification(is_deleted=True)
    repo._notifications[n.id] = n
    with pytest.raises(NotFoundException):
        await service.update_notification_status(
            n.id, NotificationStatus.QUEUED
        )


async def test_update_notification_status_rejects_non_uuid(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.update_notification_status(
            "nope", NotificationStatus.QUEUED  # type: ignore[arg-type]
        )
    assert exc_info.value.code == "invalid_notification_id"


async def test_update_notification_status_db_error_translates_to_infra(
    session: FakeSession,
    make_notification: Any,
) -> None:
    n = make_notification(status=NotificationStatus.PENDING)
    repo = FakeNotificationRepository(session)
    repo._notifications[n.id] = n
    session.flush.side_effect = OperationalError(
        "UPDATE", {}, Exception("db down")
    )
    service = NotificationService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.update_notification_status(
            n.id, NotificationStatus.QUEUED
        )
    assert exc_info.value.code == "db_error_update_status"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# cancel_notification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "current",
    [NotificationStatus.PENDING, NotificationStatus.QUEUED],
)
async def test_cancel_notification_allowed_states(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
    current: NotificationStatus,
) -> None:
    n = make_notification(status=current)
    repo._notifications[n.id] = n
    updated = await service.cancel_notification(n.id)
    assert updated.status is NotificationStatus.CANCELLED


@pytest.mark.parametrize(
    "current",
    [
        NotificationStatus.PROCESSING,
        NotificationStatus.COMPLETED,
        NotificationStatus.FAILED,
        NotificationStatus.CANCELLED,
    ],
)
async def test_cancel_notification_rejects_other_states(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
    current: NotificationStatus,
) -> None:
    n = make_notification(status=current)
    repo._notifications[n.id] = n
    with pytest.raises(ValidationException) as exc_info:
        await service.cancel_notification(n.id)
    assert exc_info.value.code == "not_cancellable"


async def test_cancel_notification_missing_raises(
    service: NotificationService,
) -> None:
    with pytest.raises(NotFoundException) as exc_info:
        await service.cancel_notification(uuid.uuid4())
    assert exc_info.value.code == "notification_not_found"


async def test_cancel_notification_soft_deleted_raises(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification(status=NotificationStatus.PENDING, is_deleted=True)
    repo._notifications[n.id] = n
    with pytest.raises(NotFoundException):
        await service.cancel_notification(n.id)


async def test_cancel_notification_rejects_non_uuid(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.cancel_notification("nope")  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_notification_id"


async def test_cancel_notification_db_error_translates_to_infra(
    session: FakeSession,
    make_notification: Any,
) -> None:
    n = make_notification(status=NotificationStatus.PENDING)
    repo = FakeNotificationRepository(session)
    repo._notifications[n.id] = n
    session.flush.side_effect = OperationalError(
        "UPDATE", {}, Exception("db down")
    )
    service = NotificationService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.cancel_notification(n.id)
    assert exc_info.value.code == "db_error_cancel_notification"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# expire_notification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "current",
    [NotificationStatus.PENDING, NotificationStatus.QUEUED],
)
async def test_expire_notification_allowed_states(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
    current: NotificationStatus,
) -> None:
    n = make_notification(status=current)
    repo._notifications[n.id] = n
    updated = await service.expire_notification(n.id)
    assert updated.status is NotificationStatus.FAILED


@pytest.mark.parametrize(
    "current",
    [
        NotificationStatus.PROCESSING,
        NotificationStatus.COMPLETED,
        NotificationStatus.FAILED,
        NotificationStatus.CANCELLED,
    ],
)
async def test_expire_notification_rejects_other_states(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
    current: NotificationStatus,
) -> None:
    n = make_notification(status=current)
    repo._notifications[n.id] = n
    with pytest.raises(ValidationException) as exc_info:
        await service.expire_notification(n.id)
    assert exc_info.value.code == "not_expirable"


async def test_expire_notification_missing_raises(
    service: NotificationService,
) -> None:
    with pytest.raises(NotFoundException) as exc_info:
        await service.expire_notification(uuid.uuid4())
    assert exc_info.value.code == "notification_not_found"


async def test_expire_notification_soft_deleted_raises(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification(status=NotificationStatus.PENDING, is_deleted=True)
    repo._notifications[n.id] = n
    with pytest.raises(NotFoundException):
        await service.expire_notification(n.id)


async def test_expire_notification_rejects_non_uuid(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.expire_notification("nope")  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_notification_id"


async def test_expire_notification_db_error_translates_to_infra(
    session: FakeSession,
    make_notification: Any,
) -> None:
    n = make_notification(status=NotificationStatus.PENDING)
    repo = FakeNotificationRepository(session)
    repo._notifications[n.id] = n
    session.flush.side_effect = OperationalError(
        "UPDATE", {}, Exception("db down")
    )
    service = NotificationService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.expire_notification(n.id)
    assert exc_info.value.code == "db_error_expire_notification"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# delete_notification
# ---------------------------------------------------------------------------


async def test_delete_notification_soft_deletes_live(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification()
    repo._notifications[n.id] = n
    assert await service.delete_notification(n.id) is True
    assert repo._notifications[n.id].is_deleted is True


async def test_delete_notification_already_deleted_returns_false(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    n = make_notification(is_deleted=True)
    repo._notifications[n.id] = n
    assert await service.delete_notification(n.id) is False


async def test_delete_notification_missing_returns_false(
    service: NotificationService,
) -> None:
    assert await service.delete_notification(uuid.uuid4()) is False


async def test_delete_notification_rejects_non_uuid(
    service: NotificationService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.delete_notification(7)  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_notification_id"


async def test_delete_notification_db_error_translates_to_infra(
    session: FakeSession,
    make_notification: Any,
) -> None:
    n = make_notification()
    repo = FakeNotificationRepository(
        session, soft_delete_raises=OperationalError(
            "UPDATE", {}, Exception("db down")
        )
    )
    repo._notifications[n.id] = n
    service = NotificationService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.delete_notification(n.id)
    assert exc_info.value.code == "db_error_delete_notification"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# execute (abstract seam)
# ---------------------------------------------------------------------------


async def test_execute_raises_not_implemented(
    service: NotificationService,
) -> None:
    with pytest.raises(NotImplementedError, match="typed methods"):
        await service.execute()


# ---------------------------------------------------------------------------
# Soft-delete awareness: end-to-end
# ---------------------------------------------------------------------------


async def test_deleted_notification_invisible_to_every_read(
    service: NotificationService,
    make_notification: Any,
    repo: FakeNotificationRepository,
) -> None:
    user_id = uuid.uuid4()
    n = make_notification(user_id=user_id, title="X")
    repo._notifications[n.id] = n
    await service.delete_notification(n.id)

    assert await service.get_notification_by_id(n.id) is None
    assert await service.notification_exists(n.id) is False
    assert all(
        x.id != n.id
        for x in await service.list_user_notifications(user_id)
    )
    with pytest.raises(NotFoundException):
        await service.update_notification(n.id, title="X")
    with pytest.raises(NotFoundException):
        await service.update_notification_status(
            n.id, NotificationStatus.QUEUED
        )
    with pytest.raises(NotFoundException):
        await service.cancel_notification(n.id)
    with pytest.raises(NotFoundException):
        await service.expire_notification(n.id)


# ---------------------------------------------------------------------------
# Transaction policy: no commit anywhere
# ---------------------------------------------------------------------------


def test_service_source_never_calls_commit() -> None:
    """AST check: the service module never calls ``commit()``."""
    import ast
    import inspect

    from app.services import notification_service

    source = inspect.getsource(notification_service)
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "commit"
        ):
            raise AssertionError(
                f"NotificationService must not call .commit() at line {node.lineno}"
            )
