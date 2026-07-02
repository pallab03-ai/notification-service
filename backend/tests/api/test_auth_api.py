"""HTTP integration tests for the auth API.

Exercises the six ``/auth/*`` endpoints against a real
:class:`AuthService` built from a real
:class:`UserService` + a real :class:`PasswordHasher` +
a real :class:`JWTManager`, all wired to an in-memory
:class:`FakeUserRepository` and a stand-in :class:`FakeSession`.

The tests verify:

* the six routes return the right status codes + body shapes
* the :class:`APIResponse` envelope is preserved on every
  success and every error
* exception → HTTP mapping: 401 (auth), 403 (authorization),
  404 (not found), 409 (conflict), 422 (validation)
* Bearer validation: missing, wrong-scheme, malformed,
  expired, wrong-type tokens
* ``get_current_user`` correctly rejects deleted / inactive
  users after the token is issued
* OpenAPI metadata documents every endpoint with the right
  tags, summary, response model, and status codes
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from jose import jwt as jose_jwt

from app.api.dependencies import translate_service_errors
from app.api.v1.auth import router as auth_router
from app.core.auth_config import AuthConfig
from app.core.exceptions import (
    AuthenticationException,
    ExpiredTokenException,
    InvalidTokenException,
)
from app.core.jwt import JWTManager
from app.core.password import PasswordHasher
from app.database.dependency import get_db
from app.models.user import User
from app.middleware import RequestLoggingMiddleware, register_exception_handlers
from app.services.auth_service import AuthService
from app.services.dependencies import (
    get_auth_config,
    get_auth_service,
    get_jwt_manager,
    get_password_hasher,
    get_service_context,
    get_user_service,
)
from app.services.exceptions import (
    AuthorizationException,
    ConflictException,
    NotFoundException,
    ValidationException,
)
from app.services.user_service import UserService


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


_TEST_SECRET = "abcdef1234567890ABCDEFGHIJKLMNOPQRSTUVWXYZabcd"
_TEST_PASSWORD = "StrongPass1!"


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

    Mirrors the parts of the real repository that
    :class:`UserService` exercises. Applies column defaults
    on create so the freshly-inserted user matches what the
    real DB would produce (``is_active=True``,
    ``is_verified=False``).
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


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def config() -> AuthConfig:
    return _test_config()


@pytest.fixture
def hasher(config: AuthConfig) -> PasswordHasher:
    return PasswordHasher(rounds=config.bcrypt_rounds)


@pytest.fixture
def jwt_manager(config: AuthConfig) -> JWTManager:
    return JWTManager(config)


@pytest.fixture
def fake_session() -> FakeSession:
    return FakeSession()


@pytest.fixture
def fake_repo(fake_session: FakeSession) -> FakeUserRepository:
    return FakeUserRepository(fake_session)


@pytest.fixture
def user_service(
    fake_session: FakeSession, fake_repo: FakeUserRepository
) -> UserService:
    return UserService(repository=fake_repo, session=fake_session)


@pytest.fixture
def auth_service(
    user_service: UserService,
    hasher: PasswordHasher,
    jwt_manager: JWTManager,
    fake_session: FakeSession,
) -> AuthService:
    return AuthService(
        user_service=user_service,
        password_hasher=hasher,
        jwt_manager=jwt_manager,
        session=fake_session,
    )


@pytest.fixture
def auth_client(
    config: AuthConfig,
    hasher: PasswordHasher,
    jwt_manager: JWTManager,
    user_service: UserService,
    auth_service: AuthService,
) -> Iterator[TestClient]:
    """TestClient wired to the auth router with all DI providers overridden.

    The override stack:

    * ``get_db`` → :class:`FakeSession` (one per request)
    * ``get_auth_config`` → the test-friendly :class:`AuthConfig`
    * ``get_password_hasher`` → real :class:`PasswordHasher`
    * ``get_jwt_manager`` → real :class:`JWTManager`
    * ``get_user_service`` → the test's :class:`UserService`
    * ``get_auth_service`` → the test's :class:`AuthService`
    """
    application = FastAPI(title="Auth API (test)", version="test")
    register_exception_handlers(application)
    application.add_middleware(RequestLoggingMiddleware)
    application.include_router(auth_router)

    application.dependency_overrides[get_db] = lambda: fake_session_maker(FakeSession())
    application.dependency_overrides[get_auth_config] = lambda: config
    application.dependency_overrides[get_password_hasher] = lambda: hasher
    application.dependency_overrides[get_jwt_manager] = lambda: jwt_manager
    application.dependency_overrides[get_user_service] = lambda: user_service
    application.dependency_overrides[get_auth_service] = lambda: auth_service
    # No-op: get_current_user depends on this but the default
    # factory is harmless when nothing reads the context.
    application.dependency_overrides[get_service_context] = lambda: None

    with TestClient(application) as test_client:
        yield test_client


def fake_session_maker(session: FakeSession) -> Iterator[FakeSession]:
    """Yield one session per request; close on exit (like the real :func:`get_db`)."""
    try:
        yield session
    finally:
        pass  # FakeSession.close() is a mock; nothing to do.


def _register(
    client: TestClient,
    email: str = "alice@example.com",
    password: str = _TEST_PASSWORD,
    full_name: str | None = "Alice",
) -> dict[str, Any]:
    body: dict[str, Any] = {"email": email, "password": password}
    if full_name is not None:
        body["full_name"] = full_name
    response = client.post("/auth/register", json=body)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# POST /auth/register
# ---------------------------------------------------------------------------


class TestRegisterEndpoint:
    def test_returns_201_with_envelope(self, auth_client: TestClient) -> None:
        response = auth_client.post(
            "/auth/register",
            json={"email": "alice@example.com", "password": _TEST_PASSWORD},
        )
        assert response.status_code == 201
        body = response.json()
        assert body["success"] is True
        assert "data" in body and "timestamp" in body
        assert body["data"]["user"]["email"] == "alice@example.com"
        assert body["data"]["access_token"]
        assert body["data"]["refresh_token"]
        assert body["data"]["token_type"] == "bearer"

    def test_response_excludes_password_hash(
        self, auth_client: TestClient
    ) -> None:
        body = _register(auth_client)
        assert "password_hash" not in body["user"]
        assert "password" not in body["user"]

    def test_duplicate_email_returns_409(self, auth_client: TestClient) -> None:
        _register(auth_client)
        response = auth_client.post(
            "/auth/register",
            json={"email": "alice@example.com", "password": _TEST_PASSWORD},
        )
        assert response.status_code == 409
        body = response.json()
        assert body["success"] is False
        assert body["data"]["errors"][0]["code"] == "conflict"

    def test_invalid_email_returns_422(self, auth_client: TestClient) -> None:
        response = auth_client.post(
            "/auth/register",
            json={"email": "not-an-email", "password": _TEST_PASSWORD},
        )
        assert response.status_code == 422
        assert response.json()["data"]["errors"][0]["code"] == "validation_error"

    def test_short_password_returns_422(self, auth_client: TestClient) -> None:
        response = auth_client.post(
            "/auth/register",
            json={"email": "alice@example.com", "password": "short"},
        )
        assert response.status_code == 422
        assert response.json()["data"]["errors"][0]["code"] == "validation_error"

    def test_unknown_field_returns_422(self, auth_client: TestClient) -> None:
        response = auth_client.post(
            "/auth/register",
            json={
                "email": "alice@example.com",
                "password": _TEST_PASSWORD,
                "is_admin": True,
            },
        )
        assert response.status_code == 422

    def test_omits_password_field_rejected(
        self, auth_client: TestClient
    ) -> None:
        response = auth_client.post(
            "/auth/register", json={"email": "alice@example.com"}
        )
        assert response.status_code == 422


# ---------------------------------------------------------------------------
# POST /auth/login
# ---------------------------------------------------------------------------


class TestLoginEndpoint:
    def test_success_returns_tokens(self, auth_client: TestClient) -> None:
        _register(auth_client)
        response = auth_client.post(
            "/auth/login",
            json={"email": "alice@example.com", "password": _TEST_PASSWORD},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["data"]["access_token"]
        assert body["data"]["refresh_token"]
        assert body["data"]["user"]["email"] == "alice@example.com"

    def test_wrong_password_returns_401(
        self, auth_client: TestClient
    ) -> None:
        _register(auth_client)
        response = auth_client.post(
            "/auth/login",
            json={"email": "alice@example.com", "password": "WrongPass1!"},
        )
        assert response.status_code == 401
        body = response.json()
        assert body["data"]["errors"][0]["code"] == "unauthorized"

    def test_unknown_email_returns_401(self, auth_client: TestClient) -> None:
        response = auth_client.post(
            "/auth/login",
            json={"email": "nobody@example.com", "password": _TEST_PASSWORD},
        )
        assert response.status_code == 401

    def test_inactive_user_returns_403(
        self, auth_client: TestClient, user_service: UserService
    ) -> None:
        _register(auth_client)
        user = _user_from(auth_client, user_service)
        import asyncio
        asyncio.run(user_service.update_user(user.id, is_active=False))
        response = auth_client.post(
            "/auth/login",
            json={"email": "alice@example.com", "password": _TEST_PASSWORD},
        )
        assert response.status_code == 403
        assert response.json()["data"]["errors"][0]["code"] == "forbidden"

    def test_empty_email_returns_422(self, auth_client: TestClient) -> None:
        response = auth_client.post(
            "/auth/login", json={"email": "", "password": _TEST_PASSWORD}
        )
        assert response.status_code == 422

    def test_missing_password_returns_422(
        self, auth_client: TestClient
    ) -> None:
        response = auth_client.post(
            "/auth/login", json={"email": "alice@example.com"}
        )
        assert response.status_code == 422


def _user_from(
    client: TestClient, user_service: UserService
) -> User:
    import asyncio
    return asyncio.run(
        user_service.get_user_by_email("alice@example.com")
    )


# ---------------------------------------------------------------------------
# POST /auth/refresh
# ---------------------------------------------------------------------------


class TestRefreshEndpoint:
    def test_valid_refresh_returns_new_access(
        self, auth_client: TestClient
    ) -> None:
        data = _register(auth_client)
        response = auth_client.post(
            "/auth/refresh", json={"refresh_token": data["refresh_token"]}
        )
        assert response.status_code == 200
        body = response.json()
        assert body["data"]["access_token"]
        # Refresh does not yet rotate — no refresh_token in response.
        assert body["data"]["refresh_token"] is None
        assert body["data"]["token_type"] == "bearer"

    def test_access_token_as_refresh_returns_401(
        self, auth_client: TestClient
    ) -> None:
        data = _register(auth_client)
        response = auth_client.post(
            "/auth/refresh", json={"refresh_token": data["access_token"]}
        )
        assert response.status_code == 401

    def test_garbage_token_returns_401(self, auth_client: TestClient) -> None:
        response = auth_client.post(
            "/auth/refresh", json={"refresh_token": "not-a-token"}
        )
        assert response.status_code == 401

    def test_expired_refresh_returns_401(
        self, auth_client: TestClient, config: AuthConfig
    ) -> None:
        # Build an already-expired refresh token signed with the test secret.
        past = datetime.now(timezone.utc) - __import__("datetime").timedelta(seconds=10)
        payload = {
            "sub": str(uuid.uuid4()),
            "jti": "expired",
            "iat": int(past.timestamp()),
            "exp": int(past.timestamp()) + 5,
            "type": "refresh",
            "iss": config.jwt_issuer,
            "aud": config.jwt_audience,
        }
        token = jose_jwt.encode(
            payload, config.secret_key, algorithm=config.algorithm
        )
        response = auth_client.post("/auth/refresh", json={"refresh_token": token})
        assert response.status_code == 401

    def test_inactive_user_returns_403(
        self, auth_client: TestClient, user_service: UserService
    ) -> None:
        data = _register(auth_client)
        import asyncio
        user = asyncio.run(
            user_service.get_user_by_email("alice@example.com")
        )
        assert user is not None
        asyncio.run(user_service.update_user(user.id, is_active=False))
        response = auth_client.post(
            "/auth/refresh", json={"refresh_token": data["refresh_token"]}
        )
        assert response.status_code == 403

    def test_missing_token_returns_422(
        self, auth_client: TestClient
    ) -> None:
        response = auth_client.post("/auth/refresh", json={})
        assert response.status_code == 422


# ---------------------------------------------------------------------------
# POST /auth/logout
# ---------------------------------------------------------------------------


class TestLogoutEndpoint:
    def test_valid_token_returns_200(self, auth_client: TestClient) -> None:
        data = _register(auth_client)
        response = auth_client.post("/auth/logout", json={"token": data["access_token"]})
        assert response.status_code == 200
        body = response.json()
        assert body["data"] == {"logged_out": True}

    def test_refresh_token_returns_401(self, auth_client: TestClient) -> None:
        data = _register(auth_client)
        response = auth_client.post(
            "/auth/logout", json={"token": data["refresh_token"]}
        )
        assert response.status_code == 401

    def test_garbage_token_returns_401(self, auth_client: TestClient) -> None:
        response = auth_client.post("/auth/logout", json={"token": "not-a-token"})
        assert response.status_code == 401

    def test_missing_token_returns_422(self, auth_client: TestClient) -> None:
        response = auth_client.post("/auth/logout", json={})
        assert response.status_code == 422


# ---------------------------------------------------------------------------
# POST /auth/change-password
# ---------------------------------------------------------------------------


class TestChangePasswordEndpoint:
    def test_success_returns_200(self, auth_client: TestClient) -> None:
        data = _register(auth_client)
        response = auth_client.post(
            "/auth/change-password",
            headers=_bearer(data["access_token"]),
            json={"old_password": _TEST_PASSWORD, "new_password": "NewPass1234"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True
        assert body["data"] is None

    def test_new_password_works_for_login(
        self, auth_client: TestClient
    ) -> None:
        data = _register(auth_client)
        auth_client.post(
            "/auth/change-password",
            headers=_bearer(data["access_token"]),
            json={"old_password": _TEST_PASSWORD, "new_password": "NewPass1234"},
        )
        response = auth_client.post(
            "/auth/login",
            json={"email": "alice@example.com", "password": "NewPass1234"},
        )
        assert response.status_code == 200

    def test_wrong_old_password_returns_401(
        self, auth_client: TestClient
    ) -> None:
        data = _register(auth_client)
        response = auth_client.post(
            "/auth/change-password",
            headers=_bearer(data["access_token"]),
            json={"old_password": "WrongPass1!", "new_password": "NewPass1234"},
        )
        assert response.status_code == 401

    def test_short_new_password_returns_422(
        self, auth_client: TestClient
    ) -> None:
        data = _register(auth_client)
        response = auth_client.post(
            "/auth/change-password",
            headers=_bearer(data["access_token"]),
            json={"old_password": _TEST_PASSWORD, "new_password": "x"},
        )
        assert response.status_code == 422

    def test_missing_token_returns_401(
        self, auth_client: TestClient
    ) -> None:
        response = auth_client.post(
            "/auth/change-password",
            json={"old_password": _TEST_PASSWORD, "new_password": "NewPass1234"},
        )
        assert response.status_code == 401

    def test_garbage_token_returns_401(
        self, auth_client: TestClient
    ) -> None:
        response = auth_client.post(
            "/auth/change-password",
            headers=_bearer("not-a-token"),
            json={"old_password": _TEST_PASSWORD, "new_password": "NewPass1234"},
        )
        assert response.status_code == 401

    def test_refresh_token_returns_401(
        self, auth_client: TestClient
    ) -> None:
        data = _register(auth_client)
        response = auth_client.post(
            "/auth/change-password",
            headers=_bearer(data["refresh_token"]),
            json={"old_password": _TEST_PASSWORD, "new_password": "NewPass1234"},
        )
        assert response.status_code == 401

    def test_expired_token_returns_401(
        self, auth_client: TestClient, config: AuthConfig
    ) -> None:
        past = datetime.now(timezone.utc) - __import__("datetime").timedelta(seconds=10)
        payload = {
            "sub": str(uuid.uuid4()),
            "jti": "expired",
            "iat": int(past.timestamp()),
            "exp": int(past.timestamp()) + 5,
            "type": "access",
            "iss": config.jwt_issuer,
            "aud": config.jwt_audience,
        }
        token = jose_jwt.encode(
            payload, config.secret_key, algorithm=config.algorithm
        )
        response = auth_client.post(
            "/auth/change-password",
            headers=_bearer(token),
            json={"old_password": _TEST_PASSWORD, "new_password": "NewPass1234"},
        )
        assert response.status_code == 401

    def test_inactive_user_returns_403(
        self, auth_client: TestClient, user_service: UserService
    ) -> None:
        data = _register(auth_client)
        import asyncio
        user = asyncio.run(
            user_service.get_user_by_email("alice@example.com")
        )
        assert user is not None
        asyncio.run(user_service.update_user(user.id, is_active=False))
        response = auth_client.post(
            "/auth/change-password",
            headers=_bearer(data["access_token"]),
            json={"old_password": _TEST_PASSWORD, "new_password": "NewPass1234"},
        )
        assert response.status_code == 403


# ---------------------------------------------------------------------------
# GET /auth/me
# ---------------------------------------------------------------------------


class TestMeEndpoint:
    def test_returns_current_user(self, auth_client: TestClient) -> None:
        data = _register(auth_client)
        response = auth_client.get(
            "/auth/me", headers=_bearer(data["access_token"])
        )
        assert response.status_code == 200
        body = response.json()
        assert body["data"]["email"] == "alice@example.com"
        assert "password_hash" not in body["data"]

    def test_missing_token_returns_401(self, auth_client: TestClient) -> None:
        response = auth_client.get("/auth/me")
        assert response.status_code == 401

    def test_wrong_scheme_returns_401(self, auth_client: TestClient) -> None:
        response = auth_client.get(
            "/auth/me", headers={"Authorization": "Basic abc"}
        )
        assert response.status_code == 401

    def test_garbage_token_returns_401(
        self, auth_client: TestClient
    ) -> None:
        response = auth_client.get(
            "/auth/me", headers=_bearer("not-a-token")
        )
        assert response.status_code == 401

    def test_refresh_token_returns_401(
        self, auth_client: TestClient
    ) -> None:
        data = _register(auth_client)
        response = auth_client.get(
            "/auth/me", headers=_bearer(data["refresh_token"])
        )
        assert response.status_code == 401

    def test_expired_token_returns_401(
        self, auth_client: TestClient, config: AuthConfig
    ) -> None:
        past = datetime.now(timezone.utc) - __import__("datetime").timedelta(seconds=10)
        payload = {
            "sub": str(uuid.uuid4()),
            "jti": "expired",
            "iat": int(past.timestamp()),
            "exp": int(past.timestamp()) + 5,
            "type": "access",
            "iss": config.jwt_issuer,
            "aud": config.jwt_audience,
        }
        token = jose_jwt.encode(
            payload, config.secret_key, algorithm=config.algorithm
        )
        response = auth_client.get("/auth/me", headers=_bearer(token))
        assert response.status_code == 401

    def test_deleted_user_returns_401(
        self, auth_client: TestClient, user_service: UserService
    ) -> None:
        data = _register(auth_client)
        import asyncio
        user = asyncio.run(
            user_service.get_user_by_email("alice@example.com")
        )
        assert user is not None
        asyncio.run(user_service.delete_user(user.id))
        response = auth_client.get(
            "/auth/me", headers=_bearer(data["access_token"])
        )
        assert response.status_code == 401

    def test_inactive_user_returns_403(
        self, auth_client: TestClient, user_service: UserService
    ) -> None:
        data = _register(auth_client)
        import asyncio
        user = asyncio.run(
            user_service.get_user_by_email("alice@example.com")
        )
        assert user is not None
        asyncio.run(user_service.update_user(user.id, is_active=False))
        response = auth_client.get(
            "/auth/me", headers=_bearer(data["access_token"])
        )
        assert response.status_code == 403


# ---------------------------------------------------------------------------
# Bearer scheme (smoke)
# ---------------------------------------------------------------------------


class TestBearerScheme:
    def test_unauthenticated_request_is_rejected(
        self, auth_client: TestClient
    ) -> None:
        """No Bearer → 401 (envelope shape, not header, is what we assert)."""
        response = auth_client.get("/auth/me")
        assert response.status_code == 401
        body = response.json()
        assert body["success"] is False
        assert body["data"]["errors"][0]["code"] == "unauthorized"


# ---------------------------------------------------------------------------
# Module boundaries (architectural tests)
# ---------------------------------------------------------------------------


class TestApiLayerBoundaries:
    def test_auth_router_does_not_import_repositories(self) -> None:
        from pathlib import Path
        import app.api.v1.auth as auth_module
        source = Path(auth_module.__file__).read_text(encoding="utf-8")
        assert "from app.repositories" not in source
        assert "import app.repositories" not in source

    def test_auth_router_does_not_import_core_jwt_or_password(
        self,
    ) -> None:
        # Auth code calls the *service*; never reaches into the
        # hashing or JWT primitives directly.
        from pathlib import Path
        import app.api.v1.auth as auth_module
        source = Path(auth_module.__file__).read_text(encoding="utf-8")
        assert "from app.core.jwt" not in source
        assert "import app.core.jwt" not in source
        assert "from app.core.password" not in source
        assert "import app.core.password" not in source

    def test_api_dependencies_does_not_import_repositories(self) -> None:
        from pathlib import Path
        from app.api import dependencies
        source = Path(dependencies.__file__).read_text(encoding="utf-8")
        assert "from app.repositories" not in source
        assert "import app.repositories" not in source


# ---------------------------------------------------------------------------
# OpenAPI
# ---------------------------------------------------------------------------


class TestOpenAPI:
    def test_openapi_documents_all_six_endpoints(
        self, auth_client: TestClient
    ) -> None:
        spec = auth_client.get("/openapi.json").json()
        paths = spec["paths"]
        assert "/auth/register" in paths
        assert "/auth/login" in paths
        assert "/auth/refresh" in paths
        assert "/auth/logout" in paths
        assert "/auth/change-password" in paths
        assert "/auth/me" in paths

    def test_endpoints_carry_auth_tag(self, auth_client: TestClient) -> None:
        spec = auth_client.get("/openapi.json").json()
        for path, methods in spec["paths"].items():
            if not path.startswith("/auth/"):
                continue
            for verb, op in methods.items():
                assert "auth" in op.get("tags", []), (
                    f"{verb.upper()} {path} missing 'auth' tag"
                )

    def test_endpoints_have_summaries(self, auth_client: TestClient) -> None:
        spec = auth_client.get("/openapi.json").json()
        for path, methods in spec["paths"].items():
            if not path.startswith("/auth/"):
                continue
            for verb, op in methods.items():
                assert op.get("summary"), f"{verb.upper()} {path} missing summary"

    def test_register_documents_201(self, auth_client: TestClient) -> None:
        spec = auth_client.get("/openapi.json").json()
        responses = spec["paths"]["/auth/register"]["post"]["responses"]
        assert "201" in responses
        assert "409" in responses
        assert "422" in responses

    def test_login_documents_200_and_401(
        self, auth_client: TestClient
    ) -> None:
        spec = auth_client.get("/openapi.json").json()
        responses = spec["paths"]["/auth/login"]["post"]["responses"]
        assert "200" in responses
        assert "401" in responses
        assert "403" in responses
        assert "422" in responses

    def test_change_password_documents_401(
        self, auth_client: TestClient
    ) -> None:
        spec = auth_client.get("/openapi.json").json()
        op = spec["paths"]["/auth/change-password"]["post"]
        assert "401" in op["responses"]
        assert "200" in op["responses"]
        # Bearer security on the protected endpoints.
        assert op.get("security") == [{"HTTPBearer": []}]

    def test_me_documents_401_and_403(self, auth_client: TestClient) -> None:
        spec = auth_client.get("/openapi.json").json()
        op = spec["paths"]["/auth/me"]["get"]
        assert "200" in op["responses"]
        assert "401" in op["responses"]
        assert "403" in op["responses"]
        assert op.get("security") == [{"HTTPBearer": []}]

    def test_security_scheme_registered(self, auth_client: TestClient) -> None:
        spec = auth_client.get("/openapi.json").json()
        schemes = spec.get("components", {}).get("securitySchemes", {})
        assert "HTTPBearer" in schemes
        assert schemes["HTTPBearer"]["type"] == "http"
        assert schemes["HTTPBearer"]["scheme"] == "bearer"


# ---------------------------------------------------------------------------
# Service-exception translation (direct context-manager tests)
# ---------------------------------------------------------------------------


class TestTranslateServiceErrors:
    """Pins the exception → HTTPException mapping end-to-end.

    These run the context manager directly so every branch
    (including the ones the public endpoints cannot trigger
    through their normal flow) is exercised by a test.
    """

    @staticmethod
    async def _expect(exc: Exception, *, status_code: int) -> None:
        with pytest.raises(HTTPException) as info:
            async with translate_service_errors():
                raise exc
        assert info.value.status_code == status_code

    @staticmethod
    def _run(coro):
        import asyncio
        return asyncio.run(coro)

    def test_invalid_token_maps_to_401(self) -> None:
        self._run(
            self._expect(InvalidTokenException("bad", code="x"), status_code=401)
        )

    def test_expired_token_maps_to_401(self) -> None:
        self._run(
            self._expect(ExpiredTokenException("expired", code="x"), status_code=401)
        )

    def test_generic_auth_exception_maps_to_401(self) -> None:
        self._run(
            self._expect(AuthenticationException("auth", code="x"), status_code=401)
        )

    def test_authorization_exception_maps_to_403(self) -> None:
        self._run(
            self._expect(AuthorizationException("nope", code="x"), status_code=403)
        )

    def test_not_found_exception_maps_to_404(self) -> None:
        self._run(
            self._expect(NotFoundException("missing", code="x"), status_code=404)
        )

    def test_conflict_exception_maps_to_409(self) -> None:
        self._run(
            self._expect(ConflictException("dup", code="x"), status_code=409)
        )

    def test_validation_exception_maps_to_422(self) -> None:
        self._run(
            self._expect(ValidationException("bad", code="x"), status_code=422)
        )

    def test_unrelated_exception_propagates(self) -> None:
        """Anything not in the mapping must propagate to the global 500 handler."""
        import asyncio
        async def boom() -> None:
            async with translate_service_errors():
                raise RuntimeError("kaboom")
        with pytest.raises(RuntimeError):
            asyncio.run(boom())
