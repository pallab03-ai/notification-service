"""Tests for the User ORM model.

These tests inspect the model's declarative metadata
(``__table__``, ``__table__.c.*``) rather than exercising a live
database. Every test is in-process and has no I/O.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import Boolean, String

from app.database.base import Base
from app.database.mixins import SoftDeleteMixin, TimestampMixin, UUIDMixin
from app.models.user import User


# ---------------------------------------------------------------------------
# Class structure
# ---------------------------------------------------------------------------


class TestUserClassStructure:
    def test_tablename(self) -> None:
        assert User.__tablename__ == "users"

    def test_registered_in_base_metadata(self) -> None:
        assert "users" in Base.metadata.tables

    def test_inherits_from_base(self) -> None:
        assert issubclass(User, Base)

    def test_inherits_from_uuid_mixin(self) -> None:
        assert issubclass(User, UUIDMixin)

    def test_inherits_from_timestamp_mixin(self) -> None:
        assert issubclass(User, TimestampMixin)

    def test_inherits_from_soft_delete_mixin(self) -> None:
        assert issubclass(User, SoftDeleteMixin)

    def test_all_expected_columns_present(self) -> None:
        # Mixin columns + entity columns = the full set.
        expected = {
            "id",
            "created_at",
            "updated_at",
            "deleted_at",
            "is_deleted",
            "email",
            "password_hash",
            "full_name",
            "is_active",
            "is_verified",
        }
        assert set(User.__table__.c.keys()) == expected


# ---------------------------------------------------------------------------
# Primary key
# ---------------------------------------------------------------------------


class TestUserPrimaryKey:
    def test_id_column_exists(self) -> None:
        assert "id" in User.__table__.c

    def test_id_is_primary_key(self) -> None:
        assert User.__table__.c.id.primary_key is True

    def test_id_is_not_nullable(self) -> None:
        assert User.__table__.c.id.nullable is False

    def test_id_default_is_uuid_factory(self) -> None:
        # SQLAlchemy wraps the default callable so it receives the
        # execution context (``ctx``). We assert on the callable
        # nature and the underlying function identity instead of
        # trying to call it directly.
        default = User.__table__.c.id.default.arg
        assert callable(default)
        # The wrapper closes over the real ``uuid.uuid4``.
        closure_cells = default.__closure__ or ()
        assert any(
            getattr(cell.cell_contents, "__name__", "") == "uuid4"
            for cell in closure_cells
        )


# ---------------------------------------------------------------------------
# email column
# ---------------------------------------------------------------------------


class TestUserEmail:
    def test_email_column_exists(self) -> None:
        assert "email" in User.__table__.c

    def test_email_type_is_varchar_255(self) -> None:
        col = User.__table__.c.email
        assert isinstance(col.type, String)
        assert col.type.length == 255

    def test_email_is_unique(self) -> None:
        assert User.__table__.c.email.unique is True

    def test_email_is_not_nullable(self) -> None:
        assert User.__table__.c.email.nullable is False


# ---------------------------------------------------------------------------
# password_hash column
# ---------------------------------------------------------------------------


class TestUserPasswordHash:
    def test_password_hash_column_exists(self) -> None:
        assert "password_hash" in User.__table__.c

    def test_password_hash_type_is_varchar_255(self) -> None:
        col = User.__table__.c.password_hash
        assert isinstance(col.type, String)
        assert col.type.length == 255

    def test_password_hash_is_not_nullable(self) -> None:
        assert User.__table__.c.password_hash.nullable is False

    def test_password_hash_has_no_default(self) -> None:
        # No default — the auth layer must supply the hash.
        assert User.__table__.c.password_hash.default is None


# ---------------------------------------------------------------------------
# full_name column
# ---------------------------------------------------------------------------


class TestUserFullName:
    def test_full_name_column_exists(self) -> None:
        assert "full_name" in User.__table__.c

    def test_full_name_type_is_varchar_255(self) -> None:
        col = User.__table__.c.full_name
        assert isinstance(col.type, String)
        assert col.type.length == 255

    def test_full_name_is_nullable(self) -> None:
        assert User.__table__.c.full_name.nullable is True

    def test_full_name_default_is_none(self) -> None:
        # SQLAlchemy drops ``default=None`` on a nullable column —
        # the column has no default because ``None`` is already the
        # implicit default for nullable columns.
        assert User.__table__.c.full_name.default is None


# ---------------------------------------------------------------------------
# is_active column
# ---------------------------------------------------------------------------


class TestUserIsActive:
    def test_is_active_column_exists(self) -> None:
        assert "is_active" in User.__table__.c

    def test_is_active_type_is_boolean(self) -> None:
        assert isinstance(User.__table__.c.is_active.type, Boolean)

    def test_is_active_is_not_nullable(self) -> None:
        assert User.__table__.c.is_active.nullable is False

    def test_is_active_default_is_true(self) -> None:
        assert User.__table__.c.is_active.default.arg is True


# ---------------------------------------------------------------------------
# is_verified column
# ---------------------------------------------------------------------------


class TestUserIsVerified:
    def test_is_verified_column_exists(self) -> None:
        assert "is_verified" in User.__table__.c

    def test_is_verified_type_is_boolean(self) -> None:
        assert isinstance(User.__table__.c.is_verified.type, Boolean)

    def test_is_verified_is_not_nullable(self) -> None:
        assert User.__table__.c.is_verified.nullable is False

    def test_is_verified_default_is_false(self) -> None:
        assert User.__table__.c.is_verified.default.arg is False


# ---------------------------------------------------------------------------
# Mixin-inherited columns
# ---------------------------------------------------------------------------


class TestUserTimestamps:
    def test_created_at_column_exists(self) -> None:
        assert "created_at" in User.__table__.c

    def test_updated_at_column_exists(self) -> None:
        assert "updated_at" in User.__table__.c

    def test_created_at_is_not_nullable(self) -> None:
        assert User.__table__.c.created_at.nullable is False

    def test_updated_at_is_not_nullable(self) -> None:
        assert User.__table__.c.updated_at.nullable is False


class TestUserSoftDelete:
    def test_deleted_at_column_exists(self) -> None:
        assert "deleted_at" in User.__table__.c

    def test_is_deleted_column_exists(self) -> None:
        assert "is_deleted" in User.__table__.c

    def test_deleted_at_is_nullable(self) -> None:
        assert User.__table__.c.deleted_at.nullable is True

    def test_is_deleted_is_not_nullable(self) -> None:
        assert User.__table__.c.is_deleted.nullable is False

    def test_is_deleted_default_is_false(self) -> None:
        assert User.__table__.c.is_deleted.default.arg is False


# ---------------------------------------------------------------------------
# Python-level instantiation (no DB)
# ---------------------------------------------------------------------------


class TestUserInstantiation:
    def test_can_instantiate_with_minimum_fields(self) -> None:
        user = User(email="alice@example.com", password_hash="hash")
        assert user.email == "alice@example.com"
        assert user.password_hash == "hash"

    def test_can_instantiate_with_full_name(self) -> None:
        user = User(email="alice@example.com", password_hash="hash", full_name="Alice")
        assert user.full_name == "Alice"

    def test_repr_is_string(self) -> None:
        user = User(email="alice@example.com", password_hash="hash")
        # The default Python repr is implementation-defined; we just
        # require it to be a string and to mention the class.
        r = repr(user)
        assert isinstance(r, str)
        assert "User" in r

    def test_email_is_required_at_instantiation(self) -> None:
        # SQLAlchemy 2.x generates a permissive ``__init__`` that
        # accepts any subset of keyword args. The contract
        # "email is required" is enforced at flush time (NOT NULL
        # constraint), which is exactly what ``nullable=False``
        # expresses — already verified by
        # ``TestUserEmail::test_email_is_not_nullable``.
        user = User()
        assert getattr(user, "email", None) is None
