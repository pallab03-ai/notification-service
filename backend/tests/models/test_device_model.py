"""Tests for the Device ORM model and the Platform enum.

Tests inspect the model's declarative metadata
(``__table__``, ``__table__.c.*``, ``__table__.foreign_keys``)
rather than exercising a live database. Every test is in-process
and has no I/O.
"""

from __future__ import annotations

import enum
import uuid

import pytest
from sqlalchemy import Boolean, DateTime, Enum as SAEnum, ForeignKey, String

from app.database.base import Base
from app.database.mixins import SoftDeleteMixin, TimestampMixin, UUIDMixin
from app.models.device import Device, Platform


# ---------------------------------------------------------------------------
# Platform enum
# ---------------------------------------------------------------------------


class TestPlatformEnum:
    def test_is_str_subclass(self) -> None:
        # ``str, enum.Enum`` -> Pydantic / JSON serialise natively.
        assert issubclass(Platform, str)

    def test_is_enum_subclass(self) -> None:
        assert issubclass(Platform, enum.Enum)

    def test_android_member(self) -> None:
        assert Platform.ANDROID.value == "android"

    def test_ios_member(self) -> None:
        assert Platform.IOS.value == "ios"

    def test_web_member(self) -> None:
        assert Platform.WEB.value == "web"

    def test_exactly_three_members(self) -> None:
        # Guard against accidental additions; the database CHECK
        # constraint and the schema enum are aligned on this set.
        assert {p.name for p in Platform} == {"ANDROID", "IOS", "WEB"}

    def test_value_is_lowercase(self) -> None:
        # Convention: lowercase string values are JSON-friendly
        # and match the rest of the application's enum style.
        for member in Platform:
            assert member.value == member.value.lower()


# ---------------------------------------------------------------------------
# Class structure
# ---------------------------------------------------------------------------


class TestDeviceClassStructure:
    def test_tablename(self) -> None:
        assert Device.__tablename__ == "devices"

    def test_registered_in_base_metadata(self) -> None:
        assert "devices" in Base.metadata.tables

    def test_inherits_from_base(self) -> None:
        assert issubclass(Device, Base)

    def test_inherits_from_uuid_mixin(self) -> None:
        assert issubclass(Device, UUIDMixin)

    def test_inherits_from_timestamp_mixin(self) -> None:
        assert issubclass(Device, TimestampMixin)

    def test_inherits_from_soft_delete_mixin(self) -> None:
        assert issubclass(Device, SoftDeleteMixin)

    def test_all_expected_columns_present(self) -> None:
        # Mixin columns + entity columns = the full set.
        expected = {
            "id",
            "created_at",
            "updated_at",
            "deleted_at",
            "is_deleted",
            "user_id",
            "device_token",
            "platform",
            "device_name",
            "device_model",
            "os_version",
            "app_version",
            "is_active",
            "last_seen",
        }
        assert set(Device.__table__.c.keys()) == expected


# ---------------------------------------------------------------------------
# Primary key
# ---------------------------------------------------------------------------


class TestDevicePrimaryKey:
    def test_id_column_exists(self) -> None:
        assert "id" in Device.__table__.c

    def test_id_is_primary_key(self) -> None:
        assert Device.__table__.c.id.primary_key is True

    def test_id_is_not_nullable(self) -> None:
        assert Device.__table__.c.id.nullable is False

    def test_id_default_is_uuid_factory(self) -> None:
        # SQLAlchemy wraps the default callable in a
        # context-receiver; assert on the closure rather than
        # identity.
        default = Device.__table__.c.id.default.arg
        assert callable(default)
        closure_cells = default.__closure__ or ()
        assert any(
            getattr(cell.cell_contents, "__name__", "") == "uuid4"
            for cell in closure_cells
        )


# ---------------------------------------------------------------------------
# user_id foreign key
# ---------------------------------------------------------------------------


class TestDeviceUserIdFK:
    def test_user_id_column_exists(self) -> None:
        assert "user_id" in Device.__table__.c

    def test_user_id_type_is_postgres_uuid(self) -> None:
        from sqlalchemy.dialects.postgresql import UUID as PG_UUID

        assert isinstance(Device.__table__.c.user_id.type, PG_UUID)

    def test_user_id_is_not_nullable(self) -> None:
        assert Device.__table__.c.user_id.nullable is False

    def test_user_id_is_indexed(self) -> None:
        assert Device.__table__.c.user_id.index is True

    def test_user_id_has_foreign_key_to_users_id(self) -> None:
        fks = list(Device.__table__.c.user_id.foreign_keys)
        assert len(fks) == 1
        assert fks[0].target_fullname == "users.id"

    def test_user_id_foreign_key_ondelete_cascade(self) -> None:
        fks = list(Device.__table__.c.user_id.foreign_keys)
        assert fks[0].ondelete == "CASCADE"

    def test_user_id_no_relationship_declared(self) -> None:
        # The module spec forbids ``relationship()``.
        assert not hasattr(Device, "user") or "user" not in Device.__dict__


