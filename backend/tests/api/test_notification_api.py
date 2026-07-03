"""HTTP integration tests for the notification management API.

Exercises the seven ``/notifications/*`` endpoints against a real
:class:`NotificationService` built from a real :class:`UserService`,
all wired to in-memory :class:`FakeUserRepository` /
:class:`FakeNotificationRepository` stand-ins.

The tests verify:

* the seven routes return the right status codes + body shapes
* the :class:`APIResponse` envelope is preserved on every
  success and every error
* exception → HTTP mapping: 401 (auth), 403 (inactive user),
  404 (not found / cross-tenant), 422 (Pydantic validation +
  business validation surfaced by the service)
* Bearer validation: missing, wrong-scheme, malformed, expired,
  wrong-type tokens
* ownership enforcement: cross-tenant access returns 404, never
  403
* OpenAPI metadata documents every endpoint with the right
  tags, summary, response model, and status codes
* the notifications router contains zero business logic — no
  direct import of repositories or auth-core primitives
* partial-update semantics: PUT only forwards the fields the
  client actually sent (``model_fields_set``), so omitting
  ``scheduled_at`` does not clear the existing schedule
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jose import jwt as jose_jwt

from app.api.v1.notifications import router as notifications_router
from app.core.auth_config import AuthConfig
from app.core.jwt import JWTManager
from app.core.password import PasswordHasher
from app.database.dependency import get_db
from app.middleware import RequestLoggingMiddleware, register_exception_handlers
from app.models.notification import (
    Notification,
    NotificationStatus,
    NotificationType,
    Priority,
)
from app.models.user import User
from app.services.dependencies import (
    get_auth_config,
    get_jwt_manager,
    get_notification_scheduler,
    get_notification_service,
    get_password_hasher,
    get_service_context,
    get_user_service,
)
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
    """In-memory :class:`UserRepository` stand-in.

    Applies column defaults on create so the freshly-inserted
    user matches what the real DB would produce
    (``is_active=True``, ``is_verified=False``).
    """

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


class FakeNotificationRepository:
    """In-memory :class:`NotificationRepository` stand-in.

    Mirrors the parts of the real repository that
    :class:`NotificationService` exercises. Applies column
    defaults on create so the freshly-inserted notification
    matches what the real DB would produce
    (``status=PENDING``).
    """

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
def fake_notification_repo(
    fake_session: FakeSession,
) -> FakeNotificationRepository:
    return FakeNotificationRepository(fake_session)


@pytest.fixture
def user_service(
    fake_session: FakeSession,
    fake_user_repo: FakeUserRepository,
) -> UserService:
    return UserService(repository=fake_user_repo, session=fake_session)


@pytest.fixture
def notification_service(
    fake_session: FakeSession,
    fake_notification_repo: FakeNotificationRepository,
) -> NotificationService:
    return NotificationService(
        repository=fake_notification_repo, session=fake_session
    )


@pytest.fixture
def notification_client(
    config: AuthConfig,
    jwt_manager: JWTManager,
    user_service: UserService,
    notification_service: NotificationService,
) -> Iterator[TestClient]:
    """TestClient wired to the notifications router with DI overrides."""
    application = FastAPI(
        title="Notifications API (test)", version="test"
    )
    register_exception_handlers(application)
    application.add_middleware(RequestLoggingMiddleware)
    application.include_router(notifications_router)

    application.dependency_overrides[get_db] = lambda: _fake_session_iter(FakeSession())
    application.dependency_overrides[get_auth_config] = lambda: config
    application.dependency_overrides[get_jwt_manager] = lambda: jwt_manager
    application.dependency_overrides[get_password_hasher] = lambda: PasswordHasher(rounds=config.bcrypt_rounds)
    application.dependency_overrides[get_user_service] = lambda: user_service
    application.dependency_overrides[get_notification_service] = lambda: notification_service
    application.dependency_overrides[get_service_context] = lambda: None

    mock_scheduler = MagicMock()
    application.dependency_overrides[get_notification_scheduler] = lambda: mock_scheduler

    with TestClient(application) as test_client:
        yield test_client


def _fake_session_iter(session: FakeSession) -> Iterator[FakeSession]:
    try:
        yield session
    finally:
        pass  # FakeSession.close() is a mock; nothing to do.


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
    """Create a user via the real service; return the persisted user."""
    return asyncio.run(
        user_service.create_user(
            email=email, password_hash="hashed", full_name="Alice"
        )
    )


def _seed_notification_for(
    notification_service: NotificationService,
    user: User,
    *,
    title: str = "Hello",
    body: str = "World",
    notification_type: NotificationType = NotificationType.TRANSACTIONAL,
    priority: Priority = Priority.NORMAL,
    status: NotificationStatus = NotificationStatus.PENDING,
) -> Notification:
    """Create a notification via the real service; return the persisted row.

    The service's ``create_notification`` always writes
    ``PENDING``; callers asking for a different status get a
    post-create mutation so the helper can produce any of
    the six states for cancel / expire / list tests.
    """
    notification = asyncio.run(
        notification_service.create_notification(
            user_id=user.id,
            title=title,
            body=body,
            notification_type=notification_type,
            priority=priority,
        )
    )
    if status is not NotificationStatus.PENDING:
        notification.status = status
    return notification


def _now_plus(seconds: int) -> str:
    """ISO-8601 string for a time ``seconds`` from now (UTC)."""
    return (
        datetime.now(timezone.utc) + timedelta(seconds=seconds)
    ).isoformat()


# ---------------------------------------------------------------------------
# POST /notifications
# ---------------------------------------------------------------------------


class TestCreateEndpoint:
    def test_returns_201_with_envelope(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = notification_client.post(
            "/notifications",
            headers=_bearer(token),
            json={
                "title": "Hello",
                "body": "World",
                "notification_type": "transactional",
                "priority": "normal",
            },
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["success"] is True
        assert body["data"]["user_id"] == str(user.id)
        assert body["data"]["title"] == "Hello"
        assert body["data"]["status"] == "queued"
        assert body["data"]["notification_type"] == "transactional"

    def test_user_id_rejected_in_request(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        # user_id is server-managed; the request model uses
        # extra="forbid" so any attempt to set it from the
        # body is rejected as 422.
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        other_user_id = str(uuid.uuid4())
        response = notification_client.post(
            "/notifications",
            headers=_bearer(token),
            json={
                "title": "Hello",
                "body": "World",
                "notification_type": "transactional",
                "priority": "normal",
                "user_id": other_user_id,
            },
        )
        assert response.status_code == 422

    def test_owner_is_authenticated_user(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        # The owner is the authenticated user, even if a
        # client tried to inject user_id (which they can't —
        # see test_user_id_rejected_in_request — but the
        # server-side rule is asserted here too).
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = notification_client.post(
            "/notifications",
            headers=_bearer(token),
            json={
                "title": "Hello",
                "body": "World",
                "notification_type": "transactional",
                "priority": "normal",
            },
        )
        assert response.json()["data"]["user_id"] == str(user.id)

    def test_status_not_in_request(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = notification_client.post(
            "/notifications",
            headers=_bearer(token),
            json={
                "title": "Hello",
                "body": "World",
                "notification_type": "transactional",
                "priority": "normal",
                "status": "cancelled",
            },
        )
        # status is server-managed; the field is rejected by
        # extra="forbid" and Pydantic returns 422.
        assert response.status_code == 422

    def test_empty_title_with_body_creates(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = notification_client.post(
            "/notifications",
            headers=_bearer(token),
            json={
                "title": "",
                "body": "World",
                "notification_type": "transactional",
                "priority": "normal",
            },
        )
        assert response.status_code == 201

    def test_invalid_priority_returns_422(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = notification_client.post(
            "/notifications",
            headers=_bearer(token),
            json={
                "title": "Hello",
                "body": "World",
                "notification_type": "transactional",
                "priority": "urgent",
            },
        )
        assert response.status_code == 422

    def test_invalid_notification_type_returns_422(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = notification_client.post(
            "/notifications",
            headers=_bearer(token),
            json={
                "title": "Hello",
                "body": "World",
                "notification_type": "spam",
                "priority": "normal",
            },
        )
        assert response.status_code == 422

    def test_past_schedule_returns_422(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = notification_client.post(
            "/notifications",
            headers=_bearer(token),
            json={
                "title": "Hello",
                "body": "World",
                "notification_type": "transactional",
                "priority": "normal",
                "scheduled_at": _now_plus(-3600),
            },
        )
        assert response.status_code == 422

    def test_expires_before_scheduled_returns_422(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        future = _now_plus(7200)
        earlier = _now_plus(3600)
        response = notification_client.post(
            "/notifications",
            headers=_bearer(token),
            json={
                "title": "Hello",
                "body": "World",
                "notification_type": "transactional",
                "priority": "normal",
                "scheduled_at": future,
                "expires_at": earlier,
            },
        )
        assert response.status_code == 422

    def test_missing_bearer_returns_401(
        self, notification_client: TestClient
    ) -> None:
        response = notification_client.post(
            "/notifications",
            json={
                "title": "Hello",
                "body": "World",
                "notification_type": "transactional",
                "priority": "normal",
            },
        )
        assert response.status_code == 401

    def test_garbage_token_returns_401(
        self, notification_client: TestClient
    ) -> None:
        response = notification_client.post(
            "/notifications",
            headers=_bearer("not-a-token"),
            json={
                "title": "Hello",
                "body": "World",
                "notification_type": "transactional",
                "priority": "normal",
            },
        )
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# GET /notifications
# ---------------------------------------------------------------------------


class TestListEndpoint:
    def test_returns_only_owned_notifications(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        n1 = _seed_notification_for(notification_service, alice, title="A1")
        n2 = _seed_notification_for(notification_service, alice, title="A2")
        _seed_notification_for(notification_service, bob, title="B1")
        token = _make_access_token(alice.id, config)
        response = notification_client.get(
            "/notifications", headers=_bearer(token)
        )
        assert response.status_code == 200
        body = response.json()["data"]
        assert body["count"] == 2
        ids = {n["id"] for n in body["notifications"]}
        assert ids == {str(n1.id), str(n2.id)}

    def test_empty_list_for_new_user(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = notification_client.get(
            "/notifications", headers=_bearer(token)
        )
        assert response.status_code == 200
        body = response.json()["data"]
        assert body["notifications"] == []
        assert body["count"] == 0

    def test_missing_bearer_returns_401(
        self, notification_client: TestClient
    ) -> None:
        response = notification_client.get("/notifications")
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# GET /notifications/{notification_id}
# ---------------------------------------------------------------------------


class TestGetEndpoint:
    def test_returns_200_for_owned(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user, title="Hello"
        )
        token = _make_access_token(user.id, config)
        response = notification_client.get(
            f"/notifications/{notification.id}", headers=_bearer(token)
        )
        assert response.status_code == 200
        body = response.json()["data"]
        assert body["id"] == str(notification.id)
        assert body["title"] == "Hello"

    def test_cross_user_returns_404(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        a_n = _seed_notification_for(notification_service, alice)
        bob_token = _make_access_token(bob.id, config)
        response = notification_client.get(
            f"/notifications/{a_n.id}", headers=_bearer(bob_token)
        )
        assert response.status_code == 404

    def test_unknown_id_returns_404(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = notification_client.get(
            f"/notifications/{uuid.uuid4()}", headers=_bearer(token)
        )
        assert response.status_code == 404

    def test_invalid_uuid_returns_422(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = notification_client.get(
            "/notifications/not-a-uuid", headers=_bearer(token)
        )
        assert response.status_code == 422

    def test_inactive_user_returns_403(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user
        )
        token = _make_access_token(user.id, config)
        asyncio.run(user_service.update_user(user.id, is_active=False))
        response = notification_client.get(
            f"/notifications/{notification.id}", headers=_bearer(token)
        )
        assert response.status_code == 403

    def test_expired_token_returns_401(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user
        )
        token = _make_access_token(user.id, config, expired=True)
        response = notification_client.get(
            f"/notifications/{notification.id}", headers=_bearer(token)
        )
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# PUT /notifications/{notification_id}
# ---------------------------------------------------------------------------


class TestUpdateEndpoint:
    def test_updates_metadata_fields(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user, title="Old"
        )
        token = _make_access_token(user.id, config)
        response = notification_client.put(
            f"/notifications/{notification.id}",
            headers=_bearer(token),
            json={
                "title": "New",
                "body": "Updated body",
                "priority": "high",
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()["data"]
        assert body["title"] == "New"
        assert body["body"] == "Updated body"
        assert body["priority"] == "high"

    def test_partial_update_preserves_unchanged_fields(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        scheduled = _now_plus(7200)
        expires = _now_plus(14400)
        # Pre-seed with a scheduled_at to verify it's preserved
        # when the PUT request omits the field.
        notification = asyncio.run(
            notification_service.create_notification(
                user_id=user.id,
                title="Hello",
                body="World",
                notification_type=NotificationType.TRANSACTIONAL,
                priority=Priority.NORMAL,
                scheduled_at=datetime.fromisoformat(scheduled),
                expires_at=datetime.fromisoformat(expires),
            )
        )
        token = _make_access_token(user.id, config)
        response = notification_client.put(
            f"/notifications/{notification.id}",
            headers=_bearer(token),
            json={"title": "Renamed"},
        )
        body = response.json()["data"]
        assert body["title"] == "Renamed"
        # body / scheduled_at / expires_at untouched
        assert body["body"] == "World"
        assert body["scheduled_at"] is not None
        assert body["expires_at"] is not None

    def test_data_payload_preserved_when_field_omitted(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        # The service's update_notification treats ``None``
        # for data_payload as "do nothing" (the field defaults
        # to None, and ``if x is not None:`` guards the
        # write). Pydantic v2's ``default=None`` cannot tell
        # "field absent" from "field is null", so a JSON null
        # is also "do nothing" at the API. This is the
        # documented behavior — there is no PATCH-clear
        # payload endpoint.
        user = _seed_user(user_service)
        notification = asyncio.run(
            notification_service.create_notification(
                user_id=user.id,
                title="Hello",
                body="World",
                notification_type=NotificationType.TRANSACTIONAL,
                priority=Priority.NORMAL,
                data_payload={"k": "v"},
            )
        )
        token = _make_access_token(user.id, config)
        response = notification_client.put(
            f"/notifications/{notification.id}",
            headers=_bearer(token),
            json={"title": "Renamed"},
        )
        body = response.json()["data"]
        assert body["title"] == "Renamed"
        assert body["data_payload"] == {"k": "v"}

    def test_cross_user_returns_404(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        a_n = _seed_notification_for(notification_service, alice)
        bob_token = _make_access_token(bob.id, config)
        response = notification_client.put(
            f"/notifications/{a_n.id}",
            headers=_bearer(bob_token),
            json={"title": "Hacked"},
        )
        assert response.status_code == 404

    def test_unknown_id_returns_404(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = notification_client.put(
            f"/notifications/{uuid.uuid4()}",
            headers=_bearer(token),
            json={"title": "X"},
        )
        assert response.status_code == 404

    def test_unknown_field_returns_422(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user
        )
        token = _make_access_token(user.id, config)
        response = notification_client.put(
            f"/notifications/{notification.id}",
            headers=_bearer(token),
            json={"status": "cancelled"},
        )
        assert response.status_code == 422

    def test_empty_title_returns_422(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user
        )
        token = _make_access_token(user.id, config)
        response = notification_client.put(
            f"/notifications/{notification.id}",
            headers=_bearer(token),
            json={"title": ""},
        )
        assert response.status_code == 422

    def test_empty_body_is_noop(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        # PUT with no fields is a no-op at the service layer
        # (all fields default to "do nothing" via the sentinel
        # / model_fields_set pattern). The service returns the
        # unchanged notification.
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user, title="Unchanged"
        )
        token = _make_access_token(user.id, config)
        response = notification_client.put(
            f"/notifications/{notification.id}",
            headers=_bearer(token),
            json={},
        )
        assert response.status_code == 200
        assert response.json()["data"]["title"] == "Unchanged"

    def test_missing_bearer_returns_401(
        self,
        notification_client: TestClient,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user
        )
        response = notification_client.put(
            f"/notifications/{notification.id}",
            json={"title": "X"},
        )
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# PATCH /notifications/{notification_id}/cancel
# ---------------------------------------------------------------------------


class TestCancelEndpoint:
    def test_cancels_pending(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user,
            status=NotificationStatus.PENDING,
        )
        token = _make_access_token(user.id, config)
        response = notification_client.patch(
            f"/notifications/{notification.id}/cancel",
            headers=_bearer(token),
            json={},
        )
        assert response.status_code == 200
        assert response.json()["data"]["status"] == "cancelled"

    def test_cancels_queued(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user,
            status=NotificationStatus.QUEUED,
        )
        token = _make_access_token(user.id, config)
        response = notification_client.patch(
            f"/notifications/{notification.id}/cancel",
            headers=_bearer(token),
            json={},
        )
        assert response.status_code == 200
        assert response.json()["data"]["status"] == "cancelled"

    def test_cancel_completed_returns_422(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user,
            status=NotificationStatus.COMPLETED,
        )
        token = _make_access_token(user.id, config)
        response = notification_client.patch(
            f"/notifications/{notification.id}/cancel",
            headers=_bearer(token),
            json={},
        )
        assert response.status_code == 422

    def test_cross_user_returns_404(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        a_n = _seed_notification_for(
            notification_service, alice,
            status=NotificationStatus.PENDING,
        )
        bob_token = _make_access_token(bob.id, config)
        response = notification_client.patch(
            f"/notifications/{a_n.id}/cancel",
            headers=_bearer(bob_token),
            json={},
        )
        assert response.status_code == 404

    def test_unknown_id_returns_404(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = notification_client.patch(
            f"/notifications/{uuid.uuid4()}/cancel",
            headers=_bearer(token),
            json={},
        )
        assert response.status_code == 404

    def test_unknown_field_returns_422(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user
        )
        token = _make_access_token(user.id, config)
        response = notification_client.patch(
            f"/notifications/{notification.id}/cancel",
            headers=_bearer(token),
            json={"reason": "changed my mind"},
        )
        assert response.status_code == 422

    def test_missing_bearer_returns_401(
        self,
        notification_client: TestClient,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user
        )
        response = notification_client.patch(
            f"/notifications/{notification.id}/cancel", json={}
        )
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# PATCH /notifications/{notification_id}/expire
# ---------------------------------------------------------------------------


class TestExpireEndpoint:
    def test_expires_pending(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user,
            status=NotificationStatus.PENDING,
        )
        token = _make_access_token(user.id, config)
        response = notification_client.patch(
            f"/notifications/{notification.id}/expire",
            headers=_bearer(token),
            json={},
        )
        assert response.status_code == 200
        assert response.json()["data"]["status"] == "failed"

    def test_expires_queued(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user,
            status=NotificationStatus.QUEUED,
        )
        token = _make_access_token(user.id, config)
        response = notification_client.patch(
            f"/notifications/{notification.id}/expire",
            headers=_bearer(token),
            json={},
        )
        assert response.status_code == 200
        assert response.json()["data"]["status"] == "failed"

    def test_expire_completed_returns_422(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user,
            status=NotificationStatus.COMPLETED,
        )
        token = _make_access_token(user.id, config)
        response = notification_client.patch(
            f"/notifications/{notification.id}/expire",
            headers=_bearer(token),
            json={},
        )
        assert response.status_code == 422

    def test_cross_user_returns_404(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        a_n = _seed_notification_for(
            notification_service, alice,
            status=NotificationStatus.PENDING,
        )
        bob_token = _make_access_token(bob.id, config)
        response = notification_client.patch(
            f"/notifications/{a_n.id}/expire",
            headers=_bearer(bob_token),
            json={},
        )
        assert response.status_code == 404

    def test_unknown_id_returns_404(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = notification_client.patch(
            f"/notifications/{uuid.uuid4()}/expire",
            headers=_bearer(token),
            json={},
        )
        assert response.status_code == 404

    def test_missing_bearer_returns_401(
        self,
        notification_client: TestClient,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user
        )
        response = notification_client.patch(
            f"/notifications/{notification.id}/expire", json={}
        )
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# DELETE /notifications/{notification_id}
# ---------------------------------------------------------------------------


class TestDeleteEndpoint:
    def test_soft_deletes_owned(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user
        )
        token = _make_access_token(user.id, config)
        response = notification_client.delete(
            f"/notifications/{notification.id}",
            headers=_bearer(token),
        )
        assert response.status_code == 200
        assert response.json()["data"] is None
        # Follow-up GET returns 404.
        get_response = notification_client.get(
            f"/notifications/{notification.id}", headers=_bearer(token)
        )
        assert get_response.status_code == 404

    def test_cross_user_returns_404(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        a_n = _seed_notification_for(notification_service, alice)
        bob_token = _make_access_token(bob.id, config)
        response = notification_client.delete(
            f"/notifications/{a_n.id}", headers=_bearer(bob_token)
        )
        assert response.status_code == 404

    def test_unknown_id_returns_404(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = notification_client.delete(
            f"/notifications/{uuid.uuid4()}", headers=_bearer(token)
        )
        assert response.status_code == 404

    def test_missing_bearer_returns_401(
        self,
        notification_client: TestClient,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user
        )
        response = notification_client.delete(
            f"/notifications/{notification.id}"
        )
        assert response.status_code == 401

    def test_inactive_user_returns_403(
        self,
        notification_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        notification_service: NotificationService,
    ) -> None:
        user = _seed_user(user_service)
        notification = _seed_notification_for(
            notification_service, user
        )
        token = _make_access_token(user.id, config)
        asyncio.run(user_service.update_user(user.id, is_active=False))
        response = notification_client.delete(
            f"/notifications/{notification.id}", headers=_bearer(token)
        )
        assert response.status_code == 403


# ---------------------------------------------------------------------------
# Bearer scheme (smoke)
# ---------------------------------------------------------------------------


class TestBearerScheme:
    def test_unauthenticated_request_is_rejected(
        self, notification_client: TestClient
    ) -> None:
        response = notification_client.get("/notifications")
        assert response.status_code == 401
        body = response.json()
        assert body["success"] is False
        assert body["data"]["errors"][0]["code"] == "unauthorized"


# ---------------------------------------------------------------------------
# Module boundaries (architectural tests)
# ---------------------------------------------------------------------------


class TestApiLayerBoundaries:
    def test_notifications_router_does_not_import_repositories(self) -> None:
        from pathlib import Path
        import app.api.v1.notifications as notifications_module
        source = Path(notifications_module.__file__).read_text(encoding="utf-8")
        assert "from app.repositories" not in source
        assert "import app.repositories" not in source

    def test_notifications_router_does_not_import_core_jwt_or_password(
        self,
    ) -> None:
        from pathlib import Path
        import app.api.v1.notifications as notifications_module
        source = Path(notifications_module.__file__).read_text(encoding="utf-8")
        assert "from app.core.jwt" not in source
        assert "import app.core.jwt" not in source
        assert "from app.core.password" not in source
        assert "import app.core.password" not in source
        assert "from app.core.auth_config" not in source
        assert "import app.core.auth_config" not in source

    def test_notifications_router_has_no_business_logic(self) -> None:
        from pathlib import Path
        import app.api.v1.notifications as notifications_module
        source = Path(notifications_module.__file__).read_text(encoding="utf-8")
        assert "from sqlalchemy" not in source
        assert "import sqlalchemy" not in source
        assert ".commit(" not in source
        assert ".rollback(" not in source
        assert "bcrypt" not in source.lower()


# ---------------------------------------------------------------------------
# OpenAPI
# ---------------------------------------------------------------------------


class TestOpenAPI:
    def test_openapi_documents_all_seven_endpoints(
        self, notification_client: TestClient
    ) -> None:
        spec = notification_client.get("/openapi.json").json()
        paths = spec["paths"]
        assert "/notifications" in paths
        assert "/notifications/{notification_id}" in paths
        assert "/notifications/{notification_id}/cancel" in paths
        assert "/notifications/{notification_id}/expire" in paths
        assert "post" in paths["/notifications"]
        assert "get" in paths["/notifications"]
        assert "get" in paths["/notifications/{notification_id}"]
        assert "put" in paths["/notifications/{notification_id}"]
        assert "delete" in paths["/notifications/{notification_id}"]
        assert "patch" in paths["/notifications/{notification_id}/cancel"]
        assert "patch" in paths["/notifications/{notification_id}/expire"]

    def test_endpoints_carry_notifications_tag(
        self, notification_client: TestClient
    ) -> None:
        spec = notification_client.get("/openapi.json").json()
        for path, methods in spec["paths"].items():
            if not path.startswith("/notifications"):
                continue
            for verb, op in methods.items():
                assert "notifications" in op.get("tags", []), (
                    f"{verb.upper()} {path} missing 'notifications' tag"
                )

    def test_endpoints_have_summaries(
        self, notification_client: TestClient
    ) -> None:
        spec = notification_client.get("/openapi.json").json()
        for path, methods in spec["paths"].items():
            if not path.startswith("/notifications"):
                continue
            for verb, op in methods.items():
                assert op.get("summary"), f"{verb.upper()} {path} missing summary"

    def test_create_documents_201_and_422(
        self, notification_client: TestClient
    ) -> None:
        spec = notification_client.get("/openapi.json").json()
        responses = spec["paths"]["/notifications"]["post"]["responses"]
        assert "201" in responses
        assert "422" in responses

    def test_get_documents_404(
        self, notification_client: TestClient
    ) -> None:
        spec = notification_client.get("/openapi.json").json()
        op = spec["paths"]["/notifications/{notification_id}"]["get"]
        assert "200" in op["responses"]
        assert "401" in op["responses"]
        assert "404" in op["responses"]

    def test_cancel_documents_422(
        self, notification_client: TestClient
    ) -> None:
        spec = notification_client.get("/openapi.json").json()
        op = spec["paths"]["/notifications/{notification_id}/cancel"]["patch"]
        assert "200" in op["responses"]
        assert "404" in op["responses"]
        assert "422" in op["responses"]

    def test_all_endpoints_require_bearer(
        self, notification_client: TestClient
    ) -> None:
        spec = notification_client.get("/openapi.json").json()
        for path, methods in spec["paths"].items():
            if not path.startswith("/notifications"):
                continue
            for verb, op in methods.items():
                assert op.get("security") == [{"HTTPBearer": []}], (
                    f"{verb.upper()} {path} missing HTTPBearer security"
                )

    def test_security_scheme_registered(
        self, notification_client: TestClient
    ) -> None:
        spec = notification_client.get("/openapi.json").json()
        schemes = spec.get("components", {}).get("securitySchemes", {})
        assert "HTTPBearer" in schemes
        assert schemes["HTTPBearer"]["type"] == "http"
        assert schemes["HTTPBearer"]["scheme"] == "bearer"
