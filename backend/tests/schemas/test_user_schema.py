"""Tests for the User Pydantic schemas.

The schemas live in :mod:`app.schemas.user`. The four shapes are
exercised end-to-end: field presence, validation, the
"no password exposure" invariant, and round-tripping from the
ORM model.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.models.user import User
from app.schemas.user import UserCreate, UserInDB, UserRead, UserUpdate


# ---------------------------------------------------------------------------
# Shared factory
# ---------------------------------------------------------------------------


def _make_user(
    *,
    id: uuid.UUID | None = None,  # noqa: A002
    email: str = "alice@example.com",
    password_hash: str = "$2b$12$hash",
    full_name: str | None = "Alice",
    is_active: bool = True,
    is_verified: bool = False,
    is_deleted: bool = False,
) -> User:
    """Build a populated ``User`` instance for schema tests.

    All defaults are populated so that ``UserRead`` (which requires
    every field) can validate the instance without a database
    flush.
    """
    now = datetime.now(timezone.utc)
    return User(
        id=id or uuid.uuid4(),
        email=email,
        password_hash=password_hash,
        full_name=full_name,
        is_active=is_active,
        is_verified=is_verified,
        is_deleted=is_deleted,
        created_at=now,
        updated_at=now,
    )


# ---------------------------------------------------------------------------
# UserCreate
# ---------------------------------------------------------------------------


class TestUserCreate:
    def test_accepts_valid_input(self) -> None:
        u = UserCreate(email="alice@example.com", password="hunter22", full_name="Alice")
        assert u.email == "alice@example.com"
        assert u.password == "hunter22"
        assert u.full_name == "Alice"

    def test_full_name_is_optional(self) -> None:
        u = UserCreate(email="alice@example.com", password="hunter22")
        assert u.full_name is None

    def test_email_is_required(self) -> None:
        with pytest.raises(ValidationError):
            UserCreate(password="hunter22")  # type: ignore[call-arg]

    def test_password_is_required(self) -> None:
        with pytest.raises(ValidationError):
            UserCreate(email="alice@example.com")  # type: ignore[call-arg]

    def test_rejects_invalid_email(self) -> None:
        with pytest.raises(ValidationError):
            UserCreate(email="not-an-email", password="hunter22")

    def test_strips_whitespace(self) -> None:
        # ``SchemaBase`` sets ``str_strip_whitespace=True``.
        u = UserCreate(
            email="  alice@example.com  ",
            password="  hunter22  ",
            full_name="  Alice  ",
        )
        assert u.email == "alice@example.com"
        assert u.password == "hunter22"
        assert u.full_name == "Alice"

    def test_does_not_carry_id(self) -> None:
        # The server generates the id; the public create payload
        # must not accept one.
        with pytest.raises(ValidationError):
            UserCreate(
                email="alice@example.com",
                password="hunter22",
                id=uuid.uuid4(),  # type: ignore[call-arg]
            )

    def test_does_not_carry_password_hash(self) -> None:
        # The public create payload takes a raw password, not a
        # pre-hashed value.
        with pytest.raises(ValidationError):
            UserCreate(
                email="alice@example.com",
                password="hunter22",
                password_hash="hash",  # type: ignore[call-arg]
            )


# ---------------------------------------------------------------------------
# UserRead
# ---------------------------------------------------------------------------


class TestUserRead:
    def test_built_from_user(self) -> None:
        user = _make_user(email="alice@example.com", full_name="Alice")
        r = UserRead.model_validate(user)
        assert r.id == user.id
        assert r.email == "alice@example.com"
        assert r.full_name == "Alice"
        assert r.is_active is True
        assert r.is_verified is False
        assert r.created_at == user.created_at
        assert r.updated_at == user.updated_at

    def test_does_not_expose_password_hash(self) -> None:
        user = _make_user(password_hash="super-secret-hash")
        r = UserRead.model_validate(user)
        assert not hasattr(r, "password_hash")
        assert "password_hash" not in r.model_dump()
        assert "password_hash" not in r.model_dump_json()

    def test_does_not_expose_soft_delete_columns(self) -> None:
        user = _make_user(is_deleted=True)
        r = UserRead.model_validate(user)
        # The public schema carries neither soft-delete column.
        assert not hasattr(r, "is_deleted")
        assert not hasattr(r, "deleted_at")
        assert "is_deleted" not in r.model_dump()
        assert "deleted_at" not in r.model_dump_json()

    def test_serializes_to_dict(self) -> None:
        r = UserRead.model_validate(_make_user())
        d = r.model_dump()
        assert d["email"] == "alice@example.com"
        assert d["is_active"] is True
        assert d["is_verified"] is False
        # Public payload must not contain any secret.
        assert "password_hash" not in d

    def test_serializes_to_json(self) -> None:
        r = UserRead.model_validate(_make_user())
        j = r.model_dump_json()
        assert "alice@example.com" in j
        assert "password_hash" not in j
        assert "is_deleted" not in j

    def test_constructible_directly(self) -> None:
        r = UserRead(
            id=uuid.uuid4(),
            email="alice@example.com",
            full_name="Alice",
            is_active=True,
            is_verified=True,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        assert r.is_verified is True


# ---------------------------------------------------------------------------
# UserUpdate
# ---------------------------------------------------------------------------


class TestUserUpdate:
    def test_all_fields_optional(self) -> None:
        u = UserUpdate()
        assert u.email is None
        assert u.full_name is None
        assert u.is_active is None
        assert u.is_verified is None

    def test_accepts_partial_update(self) -> None:
        u = UserUpdate(email="new@example.com")
        assert u.email == "new@example.com"
        assert u.full_name is None
        assert u.is_active is None
        assert u.is_verified is None

    def test_rejects_invalid_email(self) -> None:
        with pytest.raises(ValidationError):
            UserUpdate(email="bad")

    def test_full_name_can_be_set_to_none(self) -> None:
        # An explicit ``None`` must be distinguishable from "not
        # supplied" by Pydantic; here we test that the assignment
        # is accepted and serialised as ``None``.
        u = UserUpdate(full_name=None)
        assert u.full_name is None

    def test_does_not_accept_password_hash(self) -> None:
        with pytest.raises(ValidationError):
            UserUpdate(password_hash="hash")  # type: ignore[call-arg]

    def test_does_not_accept_password(self) -> None:
        with pytest.raises(ValidationError):
            UserUpdate(password="plaintext")  # type: ignore[call-arg]


# ---------------------------------------------------------------------------
# UserInDB
# ---------------------------------------------------------------------------


class TestUserInDB:
    def test_inherits_user_read(self) -> None:
        assert issubclass(UserInDB, UserRead)

    def test_includes_password_hash(self) -> None:
        u = UserInDB(
            id=uuid.uuid4(),
            email="alice@example.com",
            full_name="Alice",
            is_active=True,
            is_verified=False,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            password_hash="$2b$12$hash",
        )
        assert u.password_hash == "$2b$12$hash"
        assert "password_hash" in u.model_dump()

    def test_built_from_user(self) -> None:
        user = _make_user(password_hash="$2b$12$hash")
        u = UserInDB.model_validate(user)
        assert u.password_hash == "$2b$12$hash"
        assert u.email == "alice@example.com"

    def test_does_not_serialize_to_json_for_public_use(self) -> None:
        # ``UserInDB`` is internal; it carries the hash. A test
        # pinning this contract documents that the public layer
        # (HTTP responses) must use ``UserRead`` instead.
        u = UserInDB.model_validate(_make_user())
        assert "password_hash" in u.model_dump_json()
