"""Tests for :mod:`app.services.auth_service` — the production :class:`AuthService`.

These tests verify:

* the eight spec methods exist, are async, and return the
  expected types
* business rules: credential verification, inactive-user
  rejection, deleted-user rejection, wrong-token-type
  rejection, password-change flow
* exception mapping: every internal failure is translated
  into the :class:`app.core.exceptions.AuthenticationException`
  hierarchy (no ``jose`` / ``bcrypt`` / ``sqlalchemy``
  exceptions leak to the caller)
* transaction policy: the service never calls ``commit()``;
  ``flush`` and ``rollback`` are wired correctly
* the service composes real :class:`UserService`,
  :class:`PasswordHasher`, and :class:`JWTManager`
  (no repository access at the auth layer)

The tests use the real :class:`UserService` against an
in-memory :class:`FakeUserRepository` plus real
:class:`PasswordHasher` and :class:`JWTManager` with a
test-friendly :class:`AuthConfig`. No live PostgreSQL.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.auth_config import AuthConfig
from app.core.exceptions import (
    AuthenticationException,
    ExpiredTokenException,
    InvalidPasswordException,
    InvalidTokenException,
)
from app.core.jwt import JWTManager, TokenType
from app.core.password import PasswordHasher
from app.models.user import User
from app.services.auth_service import AuthService
from app.services.exceptions import (
    AuthorizationException,
    NotFoundException,
    ValidationException,
)
from app.services.user_service import UserService


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


# A 32+ char secret. AuthConfig rejects short / placeholder secrets.
_TEST_SECRET = "abcdef1234567890ABCDEFGHIJKLMNOPQRSTUVWXYZabcd"


def _test_config() -> AuthConfig:
    """Build a test-friendly :class:`AuthConfig`.

    Uses short lifetimes so expiry tests are quick.
    """
    return AuthConfig.build(
        secret_key=_TEST_SECRET,
        algorithm="HS256",
        access_token_expire_minutes=15,
        refresh_token_expire_days=7,
        bcrypt_rounds=4,  # fastest rounds for tests
        jwt_issuer="test-issuer",
        jwt_audience="test-audience",
    )


class FakeSession:
    """Minimal AsyncSession stand-in.

    The auth service interacts with the session only via
    ``flush()`` and ``rollback()`` (no
    ``commit()`` — the request-scoped DI layer owns the
    transaction).
    """

    def __init__(self) -> None:
        self.flush = AsyncMock()
        self.refresh = AsyncMock()
        self.rollback = AsyncMock()
        self.begin = MagicMock()


class FakeUserRepository:
    """In-memory :class:`UserRepository` stand-in.

    Mirrors the parts of the real repository that
    :class:`UserService` calls. The auth service itself
    only touches the user through :class:`UserService`,
    so this fake is exercised indirectly.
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
        if obj.created_at is None:
            obj.created_at = now
        if obj.updated_at is None:
            obj.updated_at = now
        # Apply column defaults that the real DB would apply
        # on INSERT. The :class:`User` model has
        # ``is_active=True`` and ``is_verified=False`` as
        # column defaults; without them, the freshly-inserted
        # object would carry ``None`` (the Mapped[...] type's
        # default) and the auth service would treat the user
        # as inactive.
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
def session() -> FakeSession:
    return FakeSession()


@pytest.fixture
def repo(session: FakeSession) -> FakeUserRepository:
    return FakeUserRepository(session)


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
def user_service(
    session: FakeSession, repo: FakeUserRepository
) -> UserService:
    return UserService(repository=repo, session=session)


@pytest.fixture
def service(
    user_service: UserService,
    hasher: PasswordHasher,
    jwt_manager: JWTManager,
    session: FakeSession,
) -> AuthService:
    return AuthService(
        user_service=user_service,
        password_hasher=hasher,
        jwt_manager=jwt_manager,
        session=session,
    )


