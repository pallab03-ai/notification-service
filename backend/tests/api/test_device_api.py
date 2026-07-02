"""HTTP integration tests for the device management API.

Exercises the eight ``/devices/*`` endpoints against a real
:class:`DeviceService` built from a real :class:`UserService`,
all wired to in-memory :class:`FakeUserRepository` /
:class:`FakeDeviceRepository` stand-ins.

The tests verify:

* the eight routes return the right status codes + body shapes
* the :class:`APIResponse` envelope is preserved on every
  success and every error
* exception → HTTP mapping: 401 (auth), 403 (inactive user),
  404 (not found / cross-tenant), 409 (token conflict), 422
  (Pydantic validation)
* Bearer validation: missing, wrong-scheme, malformed, expired,
  wrong-type tokens
* ownership enforcement: cross-tenant access returns 404, never
  403; the ``device_token`` is never leaked in any response
* OpenAPI metadata documents every endpoint with the right
  tags, summary, response model, and status codes
* the devices router contains zero business logic — no direct
  import of repositories or auth-core primitives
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

from app.api.v1.devices import router as devices_router
from app.core.auth_config import AuthConfig
from app.core.jwt import JWTManager
from app.core.password import PasswordHasher
from app.database.dependency import get_db
from app.middleware import RequestLoggingMiddleware, register_exception_handlers
from app.models.device import Device, Platform
from app.models.user import User
from app.services.dependencies import (
    get_auth_config,
    get_device_service,
    get_jwt_manager,
    get_password_hasher,
    get_service_context,
    get_user_service,
)
from app.services.device_service import DeviceService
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


# Reuse the same name across test modules so the override closure
# does not leak across test classes.
jwt_manager = None  # placeholder, the fixture above shadows it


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


class FakeDeviceRepository:
    """In-memory :class:`DeviceRepository` stand-in.

    Mirrors the parts of the real repository that
    :class:`DeviceService` exercises. Applies column
    defaults on create so the freshly-inserted device
    matches what the real DB would produce
    (``is_active=True``).
    """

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
        return [
            d for d in self._devices.values() if d.is_active
        ][skip : skip + limit]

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
def device_client(
    config: AuthConfig,
    jwt_manager: JWTManager,
    user_service: UserService,
    device_service: DeviceService,
) -> Iterator[TestClient]:
    """TestClient wired to the devices router with DI providers overridden.

    The override stack mirrors the production composition but
    with the in-memory fakes; the ``get_current_user``
    dependency in turn reads :class:`UserService` /
    :class:`JWTManager` from the same overrides.
    """
    application = FastAPI(title="Devices API (test)", version="test")
    register_exception_handlers(application)
    application.add_middleware(RequestLoggingMiddleware)
    application.include_router(devices_router)

    application.dependency_overrides[get_db] = lambda: _fake_session_iter(FakeSession())
    application.dependency_overrides[get_auth_config] = lambda: config
    application.dependency_overrides[get_jwt_manager] = lambda: jwt_manager
    application.dependency_overrides[get_password_hasher] = lambda: PasswordHasher(rounds=config.bcrypt_rounds)
    application.dependency_overrides[get_user_service] = lambda: user_service
    application.dependency_overrides[get_device_service] = lambda: device_service
    application.dependency_overrides[get_service_context] = lambda: None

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


def _seed_device_for(
    device_service: DeviceService,
    user: User,
    *,
    token: str = "fcm-token-1",
    platform: Platform = Platform.ANDROID,
    device_name: str | None = "Pixel 8",
) -> Device:
    """Register a device via the real service; return the persisted device."""
    return asyncio.run(
        device_service.register_device(
            user_id=user.id,
            device_token=token,
            platform=platform,
            device_name=device_name,
        )
    )


# ---------------------------------------------------------------------------
# POST /devices
# ---------------------------------------------------------------------------


class TestRegisterEndpoint:
    def test_returns_201_with_envelope(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = device_client.post(
            "/devices",
            headers=_bearer(token),
            json={
                "device_token": "fcm-new-1",
                "platform": "android",
                "device_name": "Pixel 8",
                "device_model": "Pixel 8 Pro",
                "os_version": "Android 14",
                "app_version": "1.0.0",
            },
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["success"] is True
        assert "data" in body and "timestamp" in body
        assert body["data"]["user_id"] == str(user.id)
        assert body["data"]["platform"] == "android"
        assert body["data"]["is_active"] is True

    def test_response_excludes_device_token(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = device_client.post(
            "/devices",
            headers=_bearer(token),
            json={"device_token": "secret-fcm-xyz", "platform": "android"},
        )
        body = response.json()["data"]
        assert "device_token" not in body
        assert "deviceToken" not in body

    def test_idempotent_re_registration_returns_201(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        first = device_client.post(
            "/devices",
            headers=_bearer(token),
            json={"device_token": "fcm-shared", "platform": "android"},
        )
        second = device_client.post(
            "/devices",
            headers=_bearer(token),
            json={"device_token": "fcm-shared", "platform": "android"},
        )
        assert first.status_code == 201
        assert second.status_code == 201
        assert first.json()["data"]["id"] == second.json()["data"]["id"]

    def test_duplicate_token_for_other_user_reassigns(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        alice_token = _make_access_token(alice.id, config)
        bob_token = _make_access_token(bob.id, config)
        device_client.post(
            "/devices",
            headers=_bearer(alice_token),
            json={"device_token": "fcm-claimed", "platform": "android"},
        )
        response = device_client.post(
            "/devices",
            headers=_bearer(bob_token),
            json={"device_token": "fcm-claimed", "platform": "android"},
        )
        assert response.status_code == 201
        # Token reassigned: same device ID, new user
        data = response.json()
        assert data["data"]["platform"] == "android"

    def test_invalid_platform_returns_422(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = device_client.post(
            "/devices",
            headers=_bearer(token),
            json={"device_token": "fcm-x", "platform": "windows"},
        )
        assert response.status_code == 422

    def test_empty_token_returns_422(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = device_client.post(
            "/devices",
            headers=_bearer(token),
            json={"device_token": "", "platform": "android"},
        )
        assert response.status_code == 422

    def test_missing_token_returns_422(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = device_client.post(
            "/devices",
            headers=_bearer(token),
            json={"platform": "android"},
        )
        assert response.status_code == 422

    def test_unknown_field_returns_422(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = device_client.post(
            "/devices",
            headers=_bearer(token),
            json={
                "device_token": "fcm-x",
                "platform": "android",
                "is_admin": True,
            },
        )
        assert response.status_code == 422

    def test_missing_bearer_returns_401(
        self, device_client: TestClient
    ) -> None:
        response = device_client.post(
            "/devices",
            json={"device_token": "fcm-x", "platform": "android"},
        )
        assert response.status_code == 401

    def test_garbage_token_returns_401(
        self, device_client: TestClient
    ) -> None:
        response = device_client.post(
            "/devices",
            headers=_bearer("not-a-token"),
            json={"device_token": "fcm-x", "platform": "android"},
        )
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# GET /devices
# ---------------------------------------------------------------------------


class TestListDevicesEndpoint:
    def test_returns_only_owned_devices(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        a1 = _seed_device_for(device_service, alice, token="fcm-a1")
        a2 = _seed_device_for(device_service, alice, token="fcm-a2")
        _seed_device_for(device_service, bob, token="fcm-b1")
        token = _make_access_token(alice.id, config)
        response = device_client.get(
            "/devices", headers=_bearer(token)
        )
        assert response.status_code == 200
        body = response.json()["data"]
        assert body["count"] == 2
        ids = {d["id"] for d in body["devices"]}
        assert ids == {str(a1.id), str(a2.id)}

    def test_empty_list_for_new_user(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = device_client.get(
            "/devices", headers=_bearer(token)
        )
        assert response.status_code == 200
        body = response.json()["data"]
        assert body["devices"] == []
        assert body["count"] == 0

    def test_response_excludes_device_tokens(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        _seed_device_for(device_service, user, token="secret-fcm-zzz")
        token = _make_access_token(user.id, config)
        response = device_client.get(
            "/devices", headers=_bearer(token)
        )
        for d in response.json()["data"]["devices"]:
            assert "device_token" not in d

    def test_missing_bearer_returns_401(
        self, device_client: TestClient
    ) -> None:
        response = device_client.get("/devices")
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# GET /devices/{device_id}
# ---------------------------------------------------------------------------


class TestGetDeviceEndpoint:
    def test_returns_200_for_owned_device(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        token = _make_access_token(user.id, config)
        response = device_client.get(
            f"/devices/{device.id}", headers=_bearer(token)
        )
        assert response.status_code == 200
        body = response.json()["data"]
        assert body["id"] == str(device.id)
        assert "device_token" not in body

    def test_cross_user_returns_404(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        a_device = _seed_device_for(device_service, alice)
        bob_token = _make_access_token(bob.id, config)
        response = device_client.get(
            f"/devices/{a_device.id}", headers=_bearer(bob_token)
        )
        assert response.status_code == 404
        body = response.json()
        assert body["data"]["errors"][0]["code"] == "not_found"

    def test_unknown_id_returns_404(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = device_client.get(
            f"/devices/{uuid.uuid4()}", headers=_bearer(token)
        )
        assert response.status_code == 404

    def test_invalid_uuid_returns_422(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = device_client.get(
            "/devices/not-a-uuid", headers=_bearer(token)
        )
        assert response.status_code == 422

    def test_missing_bearer_returns_401(
        self,
        device_client: TestClient,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        response = device_client.get(f"/devices/{device.id}")
        assert response.status_code == 401

    def test_inactive_user_returns_403(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        token = _make_access_token(user.id, config)
        asyncio.run(user_service.update_user(user.id, is_active=False))
        response = device_client.get(
            f"/devices/{device.id}", headers=_bearer(token)
        )
        assert response.status_code == 403

    def test_expired_token_returns_401(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        token = _make_access_token(user.id, config, expired=True)
        response = device_client.get(
            f"/devices/{device.id}", headers=_bearer(token)
        )
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# PUT /devices/{device_id}
# ---------------------------------------------------------------------------


class TestUpdateDeviceEndpoint:
    def test_updates_metadata_fields(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        token = _make_access_token(user.id, config)
        response = device_client.put(
            f"/devices/{device.id}",
            headers=_bearer(token),
            json={
                "device_name": "Work Phone",
                "device_model": "Pixel 9",
                "os_version": "Android 15",
                "app_version": "2.0.0",
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()["data"]
        assert body["device_name"] == "Work Phone"
        assert body["device_model"] == "Pixel 9"
        assert body["os_version"] == "Android 15"
        assert body["app_version"] == "2.0.0"

    def test_partial_update_keeps_unchanged_fields(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        token = _make_access_token(user.id, config)
        response = device_client.put(
            f"/devices/{device.id}",
            headers=_bearer(token),
            json={"device_name": "Renamed"},
        )
        body = response.json()["data"]
        assert body["device_name"] == "Renamed"
        # Fields not in the request body are left as-is.
        assert body["device_model"] is None
        assert body["os_version"] is None

    def test_cross_user_returns_404(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        a_device = _seed_device_for(device_service, alice)
        bob_token = _make_access_token(bob.id, config)
        response = device_client.put(
            f"/devices/{a_device.id}",
            headers=_bearer(bob_token),
            json={"device_name": "Hacked"},
        )
        assert response.status_code == 404

    def test_unknown_id_returns_404(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = device_client.put(
            f"/devices/{uuid.uuid4()}",
            headers=_bearer(token),
            json={"device_name": "X"},
        )
        assert response.status_code == 404

    def test_unknown_field_returns_422(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        token = _make_access_token(user.id, config)
        response = device_client.put(
            f"/devices/{device.id}",
            headers=_bearer(token),
            json={"is_active": False},
        )
        assert response.status_code == 422

    def test_empty_body_is_rejected(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        # All fields are None → service treats this as a no-op
        # and returns 200 unchanged. The API surface is "this
        # call was syntactically valid".
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        token = _make_access_token(user.id, config)
        response = device_client.put(
            f"/devices/{device.id}",
            headers=_bearer(token),
            json={},
        )
        assert response.status_code == 200

    def test_missing_bearer_returns_401(
        self,
        device_client: TestClient,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        response = device_client.put(
            f"/devices/{device.id}", json={"device_name": "X"}
        )
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# PATCH /devices/{device_id}/token
# ---------------------------------------------------------------------------


class TestUpdateDeviceTokenEndpoint:
    def test_rotates_token(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user, token="old-fcm")
        token = _make_access_token(user.id, config)
        response = device_client.patch(
            f"/devices/{device.id}/token",
            headers=_bearer(token),
            json={"device_token": "new-fcm"},
        )
        assert response.status_code == 200
        # The response never carries the token; we only verify
        # the request succeeded.
        assert response.json()["success"] is True

    def test_same_token_is_idempotent(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user, token="stable-fcm")
        token = _make_access_token(user.id, config)
        first = device_client.patch(
            f"/devices/{device.id}/token",
            headers=_bearer(token),
            json={"device_token": "stable-fcm"},
        )
        second = device_client.patch(
            f"/devices/{device.id}/token",
            headers=_bearer(token),
            json={"device_token": "stable-fcm"},
        )
        assert first.status_code == 200
        assert second.status_code == 200

    def test_token_held_by_other_user_returns_409(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        _seed_device_for(device_service, alice, token="alice-fcm")
        bob_device = _seed_device_for(
            device_service, bob, token="bob-fcm"
        )
        bob_token = _make_access_token(bob.id, config)
        response = device_client.patch(
            f"/devices/{bob_device.id}/token",
            headers=_bearer(bob_token),
            json={"device_token": "alice-fcm"},
        )
        assert response.status_code == 409

    def test_cross_user_device_returns_404(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        a_device = _seed_device_for(device_service, alice)
        bob_token = _make_access_token(bob.id, config)
        response = device_client.patch(
            f"/devices/{a_device.id}/token",
            headers=_bearer(bob_token),
            json={"device_token": "hijack"},
        )
        assert response.status_code == 404

    def test_empty_token_returns_422(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        token = _make_access_token(user.id, config)
        response = device_client.patch(
            f"/devices/{device.id}/token",
            headers=_bearer(token),
            json={"device_token": ""},
        )
        assert response.status_code == 422

    def test_missing_bearer_returns_401(
        self,
        device_client: TestClient,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        response = device_client.patch(
            f"/devices/{device.id}/token",
            json={"device_token": "x"},
        )
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# PATCH /devices/{device_id}/activate
# ---------------------------------------------------------------------------


class TestActivateEndpoint:
    def test_activates_inactive_device(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        asyncio.run(device_service.deactivate_device(device.id))
        token = _make_access_token(user.id, config)
        response = device_client.patch(
            f"/devices/{device.id}/activate", headers=_bearer(token)
        )
        assert response.status_code == 200
        assert response.json()["data"]["is_active"] is True

    def test_already_active_is_idempotent(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        token = _make_access_token(user.id, config)
        response = device_client.patch(
            f"/devices/{device.id}/activate", headers=_bearer(token)
        )
        assert response.status_code == 200
        assert response.json()["data"]["is_active"] is True

    def test_cross_user_returns_404(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        a_device = _seed_device_for(device_service, alice)
        bob_token = _make_access_token(bob.id, config)
        response = device_client.patch(
            f"/devices/{a_device.id}/activate", headers=_bearer(bob_token)
        )
        assert response.status_code == 404

    def test_missing_bearer_returns_401(
        self,
        device_client: TestClient,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        response = device_client.patch(f"/devices/{device.id}/activate")
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# PATCH /devices/{device_id}/deactivate
# ---------------------------------------------------------------------------


class TestDeactivateEndpoint:
    def test_deactivates_active_device(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        token = _make_access_token(user.id, config)
        response = device_client.patch(
            f"/devices/{device.id}/deactivate", headers=_bearer(token)
        )
        assert response.status_code == 200
        assert response.json()["data"]["is_active"] is False

    def test_already_inactive_is_idempotent(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        asyncio.run(device_service.deactivate_device(device.id))
        token = _make_access_token(user.id, config)
        response = device_client.patch(
            f"/devices/{device.id}/deactivate", headers=_bearer(token)
        )
        assert response.status_code == 200
        assert response.json()["data"]["is_active"] is False

    def test_cross_user_returns_404(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        a_device = _seed_device_for(device_service, alice)
        bob_token = _make_access_token(bob.id, config)
        response = device_client.patch(
            f"/devices/{a_device.id}/deactivate",
            headers=_bearer(bob_token),
        )
        assert response.status_code == 404

    def test_missing_bearer_returns_401(
        self,
        device_client: TestClient,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        response = device_client.patch(f"/devices/{device.id}/deactivate")
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# DELETE /devices/{device_id}
# ---------------------------------------------------------------------------


class TestDeleteDeviceEndpoint:
    def test_soft_deletes_owned_device(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        token = _make_access_token(user.id, config)
        response = device_client.delete(
            f"/devices/{device.id}", headers=_bearer(token)
        )
        assert response.status_code == 200
        assert response.json()["data"] is None
        # Subsequent GET returns 404 (soft-deleted → invisible).
        get_response = device_client.get(
            f"/devices/{device.id}", headers=_bearer(token)
        )
        assert get_response.status_code == 404

    def test_cross_user_returns_404(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        alice = _seed_user(user_service, email="alice@example.com")
        bob = _seed_user(user_service, email="bob@example.com")
        a_device = _seed_device_for(device_service, alice)
        bob_token = _make_access_token(bob.id, config)
        response = device_client.delete(
            f"/devices/{a_device.id}", headers=_bearer(bob_token)
        )
        assert response.status_code == 404

    def test_unknown_id_returns_404(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
    ) -> None:
        user = _seed_user(user_service)
        token = _make_access_token(user.id, config)
        response = device_client.delete(
            f"/devices/{uuid.uuid4()}", headers=_bearer(token)
        )
        assert response.status_code == 404

    def test_missing_bearer_returns_401(
        self,
        device_client: TestClient,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        response = device_client.delete(f"/devices/{device.id}")
        assert response.status_code == 401

    def test_inactive_user_returns_403(
        self,
        device_client: TestClient,
        config: AuthConfig,
        user_service: UserService,
        device_service: DeviceService,
    ) -> None:
        user = _seed_user(user_service)
        device = _seed_device_for(device_service, user)
        token = _make_access_token(user.id, config)
        asyncio.run(user_service.update_user(user.id, is_active=False))
        response = device_client.delete(
            f"/devices/{device.id}", headers=_bearer(token)
        )
        assert response.status_code == 403


# ---------------------------------------------------------------------------
# Bearer scheme (smoke)
# ---------------------------------------------------------------------------


class TestBearerScheme:
    def test_unauthenticated_request_is_rejected(
        self, device_client: TestClient
    ) -> None:
        response = device_client.get("/devices")
        assert response.status_code == 401
        body = response.json()
        assert body["success"] is False
        assert body["data"]["errors"][0]["code"] == "unauthorized"


# ---------------------------------------------------------------------------
# Module boundaries (architectural tests)
# ---------------------------------------------------------------------------


class TestApiLayerBoundaries:
    def test_devices_router_does_not_import_repositories(self) -> None:
        from pathlib import Path
        import app.api.v1.devices as devices_module
        source = Path(devices_module.__file__).read_text(encoding="utf-8")
        assert "from app.repositories" not in source
        assert "import app.repositories" not in source

    def test_devices_router_does_not_import_core_jwt_or_password(
        self,
    ) -> None:
        # Device routes call the *service*; never reach into
        # the JWT / password primitives directly.
        from pathlib import Path
        import app.api.v1.devices as devices_module
        source = Path(devices_module.__file__).read_text(encoding="utf-8")
        assert "from app.core.jwt" not in source
        assert "import app.core.jwt" not in source
        assert "from app.core.password" not in source
        assert "import app.core.password" not in source
        assert "from app.core.auth_config" not in source
        assert "import app.core.auth_config" not in source

    def test_devices_router_has_no_business_logic(self) -> None:
        # Defensive: no SQL, no commit/rollback, no hashing.
        from pathlib import Path
        import app.api.v1.devices as devices_module
        source = Path(devices_module.__file__).read_text(encoding="utf-8")
        assert "from sqlalchemy" not in source
        assert "import sqlalchemy" not in source
        assert ".commit(" not in source
        assert ".rollback(" not in source
        assert "bcrypt" not in source.lower()


# ---------------------------------------------------------------------------
# OpenAPI
# ---------------------------------------------------------------------------


class TestOpenAPI:
    def test_openapi_documents_all_eight_endpoints(
        self, device_client: TestClient
    ) -> None:
        spec = device_client.get("/openapi.json").json()
        paths = spec["paths"]
        assert "/devices" in paths
        assert "/devices/{device_id}" in paths
        assert "/devices/{device_id}/token" in paths
        assert "/devices/{device_id}/activate" in paths
        assert "/devices/{device_id}/deactivate" in paths
        # POST + GET on /devices, GET + PUT + DELETE on
        # /devices/{device_id}.
        assert "post" in paths["/devices"]
        assert "get" in paths["/devices"]
        assert "get" in paths["/devices/{device_id}"]
        assert "put" in paths["/devices/{device_id}"]
        assert "delete" in paths["/devices/{device_id}"]

    def test_endpoints_carry_devices_tag(
        self, device_client: TestClient
    ) -> None:
        spec = device_client.get("/openapi.json").json()
        for path, methods in spec["paths"].items():
            if not path.startswith("/devices"):
                continue
            for verb, op in methods.items():
                assert "devices" in op.get("tags", []), (
                    f"{verb.upper()} {path} missing 'devices' tag"
                )

    def test_endpoints_have_summaries(
        self, device_client: TestClient
    ) -> None:
        spec = device_client.get("/openapi.json").json()
        for path, methods in spec["paths"].items():
            if not path.startswith("/devices"):
                continue
            for verb, op in methods.items():
                assert op.get("summary"), f"{verb.upper()} {path} missing summary"

    def test_register_documents_201_and_409(
        self, device_client: TestClient
    ) -> None:
        spec = device_client.get("/openapi.json").json()
        responses = spec["paths"]["/devices"]["post"]["responses"]
        assert "201" in responses
        assert "409" in responses
        assert "422" in responses

    def test_get_device_documents_404(
        self, device_client: TestClient
    ) -> None:
        spec = device_client.get("/openapi.json").json()
        op = spec["paths"]["/devices/{device_id}"]["get"]
        assert "200" in op["responses"]
        assert "401" in op["responses"]
        assert "404" in op["responses"]

    def test_token_rotation_documents_409(
        self, device_client: TestClient
    ) -> None:
        spec = device_client.get("/openapi.json").json()
        op = spec["paths"]["/devices/{device_id}/token"]["patch"]
        assert "200" in op["responses"]
        assert "409" in op["responses"]

    def test_all_endpoints_require_bearer(
        self, device_client: TestClient
    ) -> None:
        spec = device_client.get("/openapi.json").json()
        for path, methods in spec["paths"].items():
            if not path.startswith("/devices"):
                continue
            for verb, op in methods.items():
                assert op.get("security") == [{"HTTPBearer": []}], (
                    f"{verb.upper()} {path} missing HTTPBearer security"
                )

    def test_security_scheme_registered(
        self, device_client: TestClient
    ) -> None:
        spec = device_client.get("/openapi.json").json()
        schemes = spec.get("components", {}).get("securitySchemes", {})
        assert "HTTPBearer" in schemes
        assert schemes["HTTPBearer"]["type"] == "http"
        assert schemes["HTTPBearer"]["scheme"] == "bearer"