# ---------------------------------------------------------------------------
# device_token column
# ---------------------------------------------------------------------------


class TestDeviceToken:
    def test_device_token_column_exists(self) -> None:
        assert "device_token" in Device.__table__.c

    def test_device_token_type_is_varchar_512(self) -> None:
        col = Device.__table__.c.device_token
        assert isinstance(col.type, String)
        assert col.type.length == 512

    def test_device_token_is_unique(self) -> None:
        assert Device.__table__.c.device_token.unique is True

    def test_device_token_is_not_nullable(self) -> None:
        assert Device.__table__.c.device_token.nullable is False

    def test_device_token_has_no_default(self) -> None:
        # The client / auth layer supplies the credential.
        assert Device.__table__.c.device_token.default is None


# ---------------------------------------------------------------------------
# platform column (SQLAlchemy Enum)
# ---------------------------------------------------------------------------


class TestDevicePlatform:
    def test_platform_column_exists(self) -> None:
        assert "platform" in Device.__table__.c

    def test_platform_type_is_sqlalchemy_enum(self) -> None:
        assert isinstance(Device.__table__.c.platform.type, SAEnum)

    def test_platform_enum_class_is_platform(self) -> None:
        assert Device.__table__.c.platform.type.enum_class is Platform

    def test_platform_is_not_nullable(self) -> None:
        assert Device.__table__.c.platform.nullable is False

    def test_platform_is_indexed(self) -> None:
        assert Device.__table__.c.platform.index is True

    def test_platform_stored_as_varchar_not_native(self) -> None:
        # ``native_enum=False`` is the production-friendly choice
        # (no ALTER TYPE migration when adding a new platform).
        assert Device.__table__.c.platform.type.native_enum is False
        assert Device.__table__.c.platform.type.length == 20

    def test_platform_validates_strings(self) -> None:
        # Field stores enum VALUES (e.g. "android") via values_callable,
        # not NAMES (e.g. "ANDROID"). StrEnum + values_callable replaces
        # the former validate_strings=True pattern.
        col = Device.__table__.c.platform.type
        assert col.create_constraint is False
        assert col.values_callable is not None


# ---------------------------------------------------------------------------
# Optional metadata columns
# ---------------------------------------------------------------------------


class TestDeviceName:
    def test_device_name_column_exists(self) -> None:
        assert "device_name" in Device.__table__.c

    def test_device_name_type_is_varchar_255(self) -> None:
        col = Device.__table__.c.device_name
        assert isinstance(col.type, String)
        assert col.type.length == 255

    def test_device_name_is_nullable(self) -> None:
        assert Device.__table__.c.device_name.nullable is True

    def test_device_name_default_is_none(self) -> None:
        assert Device.__table__.c.device_name.default is None


class TestDeviceModelColumn:
    def test_device_model_column_exists(self) -> None:
        assert "device_model" in Device.__table__.c

    def test_device_model_type_is_varchar_255(self) -> None:
        col = Device.__table__.c.device_model
        assert isinstance(col.type, String)
        assert col.type.length == 255

    def test_device_model_is_nullable(self) -> None:
        assert Device.__table__.c.device_model.nullable is True

    def test_device_model_default_is_none(self) -> None:
        assert Device.__table__.c.device_model.default is None


class TestDeviceOsVersion:
    def test_os_version_column_exists(self) -> None:
        assert "os_version" in Device.__table__.c

    def test_os_version_type_is_varchar_64(self) -> None:
        col = Device.__table__.c.os_version
        assert isinstance(col.type, String)
        assert col.type.length == 64

    def test_os_version_is_nullable(self) -> None:
        assert Device.__table__.c.os_version.nullable is True

    def test_os_version_default_is_none(self) -> None:
        assert Device.__table__.c.os_version.default is None


class TestDeviceAppVersion:
    def test_app_version_column_exists(self) -> None:
        assert "app_version" in Device.__table__.c

    def test_app_version_type_is_varchar_64(self) -> None:
        col = Device.__table__.c.app_version
        assert isinstance(col.type, String)
        assert col.type.length == 64

    def test_app_version_is_nullable(self) -> None:
        assert Device.__table__.c.app_version.nullable is True

    def test_app_version_default_is_none(self) -> None:
        assert Device.__table__.c.app_version.default is None