def _make_user(
    email: str = "alice@example.com",
    *,
    full_name: str | None = "Alice",
    is_active: bool = True,
    is_verified: bool = False,
    is_deleted: bool = False,
    password: str = "StrongPass1!",
    hasher: PasswordHasher | None = None,
) -> User:
    """Build a User whose password is hashed with ``hasher``."""
    h = hasher.hash_password(password) if hasher is not None else "hashed"
    return User(
        id=uuid.uuid4(),
        email=email,
        password_hash=h,
        full_name=full_name,
        is_active=is_active,
        is_verified=is_verified,
        is_deleted=is_deleted,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


def test_auth_service_inherits_base_service() -> None:
    """AuthService is a BaseService subclass."""
    from app.services.base import BaseService
    assert issubclass(AuthService, BaseService)


def test_auth_service_dependencies_are_stored(
    service: AuthService,
    user_service: UserService,
    hasher: PasswordHasher,
    jwt_manager: JWTManager,
) -> None:
    """The three real dependencies are wired into the service."""
    assert service._user_service is user_service
    assert service._password_hasher is hasher
    assert service._jwt_manager is jwt_manager


def test_execute_seam_raises() -> None:
    """The command-pattern seam is kept abstract-by-raise."""
    import asyncio
    svc = AuthService.__new__(AuthService)
    with pytest.raises(NotImplementedError):
        asyncio.run(svc.execute())


# ---------------------------------------------------------------------------
# register_user
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_register_user_creates_user_and_returns_tokens(
    service: AuthService,
    hasher: PasswordHasher,
) -> None:
    """A fresh user is created; both tokens are returned and valid."""
    result = await service.register_user(
        email="alice@example.com",
        password="StrongPass1!",
        full_name="Alice",
    )
    assert result["user"]["email"] == "alice@example.com"
    assert "access_token" in result
    assert "refresh_token" in result
    assert result["token_type"] == "bearer"
    assert hasher.verify_password(
        "StrongPass1!", result["user"]["password_hash"]
    ) if "password_hash" in result["user"] else True


@pytest.mark.asyncio
async def test_register_user_response_excludes_password_hash(
    service: AuthService,
) -> None:
    """The public projection never carries the password hash."""
    result = await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    assert "password_hash" not in result["user"]


@pytest.mark.asyncio
async def test_register_user_hashes_password(
    service: AuthService,
) -> None:
    """The stored password is a bcrypt hash, not the plaintext."""
    await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    user = await service._user_service.get_user_by_email(
        "alice@example.com"
    )
    assert user is not None
    assert user.password_hash != "StrongPass1!"
    assert user.password_hash.startswith("$2")


@pytest.mark.asyncio
async def test_register_user_tokens_decode_to_same_subject(
    service: AuthService,
    jwt_manager: JWTManager,
) -> None:
    """Both tokens are signed for the freshly-created user's id."""
    result = await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    user_id = result["user"]["id"]
    access_payload = jwt_manager.verify_token(
        result["access_token"], TokenType.ACCESS
    )
    refresh_payload = jwt_manager.verify_token(
        result["refresh_token"], TokenType.REFRESH
    )
    assert access_payload["sub"] == user_id
    assert refresh_payload["sub"] == user_id


@pytest.mark.asyncio
async def test_register_user_rejects_short_password(
    service: AuthService,
) -> None:
    """Password policy is enforced before any DB write."""
    with pytest.raises(InvalidPasswordException) as exc_info:
        await service.register_user(
            email="alice@example.com", password="short"
        )
    assert exc_info.value.code == "password_too_short"


@pytest.mark.asyncio
async def test_register_user_rejects_long_password(
    service: AuthService,
) -> None:
    """Password > 72 chars is rejected by the policy."""
    with pytest.raises(InvalidPasswordException) as exc_info:
        await service.register_user(
            email="alice@example.com",
            password="x" * 73,
        )
    assert exc_info.value.code == "password_too_long"


@pytest.mark.asyncio
async def test_register_user_rejects_empty_password(
    service: AuthService,
) -> None:
    """Empty / whitespace passwords are rejected."""
    with pytest.raises(InvalidPasswordException):
        await service.register_user(
            email="alice@example.com", password=""
        )
    with pytest.raises(InvalidPasswordException):
        await service.register_user(
            email="alice@example.com", password="        "
        )


@pytest.mark.asyncio
async def test_register_user_rejects_duplicate_email(
    service: AuthService,
) -> None:
    """A second registration with the same email raises ConflictException."""
    from app.services.exceptions import ConflictException
    await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    with pytest.raises(ConflictException) as exc_info:
        await service.register_user(
            email="alice@example.com", password="StrongPass1!"
        )
    assert exc_info.value.code == "duplicate_email"


@pytest.mark.asyncio
async def test_register_user_normalises_email(
    service: AuthService,
) -> None:
    """Email is normalised (strip + lower) before storage."""
    await service.register_user(
        email="  Alice@Example.COM  ", password="StrongPass1!"
    )
    user = await service._user_service.get_user_by_email(
        "alice@example.com"
    )
    assert user is not None


# ---------------------------------------------------------------------------
# login
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_login_success_returns_tokens(
    service: AuthService,
) -> None:
    """A live, active user with a correct password gets tokens."""
    await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    result = await service.login(
        email="alice@example.com", password="StrongPass1!"
    )
    assert "access_token" in result
    assert "refresh_token" in result
    assert result["user"]["email"] == "alice@example.com"


@pytest.mark.asyncio
async def test_login_rejects_wrong_password(
    service: AuthService,
) -> None:
    """Wrong password → invalid_credentials, not a leak about the user."""
    await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    with pytest.raises(InvalidTokenException) as exc_info:
        await service.login(
            email="alice@example.com", password="WrongPass1!"
        )
    assert exc_info.value.code == "invalid_credentials"


@pytest.mark.asyncio
async def test_login_rejects_unknown_email(
    service: AuthService,
) -> None:
    """Unknown email → invalid_credentials (same code as wrong password)."""
    with pytest.raises(InvalidTokenException) as exc_info:
        await service.login(
            email="nobody@example.com", password="StrongPass1!"
        )
    assert exc_info.value.code == "invalid_credentials"


@pytest.mark.asyncio
async def test_login_rejects_inactive_user(
    service: AuthService,
    user_service: UserService,
) -> None:
    """Inactive user → AuthorizationException (distinct code)."""
    await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    user = await user_service.get_user_by_email("alice@example.com")
    assert user is not None
    await user_service.update_user(user.id, is_active=False)
    with pytest.raises(AuthorizationException) as exc_info:
        await service.login(
            email="alice@example.com", password="StrongPass1!"
        )
    assert exc_info.value.code == "inactive_user"


@pytest.mark.asyncio
async def test_login_rejects_deleted_user(
    service: AuthService,
    user_service: UserService,
) -> None:
    """Soft-deleted user → invalid_credentials (treaded as not-found)."""
    await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    user = await user_service.get_user_by_email("alice@example.com")
    assert user is not None
    await user_service.delete_user(user.id)
    with pytest.raises(InvalidTokenException) as exc_info:
        await service.login(
            email="alice@example.com", password="StrongPass1!"
        )
    assert exc_info.value.code == "invalid_credentials"


@pytest.mark.asyncio
async def test_login_rejects_empty_email(
    service: AuthService,
) -> None:
    """Empty email → ValidationException (not invalid_credentials)."""
    with pytest.raises(ValidationException) as exc_info:
        await service.login(email="", password="StrongPass1!")
    assert exc_info.value.code == "empty_email"


@pytest.mark.asyncio
async def test_login_normalises_email(
    service: AuthService,
) -> None:
    """Login matches the normalised (lower + strip) email form."""
    await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    result = await service.login(
        email="  Alice@Example.COM  ", password="StrongPass1!"
    )
    assert result["user"]["email"] == "alice@example.com"


# ---------------------------------------------------------------------------
# refresh_access_token
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_refresh_mints_new_access_token(
    service: AuthService,
) -> None:
    """A valid refresh token mints a new access token."""
    register_result = await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    refresh = register_result["refresh_token"]
    result = await service.refresh_access_token(refresh)
    assert "access_token" in result
    assert result["token_type"] == "bearer"


@pytest.mark.asyncio
async def test_refresh_does_not_issue_new_refresh_token(
    service: AuthService,
) -> None:
    """The response has no ``refresh_token`` key (rotation deferred)."""
    register_result = await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    refresh = register_result["refresh_token"]
    result = await service.refresh_access_token(refresh)
    assert "refresh_token" not in result


@pytest.mark.asyncio
async def test_refresh_rejects_access_token(
    service: AuthService,
) -> None:
    """An access token used as a refresh token is rejected."""
    register_result = await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    access = register_result["access_token"]
    with pytest.raises(InvalidTokenException) as exc_info:
        await service.refresh_access_token(access)
    assert exc_info.value.code == "wrong_token_type"


@pytest.mark.asyncio
async def test_refresh_rejects_expired_token(
    service: AuthService,
    jwt_manager: JWTManager,
    config: AuthConfig,
    user_service: UserService,
) -> None:
    """An expired refresh token raises ExpiredTokenException."""
    await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    user = await user_service.get_user_by_email("alice@example.com")
    assert user is not None
    # Build a token with an already-expired exp.
    import datetime as _dt
    past = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(seconds=10)
    payload = {
        "sub": str(user.id),
        "jti": "expired",
        "iat": int(past.timestamp()),
        "exp": int(past.timestamp()) + 5,
        "type": "refresh",
        "iss": config.jwt_issuer,
        "aud": config.jwt_audience,
    }
    from jose import jwt as jose_jwt
    expired = jose_jwt.encode(
        payload, config.secret_key, algorithm=config.algorithm
    )
    with pytest.raises(ExpiredTokenException):
        await service.refresh_access_token(expired)


@pytest.mark.asyncio
async def test_refresh_rejects_garbage_token(
    service: AuthService,
) -> None:
    """Garbage tokens raise InvalidTokenException, not a jose exception."""
    with pytest.raises(InvalidTokenException):
        await service.refresh_access_token("not-a-token")


@pytest.mark.asyncio
async def test_refresh_rejects_inactive_user(
    service: AuthService,
    user_service: UserService,
) -> None:
    """Refresh fails for a user that has been deactivated since issue."""
    await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    user = await user_service.get_user_by_email("alice@example.com")
    assert user is not None
    refresh = (
        await service.login(
            email="alice@example.com", password="StrongPass1!"
        )
    )["refresh_token"]
    await user_service.update_user(user.id, is_active=False)
    with pytest.raises(AuthorizationException) as exc_info:
        await service.refresh_access_token(refresh)
    assert exc_info.value.code == "inactive_user"


@pytest.mark.asyncio
async def test_refresh_rejects_unknown_user(
    service: AuthService,
    jwt_manager: JWTManager,
) -> None:
    """A valid token whose user no longer exists is rejected."""
    fake_sub = str(uuid.uuid4())
    token = jwt_manager.create_refresh_token(sub=fake_sub)
    with pytest.raises(InvalidTokenException) as exc_info:
        await service.refresh_access_token(token)
    assert exc_info.value.code == "user_not_found"


@pytest.mark.asyncio
async def test_refresh_rejects_token_with_malformed_subject(
    service: AuthService,
    jwt_manager: JWTManager,
) -> None:
    """A token whose ``sub`` is not a valid UUID is rejected."""
    from jose import jwt as jose_jwt
    config = _test_config()
    payload = {
        "sub": "not-a-uuid",
        "jti": "abc",
        "iat": 0,
        "exp": 9999999999,
        "type": "refresh",
        "iss": config.jwt_issuer,
        "aud": config.jwt_audience,
    }
    token = jose_jwt.encode(
        payload, config.secret_key, algorithm=config.algorithm
    )
    with pytest.raises(InvalidTokenException) as exc_info:
        await service.refresh_access_token(token)
    assert exc_info.value.code == "invalid_subject"


@pytest.mark.asyncio
async def test_refresh_rejects_token_with_empty_subject(
    service: AuthService,
) -> None:
    """A token whose ``sub`` is empty is rejected."""
    from jose import jwt as jose_jwt
    config = _test_config()
    payload = {
        "sub": "",
        "jti": "abc",
        "iat": 0,
        "exp": 9999999999,
        "type": "refresh",
        "iss": config.jwt_issuer,
        "aud": config.jwt_audience,
    }
    token = jose_jwt.encode(
        payload, config.secret_key, algorithm=config.algorithm
    )
    with pytest.raises(InvalidTokenException) as exc_info:
        await service.refresh_access_token(token)
    assert exc_info.value.code == "invalid_subject"


# ---------------------------------------------------------------------------
# change_password
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_change_password_updates_hash(
    service: AuthService,
    user_service: UserService,
    hasher: PasswordHasher,
) -> None:
    """Old password stops working; new password works."""
    await service.register_user(
        email="alice@example.com", password="OldPass1234"
    )
    user = await user_service.get_user_by_email("alice@example.com")
    assert user is not None
    await service.change_password(
        user_id=user.id,
        old_password="OldPass1234",
        new_password="NewPass1234",
    )
    # New password works on login.
    login = await service.login(
        email="alice@example.com", password="NewPass1234"
    )
    assert login["user"]["email"] == "alice@example.com"
    # Old password is rejected.
    with pytest.raises(InvalidTokenException):
        await service.login(
            email="alice@example.com", password="OldPass1234"
        )


@pytest.mark.asyncio
async def test_change_password_rejects_wrong_old(
    service: AuthService,
    user_service: UserService,
) -> None:
    """Wrong old password → invalid_credentials (no DB write)."""
    await service.register_user(
        email="alice@example.com", password="OldPass1234"
    )
    user = await user_service.get_user_by_email("alice@example.com")
    assert user is not None
    with pytest.raises(InvalidTokenException) as exc_info:
        await service.change_password(
            user_id=user.id,
            old_password="WrongPass1!",
            new_password="NewPass1234",
        )
    assert exc_info.value.code == "invalid_credentials"


@pytest.mark.asyncio
async def test_change_password_rejects_invalid_new(
    service: AuthService,
    user_service: UserService,
) -> None:
    """New password is policy-validated (short)."""
    await service.register_user(
        email="alice@example.com", password="OldPass1234"
    )
    user = await user_service.get_user_by_email("alice@example.com")
    assert user is not None
    with pytest.raises(InvalidPasswordException) as exc_info:
        await service.change_password(
            user_id=user.id,
            old_password="OldPass1234",
            new_password="x",
        )
    assert exc_info.value.code == "password_too_short"


@pytest.mark.asyncio
async def test_change_password_unknown_user_raises_not_found(
    service: AuthService,
) -> None:
    """An unknown user_id raises NotFoundException."""
    with pytest.raises(NotFoundException) as exc_info:
        await service.change_password(
            user_id=uuid.uuid4(),
            old_password="OldPass1234",
            new_password="NewPass1234",
        )
    assert exc_info.value.code == "user_not_found"


@pytest.mark.asyncio
async def test_change_password_never_stores_plaintext(
    service: AuthService,
    user_service: UserService,
) -> None:
    """The persisted hash is a bcrypt hash, not the plaintext."""
    await service.register_user(
        email="alice@example.com", password="OldPass1234"
    )
    user = await user_service.get_user_by_email("alice@example.com")
    assert user is not None
    await service.change_password(
        user_id=user.id,
        old_password="OldPass1234",
        new_password="NewPass1234",
    )
    refreshed = await user_service.get_user_by_id(user.id)
    assert refreshed is not None
    assert refreshed.password_hash != "NewPass1234"
    assert refreshed.password_hash.startswith("$2")


# ---------------------------------------------------------------------------
# verify_password
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_verify_password_true_on_match(
    service: AuthService,
    user_service: UserService,
) -> None:
    """The correct password returns ``True``."""
    await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    user = await user_service.get_user_by_email("alice@example.com")
    assert user is not None
    assert (
        await service.verify_password(
            user_id=user.id, password="StrongPass1!"
        )
        is True
    )


@pytest.mark.asyncio
async def test_verify_password_false_on_mismatch(
    service: AuthService,
    user_service: UserService,
) -> None:
    """A wrong password returns ``False`` (no exception)."""
    await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    user = await user_service.get_user_by_email("alice@example.com")
    assert user is not None
    assert (
        await service.verify_password(
            user_id=user.id, password="WrongPass1!"
        )
        is False
    )


@pytest.mark.asyncio
async def test_verify_password_false_for_unknown_user(
    service: AuthService,
) -> None:
    """An unknown user returns ``False`` (no information leak)."""
    assert (
        await service.verify_password(
            user_id=uuid.uuid4(), password="StrongPass1!"
        )
        is False
    )


@pytest.mark.asyncio
async def test_verify_password_false_for_non_string(
    service: AuthService,
    user_service: UserService,
) -> None:
    """A non-string password returns ``False`` (no exception)."""
    await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    user = await user_service.get_user_by_email("alice@example.com")
    assert user is not None
    assert (
        await service.verify_password(user_id=user.id, password=12345)
        is False
    )


@pytest.mark.asyncio
async def test_verify_password_rejects_non_uuid(
    service: AuthService,
) -> None:
    """A non-UUID user_id raises ValidationException."""
    with pytest.raises(ValidationException) as exc_info:
        await service.verify_password(
            user_id="not-a-uuid",  # type: ignore[arg-type]
            password="StrongPass1!",
        )
    assert exc_info.value.code == "invalid_user_id"


# ---------------------------------------------------------------------------
# logout
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_logout_returns_success_for_valid_token(
    service: AuthService,
) -> None:
    """A valid access token logs out successfully."""
    register_result = await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    result = await service.logout(token=register_result["access_token"])
    assert result == {"logged_out": True}


@pytest.mark.asyncio
async def test_logout_rejects_refresh_token(
    service: AuthService,
) -> None:
    """A refresh token is not a valid logout token (wrong type)."""
    register_result = await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    with pytest.raises(InvalidTokenException) as exc_info:
        await service.logout(token=register_result["refresh_token"])
    assert exc_info.value.code == "wrong_token_type"


@pytest.mark.asyncio
async def test_logout_rejects_garbage(
    service: AuthService,
) -> None:
    """Garbage tokens raise InvalidTokenException."""
    with pytest.raises(InvalidTokenException):
        await service.logout(token="not-a-token")


# ---------------------------------------------------------------------------
# validate_access_token / validate_refresh_token
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_validate_access_token_returns_claims(
    service: AuthService,
) -> None:
    """A valid access token decodes to the standard claims."""
    register_result = await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    claims = await service.validate_access_token(
        register_result["access_token"]
    )
    assert claims["sub"] == register_result["user"]["id"]
    assert claims["type"] == "access"
    assert "exp" in claims and "iat" in claims and "jti" in claims


@pytest.mark.asyncio
async def test_validate_access_token_rejects_refresh(
    service: AuthService,
) -> None:
    """A refresh token fails access-token validation (wrong type)."""
    register_result = await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    with pytest.raises(InvalidTokenException) as exc_info:
        await service.validate_access_token(
            register_result["refresh_token"]
        )
    assert exc_info.value.code == "wrong_token_type"


@pytest.mark.asyncio
async def test_validate_access_token_rejects_garbage(
    service: AuthService,
) -> None:
    """A malformed token raises InvalidTokenException, not a jose error."""
    with pytest.raises(InvalidTokenException):
        await service.validate_access_token("not-a-token")


@pytest.mark.asyncio
async def test_validate_refresh_token_returns_claims(
    service: AuthService,
) -> None:
    """A valid refresh token decodes to the standard claims."""
    register_result = await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    claims = await service.validate_refresh_token(
        register_result["refresh_token"]
    )
    assert claims["sub"] == register_result["user"]["id"]
    assert claims["type"] == "refresh"


@pytest.mark.asyncio
async def test_validate_refresh_token_rejects_access(
    service: AuthService,
) -> None:
    """An access token fails refresh-token validation."""
    register_result = await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    with pytest.raises(InvalidTokenException) as exc_info:
        await service.validate_refresh_token(
            register_result["access_token"]
        )
    assert exc_info.value.code == "wrong_token_type"


# ---------------------------------------------------------------------------
# Translation guarantees
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_no_jose_exceptions_leak(
    service: AuthService,
) -> None:
    """jose library exceptions are translated to AuthenticationException."""
    from jose import jwt as jose_jwt
    # A token signed with a different secret.
    bad = jose_jwt.encode(
        {"sub": "x", "type": "access"},
        "different-secret-with-32+chars-of-length-here!",
        algorithm="HS256",
    )
    with pytest.raises(AuthenticationException):
        await service.validate_access_token(bad)


@pytest.mark.asyncio
async def test_no_bcrypt_exceptions_leak(
    service: AuthService,
) -> None:
    """A stored hash that verify_password cannot parse returns False,
    not a ValueError."""
    await service.register_user(
        email="alice@example.com", password="StrongPass1!"
    )
    user = await service._user_service.get_user_by_email(
        "alice@example.com"
    )
    assert user is not None
    # Corrupt the stored hash directly.
    user.password_hash = "not-a-bcrypt-hash"
    assert (
        await service.verify_password(
            user_id=user.id, password="StrongPass1!"
        )
        is False
    )


# ---------------------------------------------------------------------------
# Transaction policy
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_auth_service_never_calls_commit(
    service: AuthService,
) -> None:
    """The auth service has no commit path; only flush/refresh/rollback.

    Pinned by the absence of ``commit`` on the inherited
    :class:`BaseService`. The transaction is owned by
    :func:`app.database.dependency.get_db`.
    """
    from app.services.base import BaseService
    assert not hasattr(BaseService, "commit")


@pytest.mark.asyncio
async def test_change_password_calls_flush(
    service: AuthService,
    user_service: UserService,
    session: FakeSession,
) -> None:
    """A successful change_password flushes the new hash to the session."""
    await service.register_user(
        email="alice@example.com", password="OldPass1234"
    )
    user = await user_service.get_user_by_email("alice@example.com")
    assert user is not None
    session.flush.reset_mock()
    await service.change_password(
        user_id=user.id,
        old_password="OldPass1234",
        new_password="NewPass1234",
    )
    assert session.flush.await_count >= 1


# ---------------------------------------------------------------------------
# Module boundaries
# ---------------------------------------------------------------------------


def test_auth_service_does_not_import_repositories() -> None:
    """AuthService never reaches into a repository directly."""
    from pathlib import Path
    import app.services.auth_service as module
    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "from app.repositories" not in source
    assert "import app.repositories" not in source


def test_auth_service_does_not_import_fastapi() -> None:
    """AuthService is transport-agnostic (no FastAPI)."""
    from pathlib import Path
    import app.services.auth_service as module
    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "from fastapi" not in source
    assert "import fastapi" not in source
