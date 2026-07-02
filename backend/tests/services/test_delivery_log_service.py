"""Tests for :mod:`app.services.delivery_log_service` — the production :class:`DeliveryLogService`.

These tests verify:

* the twelve spec methods exist, are async, and return the
  expected types
* business rules: UUID validation, status-enum validation,
  retry-count floor and cap, provider-field length cap,
  soft-delete awareness, state-machine transitions,
  retry-limit enforcement
* exception mapping: SQLAlchemy errors are translated into the
  service-layer hierarchy; repository errors are never leaked
* transaction policy: the service never calls ``commit()``;
  ``flush`` / ``refresh`` / ``rollback`` are wired correctly
* the service satisfies the :class:`DeliveryLogServiceProtocol`
  structurally (the runtime-checkable contract)

The tests use a hand-rolled in-memory ``FakeDeliveryLogRepository``
plus a mocked session, so the whole suite runs without a live
PostgreSQL.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError

from app.models.delivery_log import DeliveryLog, DeliveryStatus
from app.services.delivery_log_service import (
    MAX_RETRY_COUNT,
    DeliveryLogService,
)
from app.services.exceptions import (
    ConflictException,
    InfrastructureException,
    NotFoundException,
    ValidationException,
)
from app.services.interfaces import DeliveryLogServiceProtocol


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


class FakeDeliveryLogRepository:
    """In-memory :class:`DeliveryLogRepository` stand-in.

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
        increment_retry_raises: BaseException | None = None,
    ) -> None:
        self._logs: dict[uuid.UUID, DeliveryLog] = {}
        self._session = session
        self._create_raises = create_raises
        self._soft_delete_raises = soft_delete_raises
        self._increment_retry_raises = increment_retry_raises
        # user_id → set of notification_ids the user owns.
        # The real repo does a SQL JOIN; the fake needs the
        # test to wire the mapping explicitly via
        # ``register_user_notifications``.
        self._notifications_by_user: dict[uuid.UUID, set[uuid.UUID]] = {}

    @property
    def model(self) -> type[DeliveryLog]:
        return DeliveryLog

    async def get_by_id(
        self, delivery_log_id: uuid.UUID
    ) -> DeliveryLog | None:
        return self._logs.get(delivery_log_id)

    async def get_by_notification(
        self,
        notification_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[DeliveryLog]:
        owned = [
            l for l in self._logs.values()
            if l.notification_id == notification_id
        ]
        return owned[skip : skip + limit]

    async def get_by_device(
        self,
        device_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[DeliveryLog]:
        owned = [
            l for l in self._logs.values() if l.device_id == device_id
        ]
        return owned[skip : skip + limit]

    def register_user_notifications(
        self, user_id: uuid.UUID, notification_ids: list[uuid.UUID]
    ) -> None:
        """Test helper: mark these notifications as owned by ``user_id``.

        The real repository performs a SQL JOIN through
        ``notifications.user_id``; the in-memory fake has no
        such join, so the test must declare the mapping
        explicitly. The API tests use this to wire up
        ownership for the ``GET /delivery-logs`` route.
        """
        self._notifications_by_user.setdefault(user_id, set()).update(
            notification_ids
        )

    async def get_by_user(
        self,
        user_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[DeliveryLog]:
        notification_ids = self._notifications_by_user.get(user_id, set())
        owned = [
            l for l in self._logs.values()
            if l.notification_id in notification_ids
        ]
        return owned[skip : skip + limit]

    async def list_failed(
        self, *, skip: int = 0, limit: int = 100
    ) -> list[DeliveryLog]:
        failure_states = {
            DeliveryStatus.FAILED,
            DeliveryStatus.INVALID_TOKEN,
            DeliveryStatus.TIMEOUT,
            DeliveryStatus.EXPIRED,
        }
        failed = [l for l in self._logs.values() if l.status in failure_states]
        return failed[skip : skip + limit]

    async def count(self) -> int:
        return len(self._logs)

    async def create(self, obj: DeliveryLog) -> DeliveryLog:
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
            obj.status = DeliveryStatus.PENDING
        if obj.retry_count is None:
            obj.retry_count = 0
        self._logs[obj.id] = obj
        return obj

    async def delete(self, delivery_log_id: uuid.UUID) -> bool:
        if delivery_log_id in self._logs:
            del self._logs[delivery_log_id]
            return True
        return False

    async def soft_delete(
        self, delivery_log_id: uuid.UUID
    ) -> DeliveryLog | None:
        if self._soft_delete_raises is not None:
            raise self._soft_delete_raises
        existing = self._logs.get(delivery_log_id)
        if existing is None or existing.is_deleted:
            return None
        existing.is_deleted = True
        existing.deleted_at = datetime.now(timezone.utc)
        return existing

    async def increment_retry(
        self, delivery_log_id: uuid.UUID
    ) -> DeliveryLog | None:
        if self._increment_retry_raises is not None:
            raise self._increment_retry_raises
        log = self._logs.get(delivery_log_id)
        if log is None:
            return None
        log.retry_count = log.retry_count + 1
        return log


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def session() -> FakeSession:
    return FakeSession()


@pytest.fixture
def repo(session: FakeSession) -> FakeDeliveryLogRepository:
    return FakeDeliveryLogRepository(session)


@pytest.fixture
def service(
    session: FakeSession, repo: FakeDeliveryLogRepository
) -> DeliveryLogService:
    return DeliveryLogService(repository=repo, session=session)


@pytest.fixture
def make_log() -> Any:
    """Factory: build a live, persisted DeliveryLog with optional overrides."""

    def _make(
        *,
        id: uuid.UUID | None = None,
        notification_id: uuid.UUID | None = None,
        device_id: uuid.UUID | None = None,
        status: DeliveryStatus = DeliveryStatus.PENDING,
        retry_count: int = 0,
        provider_message_id: str | None = None,
        provider_name: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
        attempted_at: datetime | None = None,
        delivered_at: datetime | None = None,
        is_deleted: bool = False,
    ) -> DeliveryLog:
        return DeliveryLog(
            id=id or uuid.uuid4(),
            notification_id=notification_id or uuid.uuid4(),
            device_id=device_id or uuid.uuid4(),
            status=status,
            retry_count=retry_count,
            provider_message_id=provider_message_id,
            provider_name=provider_name,
            error_code=error_code,
            error_message=error_message,
            attempted_at=attempted_at,
            delivered_at=delivered_at,
            is_deleted=is_deleted,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )

    return _make


# ---------------------------------------------------------------------------
# Protocol satisfaction
# ---------------------------------------------------------------------------


def test_delivery_log_service_satisfies_protocol(
    service: DeliveryLogService,
) -> None:
    assert isinstance(service, DeliveryLogServiceProtocol)


def test_delivery_log_service_is_base_service_subclass(
    service: DeliveryLogService,
) -> None:
    from app.services.base import BaseService

    assert isinstance(service, BaseService)


# ---------------------------------------------------------------------------
# create_delivery_log
# ---------------------------------------------------------------------------


async def test_create_delivery_log_happy_path(
    service: DeliveryLogService,
) -> None:
    log = await service.create_delivery_log(
        notification_id=uuid.uuid4(),
        device_id=uuid.uuid4(),
    )
    assert log.status is DeliveryStatus.PENDING
    assert log.retry_count == 0
    assert log.id is not None


async def test_create_delivery_log_with_retry_count(
    service: DeliveryLogService,
) -> None:
    log = await service.create_delivery_log(
        notification_id=uuid.uuid4(),
        device_id=uuid.uuid4(),
        retry_count=2,
    )
    assert log.retry_count == 2


async def test_create_delivery_log_with_provider_fields(
    service: DeliveryLogService,
) -> None:
    log = await service.create_delivery_log(
        notification_id=uuid.uuid4(),
        device_id=uuid.uuid4(),
        provider_message_id="fcm-msg-123",
        provider_name="FCM",
    )
    assert log.provider_message_id == "fcm-msg-123"
    assert log.provider_name == "FCM"


async def test_create_delivery_log_explicit_status(
    service: DeliveryLogService,
) -> None:
    log = await service.create_delivery_log(
        notification_id=uuid.uuid4(),
        device_id=uuid.uuid4(),
        status=DeliveryStatus.SENT,
        provider_message_id="x",
        provider_name="FCM",
    )
    assert log.status is DeliveryStatus.SENT


async def test_create_delivery_log_non_uuid_notification_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.create_delivery_log(
            notification_id="nope",  # type: ignore[arg-type]
            device_id=uuid.uuid4(),
        )
    assert exc_info.value.code == "invalid_notification_id"


async def test_create_delivery_log_non_uuid_device_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.create_delivery_log(
            notification_id=uuid.uuid4(),
            device_id=42,  # type: ignore[arg-type]
        )
    assert exc_info.value.code == "invalid_device_id"


async def test_create_delivery_log_invalid_status_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.create_delivery_log(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            status="sent",  # type: ignore[arg-type]
        )
    assert exc_info.value.code == "invalid_status"


async def test_create_delivery_log_negative_retry_count_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.create_delivery_log(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            retry_count=-1,
        )
    assert exc_info.value.code == "invalid_retry_count"


async def test_create_delivery_log_non_int_retry_count_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.create_delivery_log(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            retry_count="5",  # type: ignore[arg-type]
        )
    assert exc_info.value.code == "invalid_retry_count"


async def test_create_delivery_log_bool_retry_count_raises(
    service: DeliveryLogService,
) -> None:
    """Python ``bool`` is a subclass of ``int``; reject it explicitly."""
    with pytest.raises(ValidationException) as exc_info:
        await service.create_delivery_log(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            retry_count=True,  # type: ignore[arg-type]
        )
    assert exc_info.value.code == "invalid_retry_count"


async def test_create_delivery_log_oversized_retry_count_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.create_delivery_log(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            retry_count=MAX_RETRY_COUNT + 1,
        )
    assert exc_info.value.code == "retry_limit_exceeded"


async def test_create_delivery_log_oversized_provider_name_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.create_delivery_log(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            provider_name="X" * 51,
        )
    assert exc_info.value.code == "provider_name_too_long"


async def test_create_delivery_log_oversized_provider_message_id_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.create_delivery_log(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            provider_message_id="X" * 513,
        )
    assert exc_info.value.code == "provider_message_id_too_long"


async def test_create_delivery_log_oversized_error_code_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.create_delivery_log(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            error_code="X" * 101,
        )
    assert exc_info.value.code == "error_code_too_long"


async def test_create_delivery_log_non_string_provider_name_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.create_delivery_log(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            provider_name=123,  # type: ignore[arg-type]
        )
    assert exc_info.value.code == "invalid_provider_name"


async def test_create_delivery_log_fk_violation_translates_to_conflict(
    session: FakeSession,
) -> None:
    repo = FakeDeliveryLogRepository(
        session,
        create_raises=IntegrityError("INSERT", {}, Exception("fk")),
    )
    service = DeliveryLogService(repository=repo, session=session)
    with pytest.raises(ConflictException) as exc_info:
        await service.create_delivery_log(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
        )
    assert exc_info.value.code == "unknown_notification_or_device"
    session.rollback.assert_awaited_once()


async def test_create_delivery_log_db_error_translates_to_infra(
    session: FakeSession,
) -> None:
    repo = FakeDeliveryLogRepository(
        session,
        create_raises=OperationalError("INSERT", {}, Exception("db down")),
    )
    service = DeliveryLogService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.create_delivery_log(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
        )
    assert exc_info.value.code == "db_error_create_delivery_log"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# get_delivery_log_by_id
# ---------------------------------------------------------------------------


async def test_get_delivery_log_by_id_returns(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log()
    repo._logs[log.id] = log
    found = await service.get_delivery_log_by_id(log.id)
    assert found is not None
    assert found.id == log.id


async def test_get_delivery_log_by_id_returns_none_when_missing(
    service: DeliveryLogService,
) -> None:
    assert await service.get_delivery_log_by_id(uuid.uuid4()) is None


async def test_get_delivery_log_by_id_returns_none_for_soft_deleted(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log(is_deleted=True)
    repo._logs[log.id] = log
    assert await service.get_delivery_log_by_id(log.id) is None


async def test_get_delivery_log_by_id_rejects_non_uuid(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.get_delivery_log_by_id("nope")  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_delivery_log_id"


# ---------------------------------------------------------------------------
# list_notification_logs
# ---------------------------------------------------------------------------


async def test_list_notification_logs_returns_only_for_notification(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    nid = uuid.uuid4()
    a = make_log(notification_id=nid)
    b = make_log(notification_id=nid)
    c = make_log(notification_id=uuid.uuid4())
    for l in (a, b, c):
        repo._logs[l.id] = l
    result = await service.list_notification_logs(nid)
    assert {l.id for l in result} == {a.id, b.id}


async def test_list_notification_logs_filters_soft_deleted(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    nid = uuid.uuid4()
    live = make_log(notification_id=nid)
    gone = make_log(notification_id=nid, is_deleted=True)
    for l in (live, gone):
        repo._logs[l.id] = l
    result = await service.list_notification_logs(nid)
    assert {l.id for l in result} == {live.id}


async def test_list_notification_logs_pagination(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    nid = uuid.uuid4()
    items = [make_log(notification_id=nid) for _ in range(5)]
    for l in items:
        repo._logs[l.id] = l
    page1 = await service.list_notification_logs(nid, skip=0, limit=2)
    page2 = await service.list_notification_logs(nid, skip=2, limit=2)
    assert len(page1) == 2
    assert len(page2) == 2
    assert {l.id for l in page1}.isdisjoint({l.id for l in page2})


async def test_list_notification_logs_rejects_non_uuid(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_notification_logs(123)  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_notification_id"


async def test_list_notification_logs_negative_skip_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_notification_logs(uuid.uuid4(), skip=-1)
    assert exc_info.value.code == "invalid_skip"


async def test_list_notification_logs_zero_limit_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_notification_logs(uuid.uuid4(), limit=0)
    assert exc_info.value.code == "invalid_limit"


# ---------------------------------------------------------------------------
# list_device_logs
# ---------------------------------------------------------------------------


async def test_list_device_logs_returns_only_for_device(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    did = uuid.uuid4()
    a = make_log(device_id=did)
    b = make_log(device_id=did)
    c = make_log(device_id=uuid.uuid4())
    for l in (a, b, c):
        repo._logs[l.id] = l
    result = await service.list_device_logs(did)
    assert {l.id for l in result} == {a.id, b.id}


async def test_list_device_logs_filters_soft_deleted(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    did = uuid.uuid4()
    live = make_log(device_id=did)
    gone = make_log(device_id=did, is_deleted=True)
    for l in (live, gone):
        repo._logs[l.id] = l
    result = await service.list_device_logs(did)
    assert {l.id for l in result} == {live.id}


async def test_list_device_logs_rejects_non_uuid(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_device_logs("nope")  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_device_id"


async def test_list_device_logs_negative_skip_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_device_logs(uuid.uuid4(), skip=-1)
    assert exc_info.value.code == "invalid_skip"


async def test_list_device_logs_zero_limit_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_device_logs(uuid.uuid4(), limit=0)
    assert exc_info.value.code == "invalid_limit"


# ---------------------------------------------------------------------------
# list_user_delivery_logs
# ---------------------------------------------------------------------------


async def test_list_user_delivery_logs_returns_only_for_user(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    user_id = uuid.uuid4()
    notif_id = uuid.uuid4()
    log = make_log(notification_id=notif_id)
    repo._logs[log.id] = log
    repo.register_user_notifications(user_id, [notif_id])

    result = await service.list_user_delivery_logs(user_id)

    assert result == [log]


async def test_list_user_delivery_logs_filters_soft_deleted(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    user_id = uuid.uuid4()
    notif_id = uuid.uuid4()
    live = make_log(notification_id=notif_id, is_deleted=False)
    stale = make_log(notification_id=notif_id, is_deleted=True)
    repo._logs[live.id] = live
    repo._logs[stale.id] = stale
    repo.register_user_notifications(user_id, [notif_id])

    result = await service.list_user_delivery_logs(user_id)

    assert result == [live]


async def test_list_user_delivery_logs_rejects_non_uuid(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_user_delivery_logs("not-a-uuid")  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_user_id"


async def test_list_user_delivery_logs_negative_skip_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_user_delivery_logs(uuid.uuid4(), skip=-1)
    assert exc_info.value.code == "invalid_skip"


async def test_list_user_delivery_logs_zero_limit_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_user_delivery_logs(uuid.uuid4(), limit=0)
    assert exc_info.value.code == "invalid_limit"


async def test_list_user_delivery_logs_pagination(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    user_id = uuid.uuid4()
    notif_id = uuid.uuid4()
    logs = [
        make_log(notification_id=notif_id) for _ in range(5)
    ]
    for l in logs:
        repo._logs[l.id] = l
    repo.register_user_notifications(user_id, [notif_id])

    page1 = await service.list_user_delivery_logs(user_id, skip=0, limit=2)
    page2 = await service.list_user_delivery_logs(user_id, skip=2, limit=2)

    assert len(page1) == 2
    assert len(page2) == 2


# ---------------------------------------------------------------------------
# list_failed_logs
# ---------------------------------------------------------------------------


async def test_list_failed_logs_returns_only_failure_states(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    failed = make_log(status=DeliveryStatus.FAILED)
    invalid_tok = make_log(status=DeliveryStatus.INVALID_TOKEN)
    timeout = make_log(status=DeliveryStatus.TIMEOUT)
    expired = make_log(status=DeliveryStatus.EXPIRED)
    pending = make_log(status=DeliveryStatus.PENDING)
    sent = make_log(status=DeliveryStatus.SENT)
    retried = make_log(status=DeliveryStatus.RETRIED)
    for l in (failed, invalid_tok, timeout, expired, pending, sent, retried):
        repo._logs[l.id] = l
    result = await service.list_failed_logs()
    assert {l.id for l in result} == {
        failed.id, invalid_tok.id, timeout.id, expired.id
    }


async def test_list_failed_logs_filters_soft_deleted(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    live = make_log(status=DeliveryStatus.FAILED)
    gone = make_log(status=DeliveryStatus.FAILED, is_deleted=True)
    for l in (live, gone):
        repo._logs[l.id] = l
    result = await service.list_failed_logs()
    assert {l.id for l in result} == {live.id}


async def test_list_failed_logs_negative_skip_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_failed_logs(skip=-1)
    assert exc_info.value.code == "invalid_skip"


async def test_list_failed_logs_zero_limit_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_failed_logs(limit=0)
    assert exc_info.value.code == "invalid_limit"


# ---------------------------------------------------------------------------
# delivery_log_exists
# ---------------------------------------------------------------------------


async def test_delivery_log_exists_true_for_live(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log()
    repo._logs[log.id] = log
    assert await service.delivery_log_exists(log.id) is True


async def test_delivery_log_exists_false_for_soft_deleted(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log(is_deleted=True)
    repo._logs[log.id] = log
    assert await service.delivery_log_exists(log.id) is False


async def test_delivery_log_exists_false_for_missing(
    service: DeliveryLogService,
) -> None:
    assert await service.delivery_log_exists(uuid.uuid4()) is False


async def test_delivery_log_exists_rejects_non_uuid(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.delivery_log_exists(7)  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_delivery_log_id"


# ---------------------------------------------------------------------------
# count_delivery_logs
# ---------------------------------------------------------------------------


async def test_count_delivery_logs_includes_soft_deleted(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    for i in range(3):
        l = make_log(is_deleted=(i == 0))
        repo._logs[l.id] = l
    assert await service.count_delivery_logs() == 3


async def test_count_delivery_logs_empty(
    service: DeliveryLogService,
) -> None:
    assert await service.count_delivery_logs() == 0


# ---------------------------------------------------------------------------
# update_delivery_status — state machine
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "current,target",
    [
        (DeliveryStatus.PENDING, DeliveryStatus.SENT),
        (DeliveryStatus.PENDING, DeliveryStatus.FAILED),
        (DeliveryStatus.FAILED, DeliveryStatus.RETRIED),
        (DeliveryStatus.RETRIED, DeliveryStatus.SENT),
        (DeliveryStatus.RETRIED, DeliveryStatus.FAILED),
        (DeliveryStatus.RETRIED, DeliveryStatus.INVALID_TOKEN),
        (DeliveryStatus.RETRIED, DeliveryStatus.TIMEOUT),
        (DeliveryStatus.RETRIED, DeliveryStatus.EXPIRED),
    ],
)
async def test_update_delivery_status_valid_transitions(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
    current: DeliveryStatus,
    target: DeliveryStatus,
) -> None:
    log = make_log(status=current)
    repo._logs[log.id] = log
    updated = await service.update_delivery_status(log.id, target)
    assert updated.status is target


@pytest.mark.parametrize(
    "current,target",
    [
        # PENDING cannot go to RETRIED, INVALID_TOKEN, TIMEOUT, EXPIRED
        (DeliveryStatus.PENDING, DeliveryStatus.RETRIED),
        (DeliveryStatus.PENDING, DeliveryStatus.INVALID_TOKEN),
        (DeliveryStatus.PENDING, DeliveryStatus.TIMEOUT),
        (DeliveryStatus.PENDING, DeliveryStatus.EXPIRED),
        # FAILED cannot go to anything but RETRIED
        (DeliveryStatus.FAILED, DeliveryStatus.SENT),
        (DeliveryStatus.FAILED, DeliveryStatus.FAILED),
        (DeliveryStatus.FAILED, DeliveryStatus.INVALID_TOKEN),
        (DeliveryStatus.FAILED, DeliveryStatus.TIMEOUT),
        (DeliveryStatus.FAILED, DeliveryStatus.EXPIRED),
        # RETRIED cannot go to PENDING
        (DeliveryStatus.RETRIED, DeliveryStatus.PENDING),
        (DeliveryStatus.RETRIED, DeliveryStatus.RETRIED),
        # Terminal states cannot go anywhere
        (DeliveryStatus.SENT, DeliveryStatus.FAILED),
        (DeliveryStatus.SENT, DeliveryStatus.RETRIED),
        (DeliveryStatus.INVALID_TOKEN, DeliveryStatus.SENT),
        (DeliveryStatus.INVALID_TOKEN, DeliveryStatus.FAILED),
        (DeliveryStatus.TIMEOUT, DeliveryStatus.SENT),
        (DeliveryStatus.TIMEOUT, DeliveryStatus.RETRIED),
        (DeliveryStatus.EXPIRED, DeliveryStatus.SENT),
        (DeliveryStatus.EXPIRED, DeliveryStatus.FAILED),
    ],
)
async def test_update_delivery_status_invalid_transitions(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
    current: DeliveryStatus,
    target: DeliveryStatus,
) -> None:
    log = make_log(status=current)
    repo._logs[log.id] = log
    with pytest.raises(ValidationException) as exc_info:
        await service.update_delivery_status(log.id, target)
    assert exc_info.value.code == "invalid_status_transition"


async def test_update_delivery_status_invalid_enum_raises(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log()
    repo._logs[log.id] = log
    with pytest.raises(ValidationException) as exc_info:
        await service.update_delivery_status(
            log.id, "sent"  # type: ignore[arg-type]
        )
    assert exc_info.value.code == "invalid_status"


async def test_update_delivery_status_missing_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(NotFoundException) as exc_info:
        await service.update_delivery_status(
            uuid.uuid4(), DeliveryStatus.SENT
        )
    assert exc_info.value.code == "delivery_log_not_found"


async def test_update_delivery_status_soft_deleted_raises(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log(is_deleted=True)
    repo._logs[log.id] = log
    with pytest.raises(NotFoundException):
        await service.update_delivery_status(
            log.id, DeliveryStatus.SENT
        )


async def test_update_delivery_status_rejects_non_uuid(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.update_delivery_status(
            "nope", DeliveryStatus.SENT  # type: ignore[arg-type]
        )
    assert exc_info.value.code == "invalid_delivery_log_id"


async def test_update_delivery_status_db_error_translates_to_infra(
    session: FakeSession,
    make_log: Any,
) -> None:
    log = make_log(status=DeliveryStatus.PENDING)
    repo = FakeDeliveryLogRepository(session)
    repo._logs[log.id] = log
    session.flush.side_effect = OperationalError(
        "UPDATE", {}, Exception("db down")
    )
    service = DeliveryLogService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.update_delivery_status(
            log.id, DeliveryStatus.SENT
        )
    assert exc_info.value.code == "db_error_update_status"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# increment_retry_count
# ---------------------------------------------------------------------------


async def test_increment_retry_count_happy_path(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log(retry_count=2)
    repo._logs[log.id] = log
    updated = await service.increment_retry_count(log.id)
    assert updated.retry_count == 3


async def test_increment_retry_count_from_zero(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log(retry_count=0)
    repo._logs[log.id] = log
    updated = await service.increment_retry_count(log.id)
    assert updated.retry_count == 1


async def test_increment_retry_count_at_cap_raises(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log(retry_count=MAX_RETRY_COUNT)
    repo._logs[log.id] = log
    with pytest.raises(ValidationException) as exc_info:
        await service.increment_retry_count(log.id)
    assert exc_info.value.code == "retry_limit_exceeded"
    # The pre-check must prevent the increment.
    assert log.retry_count == MAX_RETRY_COUNT


async def test_increment_retry_count_above_cap_raises(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    """Defensive: a log with retry_count > MAX (data drift) is also blocked."""
    log = make_log(retry_count=MAX_RETRY_COUNT + 1)
    repo._logs[log.id] = log
    with pytest.raises(ValidationException) as exc_info:
        await service.increment_retry_count(log.id)
    assert exc_info.value.code == "retry_limit_exceeded"


async def test_increment_retry_count_missing_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(NotFoundException) as exc_info:
        await service.increment_retry_count(uuid.uuid4())
    assert exc_info.value.code == "delivery_log_not_found"


async def test_increment_retry_count_soft_deleted_raises(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log(is_deleted=True)
    repo._logs[log.id] = log
    with pytest.raises(NotFoundException):
        await service.increment_retry_count(log.id)


async def test_increment_retry_count_rejects_non_uuid(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.increment_retry_count("nope")  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_delivery_log_id"


async def test_increment_retry_count_db_error_translates_to_infra(
    session: FakeSession,
    make_log: Any,
) -> None:
    log = make_log(retry_count=2)
    repo = FakeDeliveryLogRepository(
        session, increment_retry_raises=OperationalError(
            "UPDATE", {}, Exception("db down")
        )
    )
    repo._logs[log.id] = log
    service = DeliveryLogService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.increment_retry_count(log.id)
    assert exc_info.value.code == "db_error_increment_retry"
    session.rollback.assert_awaited_once()


async def test_increment_retry_count_race_after_live_check_raises(
    session: FakeSession,
    make_log: Any,
) -> None:
    """Defensive: log was live at the check but the increment sees it gone."""

    class _RaceRepo(FakeDeliveryLogRepository):
        async def increment_retry(
            self, delivery_log_id: uuid.UUID
        ) -> DeliveryLog | None:
            return None

    log = make_log()
    repo = _RaceRepo(session)
    repo._logs[log.id] = log
    service = DeliveryLogService(repository=repo, session=session)
    with pytest.raises(NotFoundException) as exc_info:
        await service.increment_retry_count(log.id)
    assert exc_info.value.code == "delivery_log_not_found"


# ---------------------------------------------------------------------------
# mark_sent
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "current",
    [DeliveryStatus.PENDING, DeliveryStatus.RETRIED],
)
async def test_mark_sent_allowed_states(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
    current: DeliveryStatus,
) -> None:
    log = make_log(status=current)
    repo._logs[log.id] = log
    updated = await service.mark_sent(
        log.id,
        provider_message_id="msg-1",
        provider_name="FCM",
    )
    assert updated.status is DeliveryStatus.SENT
    assert updated.provider_message_id == "msg-1"
    assert updated.provider_name == "FCM"
    assert updated.delivered_at is not None


async def test_mark_sent_without_provider_fields(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log(status=DeliveryStatus.PENDING)
    repo._logs[log.id] = log
    updated = await service.mark_sent(log.id)
    assert updated.status is DeliveryStatus.SENT
    assert updated.delivered_at is not None


@pytest.mark.parametrize(
    "current",
    [
        DeliveryStatus.FAILED,
        DeliveryStatus.SENT,
        DeliveryStatus.INVALID_TOKEN,
        DeliveryStatus.TIMEOUT,
        DeliveryStatus.EXPIRED,
    ],
)
async def test_mark_sent_rejects_other_states(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
    current: DeliveryStatus,
) -> None:
    log = make_log(status=current)
    repo._logs[log.id] = log
    with pytest.raises(ValidationException) as exc_info:
        await service.mark_sent(log.id)
    assert exc_info.value.code == "invalid_status_transition"


async def test_mark_sent_oversized_provider_name_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.mark_sent(
            uuid.uuid4(), provider_name="X" * 51
        )
    assert exc_info.value.code == "provider_name_too_long"


async def test_mark_sent_oversized_provider_message_id_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.mark_sent(
            uuid.uuid4(), provider_message_id="X" * 513
        )
    assert exc_info.value.code == "provider_message_id_too_long"


async def test_mark_sent_missing_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(NotFoundException) as exc_info:
        await service.mark_sent(uuid.uuid4())
    assert exc_info.value.code == "delivery_log_not_found"


async def test_mark_sent_soft_deleted_raises(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log(status=DeliveryStatus.PENDING, is_deleted=True)
    repo._logs[log.id] = log
    with pytest.raises(NotFoundException):
        await service.mark_sent(log.id)


async def test_mark_sent_rejects_non_uuid(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.mark_sent("nope")  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_delivery_log_id"


async def test_mark_sent_db_error_translates_to_infra(
    session: FakeSession,
    make_log: Any,
) -> None:
    log = make_log(status=DeliveryStatus.PENDING)
    repo = FakeDeliveryLogRepository(session)
    repo._logs[log.id] = log
    session.flush.side_effect = OperationalError(
        "UPDATE", {}, Exception("db down")
    )
    service = DeliveryLogService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.mark_sent(log.id)
    assert exc_info.value.code == "db_error_mark_sent"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# mark_failed
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "current",
    [DeliveryStatus.PENDING, DeliveryStatus.RETRIED],
)
async def test_mark_failed_allowed_states(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
    current: DeliveryStatus,
) -> None:
    log = make_log(status=current)
    repo._logs[log.id] = log
    updated = await service.mark_failed(
        log.id, error_code="UNREGISTERED", error_message="Token gone"
    )
    assert updated.status is DeliveryStatus.FAILED
    assert updated.error_code == "UNREGISTERED"
    assert updated.error_message == "Token gone"
    assert updated.attempted_at is not None


async def test_mark_failed_without_error_fields(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log(status=DeliveryStatus.PENDING)
    repo._logs[log.id] = log
    updated = await service.mark_failed(log.id)
    assert updated.status is DeliveryStatus.FAILED
    assert updated.attempted_at is not None


@pytest.mark.parametrize(
    "current",
    [
        DeliveryStatus.FAILED,
        DeliveryStatus.SENT,
        DeliveryStatus.INVALID_TOKEN,
        DeliveryStatus.TIMEOUT,
        DeliveryStatus.EXPIRED,
    ],
)
async def test_mark_failed_rejects_other_states(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
    current: DeliveryStatus,
) -> None:
    log = make_log(status=current)
    repo._logs[log.id] = log
    with pytest.raises(ValidationException) as exc_info:
        await service.mark_failed(log.id)
    assert exc_info.value.code == "invalid_status_transition"


async def test_mark_failed_oversized_error_code_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.mark_failed(uuid.uuid4(), error_code="X" * 101)
    assert exc_info.value.code == "error_code_too_long"


async def test_mark_failed_missing_raises(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(NotFoundException) as exc_info:
        await service.mark_failed(uuid.uuid4())
    assert exc_info.value.code == "delivery_log_not_found"


async def test_mark_failed_soft_deleted_raises(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log(status=DeliveryStatus.PENDING, is_deleted=True)
    repo._logs[log.id] = log
    with pytest.raises(NotFoundException):
        await service.mark_failed(log.id)


async def test_mark_failed_rejects_non_uuid(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.mark_failed("nope")  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_delivery_log_id"


async def test_mark_failed_db_error_translates_to_infra(
    session: FakeSession,
    make_log: Any,
) -> None:
    log = make_log(status=DeliveryStatus.PENDING)
    repo = FakeDeliveryLogRepository(session)
    repo._logs[log.id] = log
    session.flush.side_effect = OperationalError(
        "UPDATE", {}, Exception("db down")
    )
    service = DeliveryLogService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.mark_failed(log.id)
    assert exc_info.value.code == "db_error_mark_failed"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# delete_delivery_log
# ---------------------------------------------------------------------------


async def test_delete_delivery_log_soft_deletes_live(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log()
    repo._logs[log.id] = log
    assert await service.delete_delivery_log(log.id) is True
    assert repo._logs[log.id].is_deleted is True


async def test_delete_delivery_log_already_deleted_returns_false(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log(is_deleted=True)
    repo._logs[log.id] = log
    assert await service.delete_delivery_log(log.id) is False


async def test_delete_delivery_log_missing_returns_false(
    service: DeliveryLogService,
) -> None:
    assert await service.delete_delivery_log(uuid.uuid4()) is False


async def test_delete_delivery_log_rejects_non_uuid(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.delete_delivery_log(7)  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_delivery_log_id"


async def test_delete_delivery_log_db_error_translates_to_infra(
    session: FakeSession,
    make_log: Any,
) -> None:
    log = make_log()
    repo = FakeDeliveryLogRepository(
        session, soft_delete_raises=OperationalError(
            "UPDATE", {}, Exception("db down")
        )
    )
    repo._logs[log.id] = log
    service = DeliveryLogService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.delete_delivery_log(log.id)
    assert exc_info.value.code == "db_error_delete_delivery_log"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# execute (abstract seam)
# ---------------------------------------------------------------------------


async def test_execute_raises_not_implemented(
    service: DeliveryLogService,
) -> None:
    with pytest.raises(NotImplementedError, match="typed methods"):
        await service.execute()


# ---------------------------------------------------------------------------
# Soft-delete awareness: end-to-end
# ---------------------------------------------------------------------------


async def test_deleted_log_invisible_to_every_read(
    service: DeliveryLogService,
    make_log: Any,
    repo: FakeDeliveryLogRepository,
) -> None:
    log = make_log()
    repo._logs[log.id] = log
    await service.delete_delivery_log(log.id)

    assert await service.get_delivery_log_by_id(log.id) is None
    assert await service.delivery_log_exists(log.id) is False
    assert all(
        l.id != log.id
        for l in await service.list_notification_logs(log.notification_id)
    )
    assert all(
        l.id != log.id
        for l in await service.list_device_logs(log.device_id)
    )
    with pytest.raises(NotFoundException):
        await service.update_delivery_status(
            log.id, DeliveryStatus.SENT
        )
    with pytest.raises(NotFoundException):
        await service.increment_retry_count(log.id)
    with pytest.raises(NotFoundException):
        await service.mark_sent(log.id)
    with pytest.raises(NotFoundException):
        await service.mark_failed(log.id)


# ---------------------------------------------------------------------------
# Transaction policy: no commit anywhere
# ---------------------------------------------------------------------------


def test_service_source_never_calls_commit() -> None:
    """AST check: the service module never calls ``commit()``."""
    import ast
    import inspect

    from app.services import delivery_log_service

    source = inspect.getsource(delivery_log_service)
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "commit"
        ):
            raise AssertionError(
                f"DeliveryLogService must not call .commit() at line {node.lineno}"
            )