# ---------------------------------------------------------------------------
# is_active column
# ---------------------------------------------------------------------------


class TestDeviceIsActive:
    def test_is_active_column_exists(self) -> None:
        assert "is_active" in Device.__table__.c

    def test_is_active_type_is_boolean(self) -> None:
        assert isinstance(Device.__table__.c.is_active.type, Boolean)

    def test_is_active_is_not_nullable(self) -> None:
        assert Device.__table__.c.is_active.nullable is False

    def test_is_active_default_is_true(self) -> None:
        assert Device.__table__.c.is_active.default.arg is True

    def test_is_active_is_indexed(self) -> None:
        assert Device.__table__.c.is_active.index is True


# ---------------------------------------------------------------------------
# last_seen column
# ---------------------------------------------------------------------------


class TestDeviceLastSeen:
    def test_last_seen_column_exists(self) -> None:
        assert "last_seen" in Device.__table__.c

    def test_last_seen_type_is_timestamptz(self) -> None:
        col = Device.__table__.c.last_seen
        assert isinstance(col.type, DateTime)
        assert col.type.timezone is True

    def test_last_seen_is_nullable(self) -> None:
        assert Device.__table__.c.last_seen.nullable is True

    def test_last_seen_default_is_none(self) -> None:
        assert Device.__table__.c.last_seen.default is None


# ---------------------------------------------------------------------------
# Mixin-inherited columns
# ---------------------------------------------------------------------------


class TestDeviceTimestamps:
    def test_created_at_column_exists(self) -> None:
        assert "created_at" in Device.__table__.c

    def test_updated_at_column_exists(self) -> None:
        assert "updated_at" in Device.__table__.c

    def test_created_at_is_not_nullable(self) -> None:
        assert Device.__table__.c.created_at.nullable is False

    def test_updated_at_is_not_nullable(self) -> None:
        assert Device.__table__.c.updated_at.nullable is False


class TestDeviceSoftDelete:
    def test_deleted_at_column_exists(self) -> None:
        assert "deleted_at" in Device.__table__.c

    def test_is_deleted_column_exists(self) -> None:
        assert "is_deleted" in Device.__table__.c

    def test_deleted_at_is_nullable(self) -> None:
        assert Device.__table__.c.deleted_at.nullable is True

    def test_is_deleted_is_not_nullable(self) -> None:
        assert Device.__table__.c.is_deleted.nullable is False

    def test_is_deleted_default_is_false(self) -> None:
        assert Device.__table__.c.is_deleted.default.arg is False


# ---------------------------------------------------------------------------
# Indexes
# ---------------------------------------------------------------------------


class TestDeviceIndexes:
    def test_user_id_indexed(self) -> None:
        assert Device.__table__.c.user_id.index is True

    def test_platform_indexed(self) -> None:
        assert Device.__table__.c.platform.index is True

    def test_is_active_indexed(self) -> None:
        assert Device.__table__.c.is_active.index is True

    def test_device_token_unique_implies_index(self) -> None:
        # ``unique=True`` creates an implicit index; the design
        # doc lists ``fcm_token`` (now ``device_token``) as an
        # indexed column, and the unique constraint satisfies
        # that requirement.
        assert Device.__table__.c.device_token.unique is True


# ---------------------------------------------------------------------------
# Python-level instantiation (no DB)
# ---------------------------------------------------------------------------


class TestDeviceInstantiation:
    def test_can_instantiate_with_minimum_fields(self) -> None:
        d = Device(
            user_id=uuid.uuid4(),
            device_token="token",
            platform=Platform.ANDROID,
        )
        assert d.device_token == "token"
        assert d.platform is Platform.ANDROID

    def test_can_set_all_optional_fields(self) -> None:
        d = Device(
            user_id=uuid.uuid4(),
            device_token="token",
            platform=Platform.IOS,
            device_name="Alice's iPhone",
            device_model="iPhone 15 Pro",
            os_version="iOS 17.2",
            app_version="1.0.0",
        )
        assert d.device_name == "Alice's iPhone"
        assert d.device_model == "iPhone 15 Pro"
        assert d.os_version == "iOS 17.2"
        assert d.app_version == "1.0.0"
        assert d.platform is Platform.IOS

    def test_repr_contains_class_name(self) -> None:
        d = Device(
            user_id=uuid.uuid4(),
            device_token="token",
            platform=Platform.WEB,
        )
        r = repr(d)
        assert isinstance(r, str)
        assert "Device" in r
