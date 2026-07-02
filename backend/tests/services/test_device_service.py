"""Tests for :mod:`app.services.device_service` — the production :class:`DeviceService`.

These tests verify:

* the twelve spec methods exist, are async, and return the
  expected types
* business rules: token uniqueness, platform validation, required
  fields, soft-delete awareness, token-reuse policy
* exception mapping: SQLAlchemy errors are translated into the
  service-layer hierarchy; repository errors are never leaked
* transaction policy: the service never calls ``commit()``;
  ``flush`` / ``refresh`` / ``rollback`` are wired correctly
* the service satisfies the :class:`DeviceServiceProtocol`
  structurally (the runtime-checkable contract)

The tests use a hand-rolled in-memory ``FakeDeviceRepository``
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

from app.models.device import Device, Platform
from app.services.device_service import DeviceService
from app.services.exceptions import (
    ConflictException,
    InfrastructureException,
    NotFoundException,
    ValidationException,
)
from app.services.interfaces import DeviceServiceProtocol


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


class FakeDeviceRepository:
    """In-memory :class:`DeviceRepository` stand-in.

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
        update_last_seen_raises: BaseException | None = None,
    ) -> None:
        self._devices: dict[uuid.UUID, Device] = {}
        self._session = session
        self._create_raises = create_raises
        self._soft_delete_raises = soft_delete_raises
        self._update_last_seen_raises = update_last_seen_raises

    @property
    def model(self) -> type[Device]:
        return Device

    async def get_by_id(self, device_id: uuid.UUID) -> Device | None:
        return self._devices.get(device_id)

    async def get_by_token(self, token: str) -> Device | None:
        for d in self._devices.values():
            if d.device_token == token:
                return d
        return None

    async def get_by_user(
        self,
        user_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[Device]:
        owned = [d for d in self._devices.values() if d.user_id == user_id]
        return owned[skip : skip + limit]

    async def count(self) -> int:
        return len(self._devices)

    async def create(self, obj: Device) -> Device:
        if self._create_raises is not None:
            raise self._create_raises
        if obj.id is None:
            obj.id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        if obj.created_at is None:
            obj.created_at = now
        if obj.updated_at is None:
            obj.updated_at = now
        self._devices[obj.id] = obj
        return obj

    async def delete(self, device_id: uuid.UUID) -> bool:
        if device_id in self._devices:
            del self._devices[device_id]
            return True
        return False

    async def soft_delete(
        self, device_id: uuid.UUID
    ) -> Device | None:
        if self._soft_delete_raises is not None:
            raise self._soft_delete_raises
        existing = self._devices.get(device_id)
        if existing is None or existing.is_deleted:
            return None
        existing.is_deleted = True
        existing.deleted_at = datetime.now(timezone.utc)
        return existing

    async def update_last_seen(
        self, device_id: uuid.UUID, when: datetime
    ) -> Device | None:
        if self._update_last_seen_raises is not None:
            raise self._update_last_seen_raises
        device = self._devices.get(device_id)
        if device is None:
            return None
        device.last_seen = when
        return device


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def session() -> FakeSession:
    return FakeSession()


@pytest.fixture
def repo(session: FakeSession) -> FakeDeviceRepository:
    return FakeDeviceRepository(session)


@pytest.fixture
def service(
    session: FakeSession, repo: FakeDeviceRepository
) -> DeviceService:
    return DeviceService(repository=repo, session=session)


@pytest.fixture
def make_device() -> Any:
    """Factory: build a live, persisted Device with optional overrides."""

    def _make(
        *,
        id: uuid.UUID | None = None,
        user_id: uuid.UUID | None = None,
        device_token: str = "fcm-token-abc",
        platform: Platform = Platform.ANDROID,
        device_name: str | None = "Phone",
        device_model: str | None = "Pixel 8",
        os_version: str | None = "Android 14",
        app_version: str | None = "1.0.0",
        is_active: bool = True,
        is_deleted: bool = False,
    ) -> Device:
        return Device(
            id=id or uuid.uuid4(),
            user_id=user_id or uuid.uuid4(),
            device_token=device_token,
            platform=platform,
            device_name=device_name,
            device_model=device_model,
            os_version=os_version,
            app_version=app_version,
            is_active=is_active,
            is_deleted=is_deleted,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )

    return _make


# ---------------------------------------------------------------------------
# Protocol satisfaction
# ---------------------------------------------------------------------------


def test_device_service_satisfies_protocol(service: DeviceService) -> None:
    assert isinstance(service, DeviceServiceProtocol)


def test_device_service_is_base_service_subclass(service: DeviceService) -> None:
    from app.services.base import BaseService

    assert isinstance(service, BaseService)


# ---------------------------------------------------------------------------
# register_device
# ---------------------------------------------------------------------------


async def test_register_device_happy_path(service: DeviceService) -> None:
    user_id = uuid.uuid4()
    device = await service.register_device(
        user_id=user_id,
        device_token="fcm-abc",
        platform=Platform.ANDROID,
        device_name="Pixel",
    )
    assert device.user_id == user_id
    assert device.device_token == "fcm-abc"
    assert device.platform is Platform.ANDROID
    assert device.device_name == "Pixel"
    assert device.is_active is True
    assert device.id is not None


async def test_register_device_returns_existing_for_same_user(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    user_id = uuid.uuid4()
    existing = make_device(
        user_id=user_id, device_token="fcm-shared", is_deleted=False
    )
    repo._devices[existing.id] = existing

    result = await service.register_device(
        user_id=user_id, device_token="fcm-shared", platform=Platform.ANDROID
    )
    assert result.id == existing.id
    assert len(repo._devices) == 1


async def test_register_device_reassigns_token_from_other_user(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    """When a new user registers with an existing live token, reassign it."""
    existing = make_device(device_token="fcm-claimed", is_deleted=False)
    repo._devices[existing.id] = existing

    new_user = uuid.uuid4()
    result = await service.register_device(
        user_id=new_user,
        device_token="fcm-claimed",
        platform=Platform.IOS,
    )
    assert result.id == existing.id
    assert result.user_id == new_user
    assert result.device_token == "fcm-claimed"
    assert result.is_active is True


async def test_register_device_recycles_soft_deleted_token(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    """Spec: 'If device is soft deleted, ... Otherwise create a new device.'

    The tombstone row is hard-deleted and a fresh row is
    inserted so the new device can take over the token.
    """
    old_user = uuid.uuid4()
    stale = make_device(
        user_id=old_user,
        device_token="fcm-recycle",
        is_deleted=True,
    )
    repo._devices[stale.id] = stale

    new_user = uuid.uuid4()
    result = await service.register_device(
        user_id=new_user,
        device_token="fcm-recycle",
        platform=Platform.IOS,
    )
    assert result.user_id == new_user
    assert result.device_token == "fcm-recycle"
    assert result.id != stale.id
    assert stale.id not in repo._devices


async def test_register_device_strips_token_whitespace(
    service: DeviceService,
) -> None:
    device = await service.register_device(
        user_id=uuid.uuid4(),
        device_token="  fcm-spaced  ",
        platform=Platform.ANDROID,
    )
    assert device.device_token == "fcm-spaced"


async def test_register_device_empty_token_raises(
    service: DeviceService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.register_device(
            user_id=uuid.uuid4(),
            device_token="",
            platform=Platform.ANDROID,
        )
    assert exc_info.value.code == "empty_device_token"


async def test_register_device_whitespace_token_raises(
    service: DeviceService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.register_device(
            user_id=uuid.uuid4(),
            device_token="   ",
            platform=Platform.ANDROID,
        )
    assert exc_info.value.code == "empty_device_token"


async def test_register_device_invalid_platform_raises(
    service: DeviceService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.register_device(
            user_id=uuid.uuid4(),
            device_token="fcm-x",
            platform="android",  # type: ignore[arg-type]
        )
    assert exc_info.value.code == "invalid_platform"


async def test_register_device_non_uuid_user_raises(
    service: DeviceService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.register_device(
            user_id="not-a-uuid",  # type: ignore[arg-type]
            device_token="fcm-x",
            platform=Platform.ANDROID,
        )
    assert exc_info.value.code == "invalid_user_id"


async def test_register_device_integrity_error_translates_to_conflict(
    session: FakeSession,
) -> None:
    repo = FakeDeviceRepository(
        session,
        create_raises=IntegrityError("INSERT", {}, Exception("dup")),
    )
    service = DeviceService(repository=repo, session=session)
    with pytest.raises(ConflictException) as exc_info:
        await service.register_device(
            user_id=uuid.uuid4(),
            device_token="fcm-x",
            platform=Platform.ANDROID,
        )
    assert exc_info.value.code == "duplicate_device_token"
    session.rollback.assert_awaited_once()


async def test_register_device_db_error_translates_to_infra(
    session: FakeSession,
) -> None:
    repo = FakeDeviceRepository(
        session,
        create_raises=OperationalError("INSERT", {}, Exception("db down")),
    )
    service = DeviceService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.register_device(
            user_id=uuid.uuid4(),
            device_token="fcm-x",
            platform=Platform.ANDROID,
        )
    assert exc_info.value.code == "db_error_register_device"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# get_device_by_id
# ---------------------------------------------------------------------------


async def test_get_device_by_id_returns_device(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device()
    repo._devices[d.id] = d
    found = await service.get_device_by_id(d.id)
    assert found is not None
    assert found.id == d.id


async def test_get_device_by_id_returns_none_when_missing(
    service: DeviceService,
) -> None:
    assert await service.get_device_by_id(uuid.uuid4()) is None


async def test_get_device_by_id_returns_none_for_soft_deleted(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(is_deleted=True)
    repo._devices[d.id] = d
    assert await service.get_device_by_id(d.id) is None


async def test_get_device_by_id_rejects_non_uuid(
    service: DeviceService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.get_device_by_id("nope")  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_device_id"


# ---------------------------------------------------------------------------
# get_device_by_token
# ---------------------------------------------------------------------------


async def test_get_device_by_token_returns_device(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(device_token="fcm-1")
    repo._devices[d.id] = d
    found = await service.get_device_by_token("fcm-1")
    assert found is not None
    assert found.id == d.id


async def test_get_device_by_token_strips_whitespace(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(device_token="fcm-1")
    repo._devices[d.id] = d
    found = await service.get_device_by_token("  fcm-1  ")
    assert found is not None


async def test_get_device_by_token_returns_none_when_missing(
    service: DeviceService,
) -> None:
    assert await service.get_device_by_token("missing") is None


async def test_get_device_by_token_returns_none_for_soft_deleted(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(device_token="fcm-1", is_deleted=True)
    repo._devices[d.id] = d
    assert await service.get_device_by_token("fcm-1") is None


async def test_get_device_by_token_empty_raises(
    service: DeviceService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.get_device_by_token("")
    assert exc_info.value.code == "empty_device_token"


# ---------------------------------------------------------------------------
# list_user_devices
# ---------------------------------------------------------------------------


async def test_list_user_devices_returns_only_owned(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    user_id = uuid.uuid4()
    other_id = uuid.uuid4()
    a = make_device(user_id=user_id, device_token="t1")
    b = make_device(user_id=user_id, device_token="t2")
    c = make_device(user_id=other_id, device_token="t3")
    for d in (a, b, c):
        repo._devices[d.id] = d
    result = await service.list_user_devices(user_id)
    assert {d.id for d in result} == {a.id, b.id}


async def test_list_user_devices_filters_soft_deleted(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    user_id = uuid.uuid4()
    live = make_device(user_id=user_id, device_token="t1")
    gone = make_device(
        user_id=user_id, device_token="t2", is_deleted=True
    )
    for d in (live, gone):
        repo._devices[d.id] = d
    result = await service.list_user_devices(user_id)
    assert {d.id for d in result} == {live.id}


async def test_list_user_devices_includes_inactive(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    user_id = uuid.uuid4()
    inactive = make_device(
        user_id=user_id, device_token="t1", is_active=False
    )
    repo._devices[inactive.id] = inactive
    result = await service.list_user_devices(user_id)
    assert {d.id for d in result} == {inactive.id}


async def test_list_user_devices_pagination(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    user_id = uuid.uuid4()
    devices = [
        make_device(user_id=user_id, device_token=f"t{i}")
        for i in range(5)
    ]
    for d in devices:
        repo._devices[d.id] = d
    page1 = await service.list_user_devices(user_id, skip=0, limit=2)
    page2 = await service.list_user_devices(user_id, skip=2, limit=2)
    assert len(page1) == 2
    assert len(page2) == 2
    assert {d.id for d in page1}.isdisjoint({d.id for d in page2})


async def test_list_user_devices_rejects_non_uuid(
    service: DeviceService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_user_devices(123)  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_user_id"


async def test_list_user_devices_negative_skip_raises(
    service: DeviceService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_user_devices(uuid.uuid4(), skip=-1)
    assert exc_info.value.code == "invalid_skip"


async def test_list_user_devices_zero_limit_raises(
    service: DeviceService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.list_user_devices(uuid.uuid4(), limit=0)
    assert exc_info.value.code == "invalid_limit"


# ---------------------------------------------------------------------------
# device_exists
# ---------------------------------------------------------------------------


async def test_device_exists_true_for_live(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device()
    repo._devices[d.id] = d
    assert await service.device_exists(d.id) is True


async def test_device_exists_false_for_soft_deleted(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(is_deleted=True)
    repo._devices[d.id] = d
    assert await service.device_exists(d.id) is False


async def test_device_exists_false_for_missing(
    service: DeviceService,
) -> None:
    assert await service.device_exists(uuid.uuid4()) is False


async def test_device_exists_rejects_non_uuid(
    service: DeviceService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.device_exists(42)  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_device_id"


# ---------------------------------------------------------------------------
# count_devices
# ---------------------------------------------------------------------------


async def test_count_devices_includes_soft_deleted(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    for i in range(3):
        d = make_device(
            device_token=f"t{i}", is_deleted=(i == 0)
        )
        repo._devices[d.id] = d
    assert await service.count_devices() == 3


async def test_count_devices_empty(service: DeviceService) -> None:
    assert await service.count_devices() == 0


# ---------------------------------------------------------------------------
# update_device
# ---------------------------------------------------------------------------


async def test_update_device_changes_device_name(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device()
    repo._devices[d.id] = d
    updated = await service.update_device(
        d.id, device_name="New Name"
    )
    assert updated.device_name == "New Name"


async def test_update_device_changes_multiple_fields(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device()
    repo._devices[d.id] = d
    updated = await service.update_device(
        d.id,
        device_name="X",
        device_model="iPhone 15",
        os_version="iOS 17",
        app_version="2.0",
        is_active=False,
    )
    assert updated.device_name == "X"
    assert updated.device_model == "iPhone 15"
    assert updated.os_version == "iOS 17"
    assert updated.app_version == "2.0"
    assert updated.is_active is False


async def test_update_device_no_changes_returns_unchanged(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(device_name="Phone")
    repo._devices[d.id] = d
    updated = await service.update_device(d.id)
    assert updated.device_name == "Phone"
    assert updated.user_id == d.user_id


async def test_update_device_missing_raises(
    service: DeviceService,
) -> None:
    with pytest.raises(NotFoundException) as exc_info:
        await service.update_device(uuid.uuid4(), device_name="X")
    assert exc_info.value.code == "device_not_found"


async def test_update_device_soft_deleted_raises(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(is_deleted=True)
    repo._devices[d.id] = d
    with pytest.raises(NotFoundException) as exc_info:
        await service.update_device(d.id, device_name="X")
    assert exc_info.value.code == "device_not_found"


async def test_update_device_rejects_non_uuid(
    service: DeviceService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.update_device("nope")  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_device_id"


async def test_update_device_calls_flush_and_refresh(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
    session: FakeSession,
) -> None:
    d = make_device()
    repo._devices[d.id] = d
    await service.update_device(d.id, device_name="X")
    session.flush.assert_awaited()
    session.refresh.assert_awaited()


async def test_update_device_db_error_translates_to_infra(
    session: FakeSession,
    make_device: Any,
) -> None:
    d = make_device()
    repo = FakeDeviceRepository(session)
    repo._devices[d.id] = d
    session.flush.side_effect = OperationalError(
        "UPDATE", {}, Exception("db down")
    )
    service = DeviceService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.update_device(d.id, device_name="X")
    assert exc_info.value.code == "db_error_update_device"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# update_device_token
# ---------------------------------------------------------------------------


async def test_update_device_token_happy_path(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(device_token="fcm-old")
    repo._devices[d.id] = d
    updated = await service.update_device_token(d.id, "fcm-new")
    assert updated.device_token == "fcm-new"
    assert updated.last_seen is not None


async def test_update_device_token_strips_whitespace(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(device_token="fcm-old")
    repo._devices[d.id] = d
    updated = await service.update_device_token(d.id, "  fcm-new  ")
    assert updated.device_token == "fcm-new"


async def test_update_device_token_noop_for_identical(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(device_token="fcm-same")
    repo._devices[d.id] = d
    updated = await service.update_device_token(d.id, "fcm-same")
    assert updated.device_token == "fcm-same"
    assert updated.last_seen is not None


async def test_update_device_token_noop_db_error_translates_to_infra(
    session: FakeSession,
    make_device: Any,
) -> None:
    """The noop-rotation path also flushes; a DB error there is mapped."""
    d = make_device(device_token="fcm-same")
    repo = FakeDeviceRepository(
        session, update_last_seen_raises=OperationalError(
            "UPDATE", {}, Exception("db down")
        )
    )
    repo._devices[d.id] = d
    service = DeviceService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.update_device_token(d.id, "fcm-same")
    assert exc_info.value.code == "db_error_update_last_seen"
    session.rollback.assert_awaited_once()


async def test_update_device_token_conflict_with_other_device(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    me = make_device(device_token="fcm-me")
    other = make_device(device_token="fcm-other")
    repo._devices[me.id] = me
    repo._devices[other.id] = other
    with pytest.raises(ConflictException) as exc_info:
        await service.update_device_token(me.id, "fcm-other")
    assert exc_info.value.code == "duplicate_device_token"


async def test_update_device_token_empty_raises(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(device_token="fcm-old")
    repo._devices[d.id] = d
    with pytest.raises(ValidationException) as exc_info:
        await service.update_device_token(d.id, "")
    assert exc_info.value.code == "empty_device_token"


async def test_update_device_token_missing_raises(
    service: DeviceService,
) -> None:
    with pytest.raises(NotFoundException) as exc_info:
        await service.update_device_token(uuid.uuid4(), "fcm-new")
    assert exc_info.value.code == "device_not_found"


async def test_update_device_token_soft_deleted_raises(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(is_deleted=True)
    repo._devices[d.id] = d
    with pytest.raises(NotFoundException) as exc_info:
        await service.update_device_token(d.id, "fcm-new")
    assert exc_info.value.code == "device_not_found"


async def test_update_device_token_rejects_non_uuid(
    service: DeviceService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.update_device_token("nope", "fcm-x")  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_device_id"


async def test_update_device_token_integrity_error_translates_to_conflict(
    session: FakeSession,
    make_device: Any,
) -> None:
    d = make_device(device_token="fcm-old")
    repo = FakeDeviceRepository(session)
    repo._devices[d.id] = d
    session.flush.side_effect = IntegrityError(
        "UPDATE", {}, Exception("dup")
    )
    service = DeviceService(repository=repo, session=session)
    with pytest.raises(ConflictException) as exc_info:
        await service.update_device_token(d.id, "fcm-new")
    assert exc_info.value.code == "duplicate_device_token"
    session.rollback.assert_awaited_once()


async def test_update_device_token_db_error_translates_to_infra(
    session: FakeSession,
    make_device: Any,
) -> None:
    d = make_device(device_token="fcm-old")
    repo = FakeDeviceRepository(session)
    repo._devices[d.id] = d
    session.flush.side_effect = OperationalError(
        "UPDATE", {}, Exception("db down")
    )
    service = DeviceService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.update_device_token(d.id, "fcm-new")
    assert exc_info.value.code == "db_error_update_device_token"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# update_last_seen
# ---------------------------------------------------------------------------


async def test_update_last_seen_sets_timestamp(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device()
    repo._devices[d.id] = d
    before = datetime.now(timezone.utc)
    updated = await service.update_last_seen(d.id)
    assert updated.last_seen is not None
    assert updated.last_seen >= before


async def test_update_last_seen_missing_raises(
    service: DeviceService,
) -> None:
    with pytest.raises(NotFoundException) as exc_info:
        await service.update_last_seen(uuid.uuid4())
    assert exc_info.value.code == "device_not_found"


async def test_update_last_seen_soft_deleted_raises(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(is_deleted=True)
    repo._devices[d.id] = d
    with pytest.raises(NotFoundException):
        await service.update_last_seen(d.id)


async def test_update_last_seen_race_after_live_check_raises(
    session: FakeSession,
    make_device: Any,
) -> None:
    """Defensive: device was live at the check but the update sees it gone."""

    class _RaceRepo(FakeDeviceRepository):
        async def update_last_seen(
            self, device_id: uuid.UUID, when: datetime
        ) -> Device | None:
            return None

    d = make_device()
    repo = _RaceRepo(session)
    repo._devices[d.id] = d
    service = DeviceService(repository=repo, session=session)
    with pytest.raises(NotFoundException) as exc_info:
        await service.update_last_seen(d.id)
    assert exc_info.value.code == "device_not_found"


async def test_update_last_seen_rejects_non_uuid(
    service: DeviceService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.update_last_seen(1)  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_device_id"


async def test_update_last_seen_db_error_translates_to_infra(
    session: FakeSession,
    make_device: Any,
) -> None:
    d = make_device()
    repo = FakeDeviceRepository(
        session, update_last_seen_raises=OperationalError(
            "UPDATE", {}, Exception("db down")
        )
    )
    repo._devices[d.id] = d
    service = DeviceService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.update_last_seen(d.id)
    assert exc_info.value.code == "db_error_update_last_seen"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# activate_device / deactivate_device
# ---------------------------------------------------------------------------


async def test_activate_device_flips_inactive_to_active(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(is_active=False)
    repo._devices[d.id] = d
    updated = await service.activate_device(d.id)
    assert updated.is_active is True


async def test_activate_device_noop_when_already_active(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
    session: FakeSession,
) -> None:
    d = make_device(is_active=True)
    repo._devices[d.id] = d
    updated = await service.activate_device(d.id)
    assert updated.is_active is True
    session.flush.assert_not_awaited()


async def test_activate_device_missing_raises(
    service: DeviceService,
) -> None:
    with pytest.raises(NotFoundException):
        await service.activate_device(uuid.uuid4())


async def test_activate_device_soft_deleted_raises(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(is_deleted=True)
    repo._devices[d.id] = d
    with pytest.raises(NotFoundException):
        await service.activate_device(d.id)


async def test_activate_device_rejects_non_uuid(
    service: DeviceService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.activate_device("x")  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_device_id"


async def test_activate_device_db_error_translates_to_infra(
    session: FakeSession,
    make_device: Any,
) -> None:
    d = make_device(is_active=False)
    repo = FakeDeviceRepository(session)
    repo._devices[d.id] = d
    session.flush.side_effect = OperationalError(
        "UPDATE", {}, Exception("db down")
    )
    service = DeviceService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.activate_device(d.id)
    assert exc_info.value.code == "db_error_activate_device"
    session.rollback.assert_awaited_once()


async def test_deactivate_device_flips_active_to_inactive(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(is_active=True)
    repo._devices[d.id] = d
    updated = await service.deactivate_device(d.id)
    assert updated.is_active is False


async def test_deactivate_device_noop_when_already_inactive(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
    session: FakeSession,
) -> None:
    d = make_device(is_active=False)
    repo._devices[d.id] = d
    updated = await service.deactivate_device(d.id)
    assert updated.is_active is False
    session.flush.assert_not_awaited()


async def test_deactivate_device_missing_raises(
    service: DeviceService,
) -> None:
    with pytest.raises(NotFoundException):
        await service.deactivate_device(uuid.uuid4())


async def test_deactivate_device_soft_deleted_raises(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(is_deleted=True)
    repo._devices[d.id] = d
    with pytest.raises(NotFoundException):
        await service.deactivate_device(d.id)


async def test_deactivate_device_rejects_non_uuid(
    service: DeviceService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.deactivate_device("x")  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_device_id"


async def test_deactivate_device_db_error_translates_to_infra(
    session: FakeSession,
    make_device: Any,
) -> None:
    d = make_device(is_active=True)
    repo = FakeDeviceRepository(session)
    repo._devices[d.id] = d
    session.flush.side_effect = OperationalError(
        "UPDATE", {}, Exception("db down")
    )
    service = DeviceService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.deactivate_device(d.id)
    assert exc_info.value.code == "db_error_deactivate_device"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# delete_device
# ---------------------------------------------------------------------------


async def test_delete_device_soft_deletes_live(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device()
    repo._devices[d.id] = d
    assert await service.delete_device(d.id) is True
    assert repo._devices[d.id].is_deleted is True


async def test_delete_device_already_deleted_returns_false(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    d = make_device(is_deleted=True)
    repo._devices[d.id] = d
    assert await service.delete_device(d.id) is False


async def test_delete_device_missing_returns_false(
    service: DeviceService,
) -> None:
    assert await service.delete_device(uuid.uuid4()) is False


async def test_delete_device_rejects_non_uuid(
    service: DeviceService,
) -> None:
    with pytest.raises(ValidationException) as exc_info:
        await service.delete_device(7)  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_device_id"


async def test_delete_device_db_error_translates_to_infra(
    session: FakeSession,
    make_device: Any,
) -> None:
    d = make_device()
    repo = FakeDeviceRepository(
        session, soft_delete_raises=OperationalError(
            "UPDATE", {}, Exception("db down")
        )
    )
    repo._devices[d.id] = d
    service = DeviceService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.delete_device(d.id)
    assert exc_info.value.code == "db_error_delete_device"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# execute (abstract seam)
# ---------------------------------------------------------------------------


async def test_execute_raises_not_implemented(
    service: DeviceService,
) -> None:
    with pytest.raises(NotImplementedError, match="typed methods"):
        await service.execute()


# ---------------------------------------------------------------------------
# Soft-delete awareness: end-to-end
# ---------------------------------------------------------------------------


async def test_deleted_device_invisible_to_every_read(
    service: DeviceService,
    make_device: Any,
    repo: FakeDeviceRepository,
) -> None:
    user_id = uuid.uuid4()
    d = make_device(user_id=user_id, device_token="fcm-x")
    repo._devices[d.id] = d
    await service.delete_device(d.id)

    assert await service.get_device_by_id(d.id) is None
    assert await service.get_device_by_token("fcm-x") is None
    assert await service.device_exists(d.id) is False
    assert all(
        x.id != d.id
        for x in await service.list_user_devices(user_id)
    )
    with pytest.raises(NotFoundException):
        await service.update_device(d.id, device_name="X")
    with pytest.raises(NotFoundException):
        await service.update_device_token(d.id, "fcm-y")
    with pytest.raises(NotFoundException):
        await service.update_last_seen(d.id)
    with pytest.raises(NotFoundException):
        await service.activate_device(d.id)


# ---------------------------------------------------------------------------
# Transaction policy: no commit anywhere
# ---------------------------------------------------------------------------


def test_service_source_never_calls_commit() -> None:
    """AST check: the service module never calls ``commit()``."""
    import ast
    import inspect

    from app.services import device_service

    source = inspect.getsource(device_service)
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "commit"
        ):
            raise AssertionError(
                f"DeviceService must not call .commit() at line {node.lineno}"
            )
