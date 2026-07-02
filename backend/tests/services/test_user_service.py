"""Tests for :mod:`app.services.user_service` — the production :class:`UserService`.

These tests verify:

* the eight spec methods exist, are async, and return the
  expected types
* business rules: email normalisation, uniqueness, required
  fields, soft-delete awareness
* exception mapping: SQLAlchemy errors are translated into
  the service-layer hierarchy; repository errors are never
  leaked
* transaction policy: the service never calls ``commit()``;
  ``flush`` / ``refresh`` / ``rollback`` are wired correctly
* the service satisfies the :class:`UserServiceProtocol`
  structurally (the runtime-checkable contract)

The tests use a hand-rolled in-memory ``FakeUserRepository``
plus a mocked session, so the whole suite runs without a
live PostgreSQL.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError

from app.models.user import User
from app.services.exceptions import (
    ConflictException,
    InfrastructureException,
    NotFoundException,
    ValidationException,
)
from app.services.interfaces import UserServiceProtocol
from app.services.user_service import UserService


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


class FakeUserRepository:
    """In-memory :class:`UserRepository` stand-in.

    The real repository inherits from :class:`BaseRepository`,
    which calls ``self._session.flush()`` after writes and
    returns the object. The fake mimics that contract so the
    service can call it without a real DB.
    """

    def __init__(
        self,
        session: FakeSession,
        *,
        create_raises: BaseException | None = None,
        soft_delete_raises: BaseException | None = None,
    ) -> None:
        self._users: dict[uuid.UUID, User] = {}
        self._session = session
        self._create_raises = create_raises
        self._soft_delete_raises = soft_delete_raises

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

    async def list_active(
        self, *, skip: int = 0, limit: int = 100
    ) -> list[User]:
        active = [
            u for u in self._users.values()
            if u.is_active and not u.is_deleted
        ]
        return active[skip : skip + limit]

    async def exists(self, user_id: uuid.UUID) -> bool:
        u = self._users.get(user_id)
        return u is not None and not u.is_deleted

    async def count(self) -> int:
        return len(self._users)

    async def create(self, obj: User) -> User:
        if self._create_raises is not None:
            raise self._create_raises
        if obj.id is None:
            obj.id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        if obj.created_at is None:
            obj.created_at = now
        if obj.updated_at is None:
            obj.updated_at = now
        self._users[obj.id] = obj
        return obj

    async def update(
        self, id: uuid.UUID, obj: User
    ) -> User | None:
        existing = self._users.get(id)
        if existing is None or existing.is_deleted:
            return None
        for col in User.__table__.columns:
            if col.name in ("id", "created_at"):
                continue
            setattr(existing, col.name, getattr(obj, col.name, None))
        return existing

    async def delete(self, id: uuid.UUID) -> bool:
        if id in self._users:
            del self._users[id]
            return True
        return False

    async def soft_delete(self, id: uuid.UUID) -> User | None:
        if self._soft_delete_raises is not None:
            raise self._soft_delete_raises
        existing = self._users.get(id)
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
def repo(session: FakeSession) -> FakeUserRepository:
    return FakeUserRepository(session)


@pytest.fixture
def service(
    session: FakeSession, repo: FakeUserRepository
) -> UserService:
    return UserService(repository=repo, session=session)


@pytest.fixture
def make_user() -> Any:
    """Factory: build a live, persisted User with optional overrides."""

    def _make(
        email: str = "alice@example.com",
        *,
        full_name: str | None = "Alice",
        is_active: bool = True,
        is_verified: bool = False,
        is_deleted: bool = False,
        password_hash: str = "hashed",
    ) -> User:
        return User(
            id=uuid.uuid4(),
            email=email,
            password_hash=password_hash,
            full_name=full_name,
            is_active=is_active,
            is_verified=is_verified,
            is_deleted=is_deleted,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )

    return _make


# ---------------------------------------------------------------------------
# Protocol satisfaction
# ---------------------------------------------------------------------------


def test_user_service_satisfies_protocol(service: UserService) -> None:
    assert isinstance(service, UserServiceProtocol)


def test_user_service_is_basemodel_subclass(service: UserService) -> None:
    from app.services.base import BaseService

    assert isinstance(service, BaseService)


# ---------------------------------------------------------------------------
# create_user
# ---------------------------------------------------------------------------


async def test_create_user_happy_path(service: UserService) -> None:
    user = await service.create_user(
        email="alice@example.com",
        password_hash="hashed-1",
        full_name="Alice",
    )
    assert user.email == "alice@example.com"
    assert user.password_hash == "hashed-1"
    assert user.full_name == "Alice"
    assert user.id is not None


async def test_create_user_normalises_email(service: UserService) -> None:
    user = await service.create_user(
        email="  ALICE@Example.COM ",
        password_hash="h",
    )
    assert user.email == "alice@example.com"


async def test_create_user_omits_full_name(service: UserService) -> None:
    user = await service.create_user(
        email="b@example.com", password_hash="h"
    )
    assert user.full_name is None


async def test_create_user_empty_email_raises(
    service: UserService,
) -> None:
    with pytest.raises(ValidationException, match="email"):
        await service.create_user(email="", password_hash="h")


async def test_create_user_whitespace_email_raises(
    service: UserService,
) -> None:
    with pytest.raises(ValidationException, match="email"):
        await service.create_user(email="   ", password_hash="h")


async def test_create_user_empty_password_raises(
    service: UserService,
) -> None:
    with pytest.raises(ValidationException, match="password_hash"):
        await service.create_user(
            email="a@example.com", password_hash=""
        )


async def test_create_user_duplicate_email_raises(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    existing = make_user(email="alice@example.com")
    repo._users[existing.id] = existing

    with pytest.raises(ConflictException) as exc_info:
        await service.create_user(
            email="alice@example.com", password_hash="h"
        )
    assert exc_info.value.code == "duplicate_email"


async def test_create_user_duplicate_normalised_email_raises(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    existing = make_user(email="alice@example.com")
    repo._users[existing.id] = existing

    with pytest.raises(ConflictException) as exc_info:
        await service.create_user(
            email="ALICE@example.com", password_hash="h"
        )
    assert exc_info.value.code == "duplicate_email"


async def test_create_user_integrity_error_translates_to_conflict(
    session: FakeSession,
) -> None:
    repo = FakeUserRepository(
        session,
        create_raises=IntegrityError("INSERT", {}, Exception("dup")),
    )
    service = UserService(repository=repo, session=session)
    with pytest.raises(ConflictException) as exc_info:
        await service.create_user(
            email="alice@example.com", password_hash="h"
        )
    assert exc_info.value.code == "duplicate_email"
    session.rollback.assert_awaited_once()


async def test_create_user_generic_sqlalchemy_error_translates_to_infra(
    session: FakeSession,
) -> None:
    repo = FakeUserRepository(
        session,
        create_raises=OperationalError("SELECT", {}, Exception("db down")),
    )
    service = UserService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.create_user(
            email="alice@example.com", password_hash="h"
        )
    assert exc_info.value.code == "db_error_create_user"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# get_user_by_id
# ---------------------------------------------------------------------------


async def test_get_user_by_id_returns_user(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user()
    repo._users[u.id] = u
    found = await service.get_user_by_id(u.id)
    assert found is not None
    assert found.id == u.id


async def test_get_user_by_id_returns_none_when_missing(
    service: UserService,
) -> None:
    assert await service.get_user_by_id(uuid.uuid4()) is None


async def test_get_user_by_id_returns_none_for_soft_deleted(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user(is_deleted=True)
    repo._users[u.id] = u
    assert await service.get_user_by_id(u.id) is None


async def test_get_user_by_id_rejects_non_uuid(
    service: UserService,
) -> None:
    with pytest.raises(ValidationException, match="user_id"):
        await service.get_user_by_id("not-a-uuid")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# get_user_by_email
# ---------------------------------------------------------------------------


async def test_get_user_by_email_returns_user(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user(email="alice@example.com")
    repo._users[u.id] = u
    found = await service.get_user_by_email("alice@example.com")
    assert found is not None
    assert found.id == u.id


async def test_get_user_by_email_normalises_input(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user(email="alice@example.com")
    repo._users[u.id] = u
    found = await service.get_user_by_email("  ALICE@Example.COM ")
    assert found is not None


async def test_get_user_by_email_returns_none_when_missing(
    service: UserService,
) -> None:
    assert (
        await service.get_user_by_email("nobody@example.com") is None
    )


async def test_get_user_by_email_returns_none_for_soft_deleted(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user(email="alice@example.com", is_deleted=True)
    repo._users[u.id] = u
    assert (
        await service.get_user_by_email("alice@example.com") is None
    )


async def test_get_user_by_email_empty_raises(
    service: UserService,
) -> None:
    with pytest.raises(ValidationException, match="email"):
        await service.get_user_by_email("")


# ---------------------------------------------------------------------------
# list_active_users
# ---------------------------------------------------------------------------


async def test_list_active_users_returns_only_active(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    a = make_user(email="a@x.com")
    b = make_user(email="b@x.com", is_active=False)
    c = make_user(email="c@x.com")
    for u in (a, b, c):
        repo._users[u.id] = u
    result = await service.list_active_users()
    assert {u.id for u in result} == {a.id, c.id}


async def test_list_active_users_filters_soft_deleted(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    a = make_user(email="a@x.com")
    sd = make_user(email="b@x.com", is_deleted=True)
    for u in (a, sd):
        repo._users[u.id] = u
    result = await service.list_active_users()
    assert {u.id for u in result} == {a.id}


async def test_list_active_users_pagination(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    users = [
        make_user(email=f"u{i}@x.com") for i in range(5)
    ]
    for u in users:
        repo._users[u.id] = u
    page1 = await service.list_active_users(skip=0, limit=2)
    page2 = await service.list_active_users(skip=2, limit=2)
    assert len(page1) == 2
    assert len(page2) == 2
    assert {u.id for u in page1}.isdisjoint({u.id for u in page2})


async def test_list_active_users_negative_skip_raises(
    service: UserService,
) -> None:
    with pytest.raises(ValidationException, match="skip"):
        await service.list_active_users(skip=-1)


async def test_list_active_users_zero_limit_raises(
    service: UserService,
) -> None:
    with pytest.raises(ValidationException, match="limit"):
        await service.list_active_users(limit=0)


# ---------------------------------------------------------------------------
# user_exists
# ---------------------------------------------------------------------------


async def test_user_exists_true_for_live(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user()
    repo._users[u.id] = u
    assert await service.user_exists(u.id) is True


async def test_user_exists_false_for_soft_deleted(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user(is_deleted=True)
    repo._users[u.id] = u
    assert await service.user_exists(u.id) is False


async def test_user_exists_false_for_missing(service: UserService) -> None:
    assert await service.user_exists(uuid.uuid4()) is False


async def test_user_exists_rejects_non_uuid(service: UserService) -> None:
    with pytest.raises(ValidationException, match="user_id"):
        await service.user_exists(123)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# count_users
# ---------------------------------------------------------------------------


async def test_count_users_includes_soft_deleted(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    for i in range(3):
        u = make_user(email=f"u{i}@x.com", is_deleted=(i == 0))
        repo._users[u.id] = u
    assert await service.count_users() == 3


async def test_count_users_empty(service: UserService) -> None:
    assert await service.count_users() == 0


# ---------------------------------------------------------------------------
# update_user
# ---------------------------------------------------------------------------


async def test_update_user_changes_full_name(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user()
    repo._users[u.id] = u
    updated = await service.update_user(u.id, full_name="Bob")
    assert updated.full_name == "Bob"


async def test_update_user_changes_is_active(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user()
    repo._users[u.id] = u
    updated = await service.update_user(u.id, is_active=False)
    assert updated.is_active is False


async def test_update_user_changes_is_verified(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user()
    repo._users[u.id] = u
    updated = await service.update_user(u.id, is_verified=True)
    assert updated.is_verified is True


async def test_update_user_changes_email(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user()
    repo._users[u.id] = u
    updated = await service.update_user(u.id, email="new@example.com")
    assert updated.email == "new@example.com"


async def test_update_user_email_normalises(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user()
    repo._users[u.id] = u
    updated = await service.update_user(
        u.id, email="  NEW@Example.COM "
    )
    assert updated.email == "new@example.com"


async def test_update_user_same_email_no_conflict(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user(email="alice@example.com")
    repo._users[u.id] = u
    updated = await service.update_user(
        u.id, email="alice@example.com", full_name="Alice2"
    )
    assert updated.email == "alice@example.com"
    assert updated.full_name == "Alice2"


async def test_update_user_duplicate_email_raises(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    me = make_user(email="me@x.com")
    other = make_user(email="other@x.com")
    repo._users[me.id] = me
    repo._users[other.id] = other
    with pytest.raises(ConflictException) as exc_info:
        await service.update_user(me.id, email="other@x.com")
    assert exc_info.value.code == "duplicate_email"


async def test_update_user_empty_email_raises(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user()
    repo._users[u.id] = u
    with pytest.raises(ValidationException) as exc_info:
        await service.update_user(u.id, email="   ")
    assert exc_info.value.code == "empty_email"


async def test_update_user_missing_raises(
    service: UserService,
) -> None:
    with pytest.raises(NotFoundException) as exc_info:
        await service.update_user(uuid.uuid4(), full_name="X")
    assert exc_info.value.code == "user_not_found"


async def test_update_user_soft_deleted_raises(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user(is_deleted=True)
    repo._users[u.id] = u
    with pytest.raises(NotFoundException) as exc_info:
        await service.update_user(u.id, full_name="X")
    assert exc_info.value.code == "user_not_found"


async def test_update_user_rejects_non_uuid(service: UserService) -> None:
    with pytest.raises(ValidationException, match="user_id"):
        await service.update_user("nope")  # type: ignore[arg-type]


async def test_update_user_no_changes_returns_unchanged(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user(full_name="Alice")
    repo._users[u.id] = u
    updated = await service.update_user(u.id)
    assert updated.full_name == "Alice"
    assert updated.email == u.email


async def test_update_user_calls_flush_and_refresh(
    service: UserService,
    make_user: Any,
    repo: FakeUserRepository,
    session: FakeSession,
) -> None:
    u = make_user()
    repo._users[u.id] = u
    await service.update_user(u.id, full_name="Bob")
    session.flush.assert_awaited()
    session.refresh.assert_awaited()


async def test_update_user_integrity_error_translates_to_conflict(
    session: FakeSession,
    make_user: Any,
) -> None:
    u = make_user()
    repo = FakeUserRepository(session)
    repo._users[u.id] = u
    session.flush.side_effect = IntegrityError(
        "UPDATE", {}, Exception("dup")
    )
    service = UserService(repository=repo, session=session)
    with pytest.raises(ConflictException) as exc_info:
        await service.update_user(u.id, email="new@x.com")
    assert exc_info.value.code == "duplicate_email"
    session.rollback.assert_awaited_once()


async def test_update_user_generic_error_translates_to_infra(
    session: FakeSession, make_user: Any
) -> None:
    u = make_user()
    repo = FakeUserRepository(session)
    repo._users[u.id] = u
    session.flush.side_effect = OperationalError(
        "UPDATE", {}, Exception("db down")
    )
    service = UserService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.update_user(u.id, full_name="X")
    assert exc_info.value.code == "db_error_update_user"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# delete_user
# ---------------------------------------------------------------------------


async def test_delete_user_soft_deletes_live(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user()
    repo._users[u.id] = u
    assert await service.delete_user(u.id) is True
    assert repo._users[u.id].is_deleted is True


async def test_delete_user_already_deleted_returns_false(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user(is_deleted=True)
    repo._users[u.id] = u
    assert await service.delete_user(u.id) is False


async def test_delete_user_missing_returns_false(
    service: UserService,
) -> None:
    assert await service.delete_user(uuid.uuid4()) is False


async def test_delete_user_rejects_non_uuid(service: UserService) -> None:
    with pytest.raises(ValidationException, match="user_id"):
        await service.delete_user(42)  # type: ignore[arg-type]


async def test_delete_user_db_error_translates_to_infra(
    session: FakeSession, make_user: Any
) -> None:
    u = make_user()
    repo = FakeUserRepository(
        session, soft_delete_raises=OperationalError("DEL", {}, Exception("x"))
    )
    repo._users[u.id] = u
    service = UserService(repository=repo, session=session)
    with pytest.raises(InfrastructureException) as exc_info:
        await service.delete_user(u.id)
    assert exc_info.value.code == "db_error_delete_user"
    session.rollback.assert_awaited_once()


# ---------------------------------------------------------------------------
# execute (abstract seam)
# ---------------------------------------------------------------------------


async def test_execute_raises_not_implemented(
    service: UserService,
) -> None:
    with pytest.raises(NotImplementedError, match="typed methods"):
        await service.execute()


# ---------------------------------------------------------------------------
# Soft-delete awareness: end-to-end
# ---------------------------------------------------------------------------


async def test_deleted_user_invisible_to_every_read(
    service: UserService, make_user: Any, repo: FakeUserRepository
) -> None:
    u = make_user(email="alice@example.com")
    repo._users[u.id] = u
    await service.delete_user(u.id)

    assert await service.get_user_by_id(u.id) is None
    assert await service.get_user_by_email("alice@example.com") is None
    assert await service.user_exists(u.id) is False
    assert all(
        x.id != u.id for x in await service.list_active_users()
    )
    with pytest.raises(NotFoundException):
        await service.update_user(u.id, full_name="X")
