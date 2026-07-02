"""Shared fixtures for repository tests.

The repository layer is exercised against an
:class:`AsyncMock` session rather than a real database
connection. This keeps the test suite in-process and
deterministic, and lets us verify the exact session calls
each repository method makes.

For a real-DB integration suite (which would catch subtle
SQLAlchemy type / SQL-dialect issues), see the future
integration-test module.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.delivery_log import DeliveryLog, DeliveryStatus
from app.models.device import Device, Platform
from app.models.notification import (
    Notification,
    NotificationStatus,
    NotificationType,
    Priority,
)
from app.models.user import User
from app.repositories.delivery_log_repository import DeliveryLogRepository
from app.repositories.device_repository import DeviceRepository
from app.repositories.notification_repository import NotificationRepository
from app.repositories.user_repository import UserRepository


# ---------------------------------------------------------------------------
# Async session mock
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_session() -> AsyncMock:
    """Return an :class:`AsyncMock` that stands in for an :class:`AsyncSession`."""
    session = AsyncMock(spec=AsyncSession)
    # ``session.add`` is synchronous in SQLAlchemy 2.x.
    session.add = MagicMock()
    return session


# ---------------------------------------------------------------------------
# Result helpers
# ---------------------------------------------------------------------------


@pytest.fixture
def make_scalar_result():
    """Build a ``MagicMock`` whose ``scalar_one_or_none()`` returns the given value."""
    def _make(value):
        result = MagicMock()
        result.scalar_one_or_none.return_value = value
        return result
    return _make


@pytest.fixture
def make_scalar_one_result():
    """Build a ``MagicMock`` whose ``scalar_one()`` returns the given value."""
    def _make(value):
        result = MagicMock()
        result.scalar_one.return_value = value
        return result
    return _make


@pytest.fixture
def make_scalars_result():
    """Build a ``MagicMock`` whose ``scalars().all()`` returns the given list."""
    def _make(values):
        result = MagicMock()
        result.scalars.return_value.all.return_value = values
        return result
    return _make


@pytest.fixture
def make_delete_result():
    """Build a ``MagicMock`` whose ``rowcount`` is the given value."""
    def _make(rowcount: int):
        result = MagicMock()
        result.rowcount = rowcount
        return result
    return _make


# ---------------------------------------------------------------------------
# Repository fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def user_repo(mock_session: AsyncMock) -> UserRepository:
    return UserRepository(mock_session)


@pytest.fixture
def device_repo(mock_session: AsyncMock) -> DeviceRepository:
    return DeviceRepository(mock_session)


@pytest.fixture
def notification_repo(mock_session: AsyncMock) -> NotificationRepository:
    return NotificationRepository(mock_session)


@pytest.fixture
def delivery_log_repo(mock_session: AsyncMock) -> DeliveryLogRepository:
    return DeliveryLogRepository(mock_session)


# ---------------------------------------------------------------------------
# Model factories
# ---------------------------------------------------------------------------


def _populate_timestamps(obj) -> None:
    """Stamp ``created_at`` and ``updated_at`` on a model instance."""
    now = datetime.now(timezone.utc)
    obj.created_at = now
    obj.updated_at = now


@pytest.fixture
def make_user():
    """Return a factory that builds fully-populated :class:`User` instances."""
    def _make(
        *,
        id: uuid.UUID | None = None,
        email: str = "alice@example.com",
        password_hash: str = "$2b$12$hash",
        full_name: str | None = "Alice",
        is_active: bool = True,
        is_verified: bool = False,
        is_deleted: bool = False,
    ) -> User:
        user = User(
            id=id or uuid.uuid4(),
            email=email,
            password_hash=password_hash,
            full_name=full_name,
            is_active=is_active,
            is_verified=is_verified,
            is_deleted=is_deleted,
        )
        _populate_timestamps(user)
        return user
    return _make


@pytest.fixture
def make_device():
    """Return a factory that builds fully-populated :class:`Device` instances."""
    def _make(
        *,
        id: uuid.UUID | None = None,
        user_id: uuid.UUID | None = None,
        device_token: str = "fcm-token-abc",
        platform: Platform = Platform.ANDROID,
        device_name: str | None = "Alice's Phone",
        device_model: str | None = "Pixel 8",
        os_version: str | None = "Android 14",
        app_version: str | None = "1.0.0",
        is_active: bool = True,
        is_deleted: bool = False,
    ) -> Device:
        device = Device(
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
        )
        _populate_timestamps(device)
        return device
    return _make


@pytest.fixture
def make_notification():
    """Return a factory that builds fully-populated :class:`Notification` instances."""
    def _make(
        *,
        id: uuid.UUID | None = None,
        user_id: uuid.UUID | None = None,
        title: str = "Hello",
        body: str = "World",
        data_payload: dict | None = None,
        notification_type: NotificationType = NotificationType.TRANSACTIONAL,
        priority: Priority = Priority.NORMAL,
        status: NotificationStatus = NotificationStatus.PENDING,
        scheduled_at: datetime | None = None,
        expires_at: datetime | None = None,
        is_deleted: bool = False,
    ) -> Notification:
        notification = Notification(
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
        )
        _populate_timestamps(notification)
        return notification
    return _make


@pytest.fixture
def make_delivery_log():
    """Return a factory that builds fully-populated :class:`DeliveryLog` instances."""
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
        is_deleted: bool = False,
    ) -> DeliveryLog:
        log = DeliveryLog(
            id=id or uuid.uuid4(),
            notification_id=notification_id or uuid.uuid4(),
            device_id=device_id or uuid.uuid4(),
            status=status,
            retry_count=retry_count,
            provider_message_id=provider_message_id,
            provider_name=provider_name,
            error_code=error_code,
            error_message=error_message,
            is_deleted=is_deleted,
        )
        _populate_timestamps(log)
        return log
    return _make
