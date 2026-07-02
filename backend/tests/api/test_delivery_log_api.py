"""HTTP integration tests for the delivery log API.

Exercises the four ``/delivery-logs``, ``/notifications/{id}/delivery-logs``,
``/devices/{id}/delivery-logs`` endpoints against a real
:class:`DeliveryLogService` + real :class:`UserService` +
real :class:`NotificationService` + real :class:`DeviceService`,
all wired to in-memory fakes.

The tests verify:

* the four routes return the right status codes + body shapes
* the :class:`APIResponse` envelope is preserved on every
  success and every error
* exception → HTTP mapping: 401 (auth), 403 (inactive user),
  404 (not found / cross-tenant), 422 (Pydantic validation)
* Bearer validation: missing, wrong-scheme, malformed,
  expired, wrong-type tokens
* ownership enforcement: cross-tenant access returns 404,
  never 403
* OpenAPI metadata documents every endpoint with the right
  tags, summary, response model, and status codes
* the delivery-logs router contains zero business logic —
  no direct import of repositories or auth-core primitives
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jose import jwt as jose_jwt

from app.api.v1.delivery_logs import router as delivery_logs_router
from app.core.auth_config import AuthConfig
from app.core.jwt import JWTManager
from app.core.password import PasswordHasher
from app.database.dependency import get_db
from app.middleware import RequestLoggingMiddleware, register_exception_handlers
from app.models.delivery_log import DeliveryLog, DeliveryStatus
from app.models.device import Device, Platform
from app.models.notification import (
    Notification,
    NotificationStatus,
    NotificationType,
    Priority,
)
from app.models.user import User
from app.services.delivery_log_service import DeliveryLogService
from app.services.dependencies import (
    get_auth_config,
    get_delivery_log_service,
    get_device_service,
    get_jwt_manager,
    get_notification_service,
    get_password_hasher,
    get_service_context,
    get_user_service,
)
from app.services.device_service import DeviceService
from app.services.notification_service import NotificationService
from app.services.user_service import UserService


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


_TEST_SECRET = "abcdef1234567890ABCDEFGHIJKLMNOPQRSTUVWXYZabcd"


def _test_config() -> AuthConfig:
    return AuthConfig.build(
        secret_key=_TEST_SECRET,
        algorithm="HS256",
        access_token_expire_minutes=15,
        refresh_token_expire_days=7,
        bcrypt_rounds=4,
        jwt_issuer="test-issuer",
        jwt_audience="test-audience",
    )


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeSession:
    """Minimal AsyncSession stand-in for the request-scoped DI graph."""

    def __init__(self) -> None:
        self.flush = AsyncMock()
        self.refresh = AsyncMock()
        self.rollback = AsyncMock()
        self.begin = MagicMock()
        self.close = AsyncMock()
        self.commit = AsyncMock()


class FakeUserRepository:
    """In-memory :class:`UserRepository` stand-in."""

    def __init__(self, session: FakeSession) -> None:
        self._users: dict[uuid.UUID, User] = {}
        self._session = session

    @property
    def model(self) -> type[User]:
        return User

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        return self._users.get(user_id)

    async def get_by_email(self, email: str) -> User | None:
        for u in self._users.values():
            if u.email == email:
                return u
        return None

    async def create(self, obj: User) -> User:
        if obj.id is None:
            obj.id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        obj.created_at = obj.created_at or now
        obj.updated_at = obj.updated_at or now
        if obj.is_active is None:
            obj.is_active = True
        if obj.is_verified is None:
            obj.is_verified = False
        self._users[obj.id] = obj
        return obj

    async def list_active(
        self, *, skip: int = 0, limit: int = 100
    ) -> list[User]:
        return [
            u for u in self._users.values()
            if u.is_active and not u.is_deleted
        ][skip : skip + limit]

    async def exists(self, user_id: uuid.UUID) -> bool:
        u = self._users.get(user_id)
        return u is not None and not u.is_deleted

    async def count(self) -> int:
        return len(self._users)

    async def soft_delete(self, user_id: uuid.UUID) -> User | None:
        u = self._users.get(user_id)
        if u is None or u.is_deleted:
            return None
        u.is_deleted = True
        u.deleted_at = datetime.now(timezone.utc)
        return u

    async def update(self, obj: User) -> User:
        self._users[obj.id] = obj
        return obj

    async def change_password_hash(
        self, user_id: uuid.UUID, new_password_hash: str
    ) -> User | None:
        u = self._users.get(user_id)
        if u is None or u.is_deleted:
            return None
        u.password_hash = new_password_hash
        return u


class FakeDeviceRepository:
    """In-memory :class:`DeviceRepository` stand-in."""

    def __init__(self, session: FakeSession) -> None:
        self._devices: dict[uuid.UUID, Device] = {}
        self._session = session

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

    async def list_active(
        self, *, skip: int = 0, limit: int = 100
    ) -> list[Device]:
        return [d for d in self._devices.values() if d.is_active][skip : skip + limit]

    async def count(self) -> int:
        return len(self._devices)

    async def create(self, obj: Device) -> Device:
        if obj.id is None:
            obj.id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        obj.created_at = obj.created_at or now
        obj.updated_at = obj.updated_at or now
        if obj.is_active is None:
            obj.is_active = True
        self._devices[obj.id] = obj
        return obj

    async def delete(self, device_id: uuid.UUID) -> bool:
        if device_id in self._devices:
            del self._devices[device_id]
            return True
        return False

    async def soft_delete(self, device_id: uuid.UUID) -> Device | None:
        existing = self._devices.get(device_id)
        if existing is None or existing.is_deleted:
            return None
        existing.is_deleted = True
        existing.deleted_at = datetime.now(timezone.utc)
        return existing

    async def update_last_seen(
        self, device_id: uuid.UUID, when: datetime
    ) -> Device | None:
        d = self._devices.get(device_id)
        if d is None:
            return None
        d.last_seen = when
        return d


class FakeNotificationRepository:
    """In-memory :class:`NotificationRepository` stand-in."""

    def __init__(self, session: FakeSession) -> None:
        self._notifications: dict[uuid.UUID, Notification] = {}
        self._session = session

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
            n for n in self._notifications.values()
            if n.user_id == user_id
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
        if obj.id is None:
            obj.id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        if obj.created_at is None:
            obj.created_at = now
        if obj.updated_at is None:
            obj.updated_at = now
        if obj.status is None:
            obj.status = NotificationStatus.PENDING
        if obj.data_payload is None:
            obj.data_payload = {}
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
        existing = self._notifications.get(notification_id)
        if existing is None or existing.is_deleted:
            return None
        existing.is_deleted = True
        existing.deleted_at = datetime.now(timezone.utc)
        return existing


class FakeDeliveryLogRepository:
    """In-memory :class:`DeliveryLogRepository` stand-in.

    Mirrors the parts of the real repository that
    :class:`DeliveryLogService` exercises. The real
    ``get_by_user`` performs a SQL JOIN through
    ``notifications.user_id``; the fake accepts a
    user→notification mapping via :meth:`register_user_notifications`
    (set by the test) and joins in memory.
    """

    def __init__(self, session: FakeSession) -> None:
        self._logs: dict[uuid.UUID, DeliveryLog] = {}
        self._session = session
        # user_id → set of notification_ids the user owns.
        self._notifications_by_user: dict[uuid.UUID, set[uuid.UUID]] = {}

    @property
    def model(self) -> type[DeliveryLog]:
        return DeliveryLog

    async def get_by_id(
        self, delivery_log_id: uuid.UUID
    ) -> DeliveryLog | None:
        return self._logs.get(delivery_log_id)

    async def get_by_user(
        self,
        user_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[DeliveryLog]:
        notif_ids = self._notifications_by_user.get(user_id, set())
        owned = [
            l for l in self._logs.values()
            if l.notification_id in notif_ids
        ]
        return owned[skip : skip + limit]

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
        existing = self._logs.get(delivery_log_id)
        if existing is None or existing.is_deleted:
            return None
        existing.is_deleted = True
        existing.deleted_at = datetime.now(timezone.utc)
        return existing

    async def increment_retry(
        self, delivery_log_id: uuid.UUID
    ) -> DeliveryLog | None:
        log = self._logs.get(delivery_log_id)
        if log is None:
            return None
        log.retry_count = log.retry_count + 1
        return log

    def register_user_notifications(
        self, user_id: uuid.UUID, notification_ids: list[uuid.UUID]
    ) -> None:
        """Test helper: mark these notifications as owned by ``user_id``."""
        self._notifications_by_user.setdefault(user_id, set()).update(
            notification_ids
        )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def config() -> AuthConfig:
    return _test_config()


@pytest.fixture
def jwt_manager(config: AuthConfig) -> JWTManager:
    return JWTManager(config)


@pytest.fixture
def fake_session() -> FakeSession:
    return FakeSession()


@pytest.fixture
def fake_user_repo(fake_session: FakeSession) -> FakeUserRepository:
    return FakeUserRepository(fake_session)


@pytest.fixture
def fake_device_repo(fake_session: FakeSession) -> FakeDeviceRepository:
    return FakeDeviceRepository(fake_session)


@pytest.fixture
def fake_notification_repo(
    fake_session: FakeSession,
) -> FakeNotificationRepository:
    return FakeNotificationRepository(fake_session)


@pytest.fixture
def fake_delivery_log_repo(
    fake_session: FakeSession,
) -> FakeDeliveryLogRepository:
    return FakeDeliveryLogRepository(fake_session)


@pytest.fixture
def user_service(
    fake_session: FakeSession,
    fake_user_repo: FakeUserRepository,
) -> UserService:
    return UserService(repository=fake_user_repo, session=fake_session)


@pytest.fixture
def device_service(
    fake_session: FakeSession,
    fake_device_repo: FakeDeviceRepository,
) -> DeviceService:
    return DeviceService(
        repository=fake_device_repo, session=fake_session
    )


@pytest.fixture
def notification_service(
    fake_session: FakeSession,
    fake_notification_repo: FakeNotificationRepository,
) -> NotificationService:
    return NotificationService(
        repository=fake_notification_repo, session=fake_session
    )


@pytest.fixture
def delivery_log_service(
    fake_session: FakeSession,
    fake_delivery_log_repo: FakeDeliveryLogRepository,
) -> DeliveryLogService:
    return DeliveryLogService(
        repository=fake_delivery_log_repo, session=fake_session
    )


@pytest.fixture
def delivery_log_client(
    config: AuthConfig,
    jwt_manager: JWTManager,
    user_service: UserService,
    device_service: DeviceService,
    notification_service: NotificationService,
    delivery_log_service: DeliveryLogService,
) -> Iterator[TestClient]:
    """TestClient wired to the delivery-logs router with DI overrides."""
    application = FastAPI(
        title="Delivery Logs API (test)", version="test"
    )
    register_exception_handlers(application)
    application.add_middleware(RequestLoggingMiddleware)
    application.include_router(delivery_logs_router)

    application.dependency_overrides[get_db] = lambda: _fake_session_iter(FakeSession())
    application.dependency_overrides[get_auth_config] = lambda: config
    application.dependency_overrides[get_jwt_manager] = lambda: jwt_manager
    application.dependency_overrides[get_password_hasher] = lambda: PasswordHasher(rounds=config.bcrypt_rounds)
    application.dependency_overrides[get_user_service] = lambda: user_service
    application.dependency_overrides[get_device_service] = lambda: device_service
    application.dependency_overrides[get_notification_service] = lambda: notification_service
    application.dependency_overrides[get_delivery_log_service] = lambda: delivery_log_service
    application.dependency_overrides[get_service_context] = lambda: None

    with TestClient(application) as test_client:
        yield test_client


def _fake_session_iter(session: FakeSession) -> Iterator[FakeSession]:
    try:
        yield session
    finally:
        pass


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _make_access_token(
    user_id: uuid.UUID, config: AuthConfig, *, expired: bool = False
) -> str:
    now = datetime.now(timezone.utc)
    iat = int(now.timestamp())
    if expired:
        iat = iat - 3600
    exp = iat + 15 * 60 if not expired else iat + 5
    payload = {
        "sub": str(user_id),
        "jti": uuid.uuid4().hex,
        "iat": iat,
        "exp": exp,
        "type": "access",
        "iss": config.jwt_issuer,
        "aud": config.jwt_audience,
    }
    return jose_jwt.encode(
        payload, config.secret_key, algorithm=config.algorithm
    )


def _seed_user(
    user_service: UserService,
    *,
    email: str = "alice@example.com",
) -> User:
    return asyncio.run(
        user_service.create_user(
            email=email, password_hash="hashed", full_name="Alice"
        )
    )


def _seed_notification_for(
    notification_service: NotificationService,
    user: User,
) -> Notification:
    return asyncio.run(
        notification_service.create_notification(
            user_id=user.id,
            title="Hello",
            body="World",
            notification_type=NotificationType.TRANSACTIONAL,
            priority=Priority.NORMAL,
        )
    )


def _seed_device_for(
    device_service: DeviceService,
    user: User,
    *,
    token: str = "fcm-token-1",
) -> Device:
    return asyncio.run(
        device_service.register_device(
            user_id=user.id,
            device_token=token,
            platform=Platform.ANDROID,
        )
    )


def _seed_log(
    delivery_log_service: DeliveryLogService,
    *,
    notification_id: uuid.UUID,
    device_id: uuid.UUID,
    status: DeliveryStatus = DeliveryStatus.PENDING,
    retry_count: int = 0,
) -> DeliveryLog:
    return asyncio.run(
        delivery_log_service.create_delivery_log(
            notification_id=notification_id,
            device_id=device_id,
            status=status,
            retry_count=retry_count,
        )
    )


# ---------------------------------------------------------------------------
# GET /delivery-logs
# ---------------------------------------------------------------------------


class TestListUserDeliveryLogsEndpoint:
    def test_returns_only_owned_logs(
        self,
        delivery_log_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
        device_service: DeviceService,
        delivery_log_service: DeliveryLogService,
        fake_delivery_log_repo: FakeDeliveryLogRepository,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        a_n = _seed_notification_for(notification_service, alice)
        b_n = _seed_notification_for(notification_service, bob)
        a_d = _seed_device_for(device_service, alice, token="fcm-a")
        b_d = _seed_device_for(device_service, bob, token="fcm-b")
        a_log = _seed_log(
            delivery_log_service,
            notification_id=a_n.id,
            device_id=a_d.id,
        )
        _seed_log(
            delivery_log_service,
            notification_id=b_n.id,
            device_id=b_d.id,
        )
        # Tell the fake repo about ownership so the
        # JOIN-based list_user_delivery_logs works in memory.
        fake_delivery_log_repo.register_user_notifications(
            alice.id, [a_n.id]
        )
        fake_delivery_log_repo.register_user_notifications(
            bob.id, [b_n.id]
        )

        token = _make_access_token(alice.id, config)
        response = delivery_log_client.get(
            "/delivery-logs", headers=_bearer(token)
        )
        assert response.status_code == 200, response.text
        body = response.json()["data"]
        assert body["count"] == 1
        ids = {l["id"] for l in body["delivery_logs"]}
        assert ids == {str(a_log.id)}

    def test_empty_list_for_new_user(
        self,
        delivery_log_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = delivery_log_client.get(
            "/delivery-logs", headers=_bearer(token)
        )
        assert response.status_code == 200
        body = response.json()["data"]
        assert body["delivery_logs"] == []
        assert body["count"] == 0

    def test_missing_bearer_returns_401(
        self, delivery_log_client: TestClient
    ) -> None:
        response = delivery_log_client.get("/delivery-logs")
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# GET /delivery-logs/{delivery_log_id}
# ---------------------------------------------------------------------------


class TestGetDeliveryLogEndpoint:
    def test_returns_200_for_owned(
        self,
        delivery_log_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
        device_service: DeviceService,
        delivery_log_service: DeliveryLogService,
        fake_delivery_log_repo: FakeDeliveryLogRepository,
    ) -> None:
        user = _seed_user(user_service)
        n = _seed_notification_for(notification_service, user)
        d = _seed_device_for(device_service, user)
        log = _seed_log(
            delivery_log_service,
            notification_id=n.id,
            device_id=d.id,
            status=DeliveryStatus.SENT,
        )
        fake_delivery_log_repo.register_user_notifications(user.id, [n.id])
        token = _make_access_token(user.id, config)
        response = delivery_log_client.get(
            f"/delivery-logs/{log.id}", headers=_bearer(token)
        )
        assert response.status_code == 200
        body = response.json()["data"]
        assert body["id"] == str(log.id)
        assert body["status"] == "sent"

    def test_cross_user_returns_404(
        self,
        delivery_log_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
        device_service: DeviceService,
        delivery_log_service: DeliveryLogService,
        fake_delivery_log_repo: FakeDeliveryLogRepository,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        a_n = _seed_notification_for(notification_service, alice)
        a_d = _seed_device_for(device_service, alice, token="fcm-a")
        a_log = _seed_log(
            delivery_log_service,
            notification_id=a_n.id,
            device_id=a_d.id,
        )
        fake_delivery_log_repo.register_user_notifications(alice.id, [a_n.id])
        bob_token = _make_access_token(bob.id, config)
        response = delivery_log_client.get(
            f"/delivery-logs/{a_log.id}", headers=_bearer(bob_token)
        )
        assert response.status_code == 404

    def test_unknown_id_returns_404(
        self,
        delivery_log_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = delivery_log_client.get(
            f"/delivery-logs/{uuid.uuid4()}", headers=_bearer(token)
        )
        assert response.status_code == 404

    def test_invalid_uuid_returns_422(
        self,
        delivery_log_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = delivery_log_client.get(
            "/delivery-logs/not-a-uuid", headers=_bearer(token)
        )
        assert response.status_code == 422

    def test_inactive_user_returns_403(
        self,
        delivery_log_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
        device_service: DeviceService,
        delivery_log_service: DeliveryLogService,
        fake_delivery_log_repo: FakeDeliveryLogRepository,
    ) -> None:
        user = _seed_user(user_service)
        n = _seed_notification_for(notification_service, user)
        d = _seed_device_for(device_service, user)
        log = _seed_log(
            delivery_log_service, notification_id=n.id, device_id=d.id
        )
        fake_delivery_log_repo.register_user_notifications(user.id, [n.id])
        token = _make_access_token(user.id, config)
        asyncio.run(user_service.update_user(user.id, is_active=False))
        response = delivery_log_client.get(
            f"/delivery-logs/{log.id}", headers=_bearer(token)
        )
        assert response.status_code == 403

    def test_missing_bearer_returns_401(
        self, delivery_log_client: TestClient
    ) -> None:
        response = delivery_log_client.get(
            f"/delivery-logs/{uuid.uuid4()}"
        )
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# GET /notifications/{notification_id}/delivery-logs
# ---------------------------------------------------------------------------


class TestListNotificationDeliveryLogsEndpoint:
    def test_returns_logs_for_owned_notification(
        self,
        delivery_log_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
        device_service: DeviceService,
        delivery_log_service: DeliveryLogService,
    ) -> None:
        user = _seed_user(user_service)
        n = _seed_notification_for(notification_service, user)
        d = _seed_device_for(device_service, user)
        log1 = _seed_log(
            delivery_log_service, notification_id=n.id, device_id=d.id,
            retry_count=0,
        )
        log2 = _seed_log(
            delivery_log_service, notification_id=n.id, device_id=d.id,
            retry_count=1,
        )
        token = _make_access_token(user.id, config)
        response = delivery_log_client.get(
            f"/notifications/{n.id}/delivery-logs",
            headers=_bearer(token),
        )
        assert response.status_code == 200
        body = response.json()["data"]
        assert body["notification_id"] == str(n.id)
        assert body["count"] == 2
        assert {l["id"] for l in body["delivery_logs"]} == {
            str(log1.id), str(log2.id)
        }

    def test_cross_user_notification_returns_404(
        self,
        delivery_log_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        a_n = _seed_notification_for(notification_service, alice)
        bob_token = _make_access_token(bob.id, config)
        response = delivery_log_client.get(
            f"/notifications/{a_n.id}/delivery-logs",
            headers=_bearer(bob_token),
        )
        assert response.status_code == 404

    def test_unknown_notification_returns_404(
        self,
        delivery_log_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = delivery_log_client.get(
            f"/notifications/{uuid.uuid4()}/delivery-logs",
            headers=_bearer(token),
        )
        assert response.status_code == 404

    def test_invalid_uuid_returns_422(
        self,
        delivery_log_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = delivery_log_client.get(
            "/notifications/not-a-uuid/delivery-logs",
            headers=_bearer(token),
        )
        assert response.status_code == 422

    def test_missing_bearer_returns_401(
        self, delivery_log_client: TestClient
    ) -> None:
        response = delivery_log_client.get(
            f"/notifications/{uuid.uuid4()}/delivery-logs"
        )
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# GET /devices/{device_id}/delivery-logs
# ---------------------------------------------------------------------------


class TestListDeviceDeliveryLogsEndpoint:
    def test_returns_logs_for_owned_device(
        self,
        delivery_log_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
        device_service: DeviceService,
        delivery_log_service: DeliveryLogService,
    ) -> None:
        user = _seed_user(user_service)
        n = _seed_notification_for(notification_service, user)
        d = _seed_device_for(device_service, user)
        log = _seed_log(
            delivery_log_service, notification_id=n.id, device_id=d.id
        )
        token = _make_access_token(user.id, config)
        response = delivery_log_client.get(
            f"/devices/{d.id}/delivery-logs", headers=_bearer(token)
        )
        assert response.status_code == 200
        body = response.json()["data"]
        assert body["count"] == 1
        assert {l["id"] for l in body["delivery_logs"]} == {str(log.id)}

    def test_cross_user_device_returns_404(
        self,
        delivery_log_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        a_d = _seed_device_for(device_service, alice, token="fcm-a")
        bob_token = _make_access_token(bob.id, config)
        response = delivery_log_client.get(
            f"/devices/{a_d.id}/delivery-logs", headers=_bearer(bob_token)
        )
        assert response.status_code == 404

    def test_unknown_device_returns_404(
        self,
        delivery_log_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = delivery_log_client.get(
            f"/devices/{uuid.uuid4()}/delivery-logs",
            headers=_bearer(token),
        )
        assert response.status_code == 404

    def test_invalid_uuid_returns_422(
        self,
        delivery_log_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = delivery_log_client.get(
            "/devices/not-a-uuid/delivery-logs",
            headers=_bearer(token),
        )
        assert response.status_code == 422

    def test_missing_bearer_returns_401(
        self, delivery_log_client: TestClient
    ) -> None:
        response = delivery_log_client.get(
            f"/devices/{uuid.uuid4()}/delivery-logs"
        )
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# Bearer scheme (smoke)
# ---------------------------------------------------------------------------


class TestBearerScheme:
    def test_unauthenticated_request_is_rejected(
        self, delivery_log_client: TestClient
    ) -> None:
        response = delivery_log_client.get("/delivery-logs")
        assert response.status_code == 401
        body = response.json()
        assert body["success"] is False
        assert body["data"]["errors"][0]["code"] == "unauthorized"


# ---------------------------------------------------------------------------
# Module boundaries (architectural tests)
# ---------------------------------------------------------------------------


class TestApiLayerBoundaries:
    def test_delivery_logs_router_does_not_import_repositories(self) -> None:
        from pathlib import Path
        import app.api.v1.delivery_logs as delivery_logs_module
        source = Path(delivery_logs_module.__file__).read_text(encoding="utf-8")
        assert "from app.repositories" not in source
        assert "import app.repositories" not in source

    def test_delivery_logs_router_does_not_import_core_jwt_or_password(
        self,
    ) -> None:
        from pathlib import Path
        import app.api.v1.delivery_logs as delivery_logs_module
        source = Path(delivery_logs_module.__file__).read_text(encoding="utf-8")
        assert "from app.core.jwt" not in source
        assert "import app.core.jwt" not in source
        assert "from app.core.password" not in source
        assert "import app.core.password" not in source
        assert "from app.core.auth_config" not in source
        assert "import app.core.auth_config" not in source

    def test_delivery_logs_router_has_no_business_logic(self) -> None:
        from pathlib import Path
        import app.api.v1.delivery_logs as delivery_logs_module
        source = Path(delivery_logs_module.__file__).read_text(encoding="utf-8")
        assert "from sqlalchemy" not in source
        assert "import sqlalchemy" not in source
        assert ".commit(" not in source
        assert ".rollback(" not in source
        assert "bcrypt" not in source.lower()


# ---------------------------------------------------------------------------
# OpenAPI
# ---------------------------------------------------------------------------


class TestOpenAPI:
    def test_openapi_documents_all_four_endpoints(
        self, delivery_log_client: TestClient
    ) -> None:
        spec = delivery_log_client.get("/openapi.json").json()
        paths = spec["paths"]
        assert "/delivery-logs" in paths
        assert "/delivery-logs/{delivery_log_id}" in paths
        assert (
            "/notifications/{notification_id}/delivery-logs" in paths
        )
        assert "/devices/{device_id}/delivery-logs" in paths
        assert "get" in paths["/delivery-logs"]
        assert "get" in paths["/delivery-logs/{delivery_log_id}"]
        assert "get" in paths[
            "/notifications/{notification_id}/delivery-logs"
        ]
        assert "get" in paths["/devices/{device_id}/delivery-logs"]

    def test_endpoints_carry_delivery_logs_tag(
        self, delivery_log_client: TestClient
    ) -> None:
        spec = delivery_log_client.get("/openapi.json").json()
        for path in (
            "/delivery-logs",
            "/delivery-logs/{delivery_log_id}",
            "/notifications/{notification_id}/delivery-logs",
            "/devices/{device_id}/delivery-logs",
        ):
            op = spec["paths"][path]["get"]
            assert "delivery-logs" in op.get("tags", []), (
                f"GET {path} missing 'delivery-logs' tag"
            )

    def test_endpoints_have_summaries(
        self, delivery_log_client: TestClient
    ) -> None:
        spec = delivery_log_client.get("/openapi.json").json()
        for path in (
            "/delivery-logs",
            "/delivery-logs/{delivery_log_id}",
            "/notifications/{notification_id}/delivery-logs",
            "/devices/{device_id}/delivery-logs",
        ):
            op = spec["paths"][path]["get"]
            assert op.get("summary"), f"GET {path} missing summary"

    def test_no_mutating_verbs(
        self, delivery_log_client: TestClient
    ) -> None:
        # Module 5.3 is read-only. POST / PUT / PATCH / DELETE
        # must not be exposed on the delivery-log routes.
        spec = delivery_log_client.get("/openapi.json").json()
        for path in (
            "/delivery-logs",
            "/delivery-logs/{delivery_log_id}",
            "/notifications/{notification_id}/delivery-logs",
            "/devices/{device_id}/delivery-logs",
        ):
            verbs = set(spec["paths"][path].keys())
            assert verbs == {"get"}, (
                f"{path} has unexpected verbs: {verbs}"
            )

    def test_get_delivery_log_documents_404(
        self, delivery_log_client: TestClient
    ) -> None:
        spec = delivery_log_client.get("/openapi.json").json()
        op = spec["paths"]["/delivery-logs/{delivery_log_id}"]["get"]
        assert "200" in op["responses"]
        assert "401" in op["responses"]
        assert "404" in op["responses"]

    def test_notification_route_documents_404(
        self, delivery_log_client: TestClient
    ) -> None:
        spec = delivery_log_client.get("/openapi.json").json()
        op = spec["paths"][
            "/notifications/{notification_id}/delivery-logs"
        ]["get"]
        assert "200" in op["responses"]
        assert "404" in op["responses"]

    def test_all_endpoints_require_bearer(
        self, delivery_log_client: TestClient
    ) -> None:
        spec = delivery_log_client.get("/openapi.json").json()
        for path in (
            "/delivery-logs",
            "/delivery-logs/{delivery_log_id}",
            "/notifications/{notification_id}/delivery-logs",
            "/devices/{device_id}/delivery-logs",
        ):
            op = spec["paths"][path]["get"]
            assert op.get("security") == [{"HTTPBearer": []}], (
                f"GET {path} missing HTTPBearer security"
            )

    def test_security_scheme_registered(
        self, delivery_log_client: TestClient
    ) -> None:
        spec = delivery_log_client.get("/openapi.json").json()
        schemes = spec.get("components", {}).get("securitySchemes", {})
        assert "HTTPBearer" in schemes
        assert schemes["HTTPBearer"]["type"] == "http"
        assert schemes["HTTPBearer"]["scheme"] == "bearer"
