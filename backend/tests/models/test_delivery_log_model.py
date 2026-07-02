"""Tests for the DeliveryLog ORM model and the DeliveryStatus enum.

Tests inspect the model's declarative metadata
(``__table__``, ``__table__.c.*``, ``__table__.indexes``,
``__table__.foreign_keys``) rather than exercising a live
database. Every test is in-process and has no I/O.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import (
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID

from app.database.base import Base
from app.database.mixins import SoftDeleteMixin, TimestampMixin, UUIDMixin
from app.models.delivery_log import DeliveryLog, DeliveryStatus


# ---------------------------------------------------------------------------
# DeliveryStatus enum
# ---------------------------------------------------------------------------


class TestDeliveryStatusEnum:
    def test_is_str_subclass(self) -> None:
        assert issubclass(DeliveryStatus, str)

    def test_is_enum_subclass(self) -> None:
        assert issubclass(DeliveryStatus, enum.Enum)

    def test_pending_member(self) -> None:
        assert DeliveryStatus.PENDING.value == "pending"

    def test_sent_member(self) -> None:
        assert DeliveryStatus.SENT.value == "sent"

    def test_failed_member(self) -> None:
        assert DeliveryStatus.FAILED.value == "failed"

    def test_retried_member(self) -> None:
        assert DeliveryStatus.RETRIED.value == "retried"

    def test_invalid_token_member(self) -> None:
        assert DeliveryStatus.INVALID_TOKEN.value == "invalid_token"

    def test_timeout_member(self) -> None:
        assert DeliveryStatus.TIMEOUT.value == "timeout"

    def test_expired_member(self) -> None:
        assert DeliveryStatus.EXPIRED.value == "expired"

    def test_exactly_seven_members(self) -> None:
        # Guard against accidental additions; the database
        # CHECK constraint and the schema enum are aligned
        # on this set.
        assert {m.name for m in DeliveryStatus} == {
            "PENDING",
            "SENT",
            "FAILED",
            "RETRIED",
            "INVALID_TOKEN",
            "TIMEOUT",
            "EXPIRED",
        }


# ---------------------------------------------------------------------------
# Class structure
# ---------------------------------------------------------------------------


class TestDeliveryLogClassStructure:
    def test_tablename(self) -> None:
        assert DeliveryLog.__tablename__ == "delivery_logs"

    def test_registered_in_base_metadata(self) -> None:
        assert "delivery_logs" in Base.metadata.tables

    def test_inherits_from_base(self) -> None:
        assert issubclass(DeliveryLog, Base)

    def test_inherits_from_uuid_mixin(self) -> None:
        assert issubclass(DeliveryLog, UUIDMixin)

    def test_inherits_from_timestamp_mixin(self) -> None:
        assert issubclass(DeliveryLog, TimestampMixin)

    def test_inherits_from_soft_delete_mixin(self) -> None:
        assert issubclass(DeliveryLog, SoftDeleteMixin)

    def test_all_expected_columns_present(self) -> None:
        # Mixin columns + entity columns = the full set.
        expected = {
            "id",
            "created_at",
            "updated_at",
            "deleted_at",
            "is_deleted",
            "notification_id",
            "device_id",
            "status",
            "retry_count",
            "provider_message_id",
            "provider_name",
            "error_code",
            "error_message",
            "attempted_at",
            "delivered_at",
        }
        assert set(DeliveryLog.__table__.c.keys()) == expected


# ---------------------------------------------------------------------------
# Primary key
# ---------------------------------------------------------------------------


class TestDeliveryLogPrimaryKey:
    def test_id_column_exists(self) -> None:
        assert "id" in DeliveryLog.__table__.c

    def test_id_is_primary_key(self) -> None:
        assert DeliveryLog.__table__.c.id.primary_key is True

    def test_id_is_not_nullable(self) -> None:
        assert DeliveryLog.__table__.c.id.nullable is False

    def test_id_default_is_uuid_factory(self) -> None:
        # SQLAlchemy wraps the default callable in a
        # context-receiver; assert on the closure rather
        # than identity.
        default = DeliveryLog.__table__.c.id.default.arg
        assert callable(default)
        closure_cells = default.__closure__ or ()
        assert any(
            getattr(cell.cell_contents, "__name__", "") == "uuid4"
            for cell in closure_cells
        )


# ---------------------------------------------------------------------------
# notification_id foreign key
# ---------------------------------------------------------------------------


class TestDeliveryLogNotificationIdFK:
    def test_notification_id_column_exists(self) -> None:
        assert "notification_id" in DeliveryLog.__table__.c

    def test_notification_id_type_is_postgres_uuid(self) -> None:
        assert isinstance(DeliveryLog.__table__.c.notification_id.type, PG_UUID)

    def test_notification_id_is_not_nullable(self) -> None:
        assert DeliveryLog.__table__.c.notification_id.nullable is False

    def test_notification_id_has_foreign_key_to_notifications_id(self) -> None:
        fks = list(DeliveryLog.__table__.c.notification_id.foreign_keys)
        assert len(fks) == 1
        assert fks[0].target_fullname == "notifications.id"

    def test_notification_id_foreign_key_ondelete_cascade(self) -> None:
        fks = list(DeliveryLog.__table__.c.notification_id.foreign_keys)
        assert fks[0].ondelete == "CASCADE"

    def test_notification_id_no_relationship_declared(self) -> None:
        # The module spec forbids ``relationship()``.
        assert (
            not hasattr(DeliveryLog, "notification")
            or "notification" not in DeliveryLog.__dict__
        )


# ---------------------------------------------------------------------------
# device_id foreign key
# ---------------------------------------------------------------------------


class TestDeliveryLogDeviceIdFK:
    def test_device_id_column_exists(self) -> None:
        assert "device_id" in DeliveryLog.__table__.c

    def test_device_id_type_is_postgres_uuid(self) -> None:
        assert isinstance(DeliveryLog.__table__.c.device_id.type, PG_UUID)

    def test_device_id_is_not_nullable(self) -> None:
        assert DeliveryLog.__table__.c.device_id.nullable is False

    def test_device_id_has_foreign_key_to_devices_id(self) -> None:
        fks = list(DeliveryLog.__table__.c.device_id.foreign_keys)
        assert len(fks) == 1
        assert fks[0].target_fullname == "devices.id"

    def test_device_id_foreign_key_ondelete_cascade(self) -> None:
        fks = list(DeliveryLog.__table__.c.device_id.foreign_keys)
        assert fks[0].ondelete == "CASCADE"

    def test_device_id_no_relationship_declared(self) -> None:
        assert (
            not hasattr(DeliveryLog, "device")
            or "device" not in DeliveryLog.__dict__
        )


# ---------------------------------------------------------------------------
# status column
# ---------------------------------------------------------------------------


class TestDeliveryLogStatus:
    def test_status_column_exists(self) -> None:
        assert "status" in DeliveryLog.__table__.c

    def test_status_type_is_sqlalchemy_enum(self) -> None:
        assert isinstance(DeliveryLog.__table__.c.status.type, SAEnum)

    def test_status_enum_class_is_delivery_status(self) -> None:
        assert DeliveryLog.__table__.c.status.type.enum_class is DeliveryStatus

    def test_status_is_not_nullable(self) -> None:
        assert DeliveryLog.__table__.c.status.nullable is False

    def test_status_default_is_pending(self) -> None:
        # New rows start in PENDING; the worker (a future
        # module) drives the rest of the lifecycle.
        assert (
            DeliveryLog.__table__.c.status.default.arg
            is DeliveryStatus.PENDING
        )

    def test_status_stored_as_varchar_not_native(self) -> None:
        # ``native_enum=False`` keeps the schema migration
        # a simple ``DROP CONSTRAINT / ADD CONSTRAINT``
        # instead of ``ALTER TYPE``.
        assert DeliveryLog.__table__.c.status.type.native_enum is False
        assert DeliveryLog.__table__.c.status.type.length == 20

    def test_status_validates_strings(self) -> None:
        col = DeliveryLog.__table__.c.status.type
        assert col.create_constraint is False
        assert col.values_callable is not None


# ---------------------------------------------------------------------------
# retry_count column
# ---------------------------------------------------------------------------


class TestDeliveryLogRetryCount:
    def test_retry_count_column_exists(self) -> None:
        assert "retry_count" in DeliveryLog.__table__.c

    def test_retry_count_type_is_integer(self) -> None:
        assert isinstance(DeliveryLog.__table__.c.retry_count.type, Integer)

    def test_retry_count_is_not_nullable(self) -> None:
        assert DeliveryLog.__table__.c.retry_count.nullable is False

    def test_retry_count_default_is_zero(self) -> None:
        # ``0`` is the first attempt; subsequent attempts
        # create new rows (one per attempt) with their own
        # ``retry_count``.
        assert DeliveryLog.__table__.c.retry_count.default.arg == 0


# ---------------------------------------------------------------------------
# provider_message_id column
# ---------------------------------------------------------------------------


class TestDeliveryLogProviderMessageId:
    def test_provider_message_id_column_exists(self) -> None:
        assert "provider_message_id" in DeliveryLog.__table__.c

    def test_provider_message_id_type_is_text(self) -> None:
        assert isinstance(
            DeliveryLog.__table__.c.provider_message_id.type, Text
        )

    def test_provider_message_id_is_nullable(self) -> None:
        assert DeliveryLog.__table__.c.provider_message_id.nullable is True

    def test_provider_message_id_default_is_none(self) -> None:
        assert DeliveryLog.__table__.c.provider_message_id.default is None


# ---------------------------------------------------------------------------
# provider_name column
# ---------------------------------------------------------------------------


class TestDeliveryLogProviderName:
    def test_provider_name_column_exists(self) -> None:
        assert "provider_name" in DeliveryLog.__table__.c

    def test_provider_name_type_is_varchar_50(self) -> None:
        col = DeliveryLog.__table__.c.provider_name
        assert isinstance(col.type, String)
        assert col.type.length == 50

    def test_provider_name_is_nullable(self) -> None:
        assert DeliveryLog.__table__.c.provider_name.nullable is True

    def test_provider_name_default_is_none(self) -> None:
        assert DeliveryLog.__table__.c.provider_name.default is None


# ---------------------------------------------------------------------------
# error_code column
# ---------------------------------------------------------------------------


class TestDeliveryLogErrorCode:
    def test_error_code_column_exists(self) -> None:
        assert "error_code" in DeliveryLog.__table__.c

    def test_error_code_type_is_varchar_100(self) -> None:
        col = DeliveryLog.__table__.c.error_code
        assert isinstance(col.type, String)
        assert col.type.length == 100

    def test_error_code_is_nullable(self) -> None:
        assert DeliveryLog.__table__.c.error_code.nullable is True

    def test_error_code_default_is_none(self) -> None:
        assert DeliveryLog.__table__.c.error_code.default is None


# ---------------------------------------------------------------------------
# error_message column
# ---------------------------------------------------------------------------


class TestDeliveryLogErrorMessage:
    def test_error_message_column_exists(self) -> None:
        assert "error_message" in DeliveryLog.__table__.c

    def test_error_message_type_is_text(self) -> None:
        assert isinstance(DeliveryLog.__table__.c.error_message.type, Text)

    def test_error_message_is_nullable(self) -> None:
        assert DeliveryLog.__table__.c.error_message.nullable is True

    def test_error_message_default_is_none(self) -> None:
        assert DeliveryLog.__table__.c.error_message.default is None


# ---------------------------------------------------------------------------
# attempted_at column
# ---------------------------------------------------------------------------


class TestDeliveryLogAttemptedAt:
    def test_attempted_at_column_exists(self) -> None:
        assert "attempted_at" in DeliveryLog.__table__.c

    def test_attempted_at_type_is_timestamptz(self) -> None:
        col = DeliveryLog.__table__.c.attempted_at
        assert isinstance(col.type, DateTime)
        assert col.type.timezone is True

    def test_attempted_at_is_nullable(self) -> None:
        assert DeliveryLog.__table__.c.attempted_at.nullable is True

    def test_attempted_at_default_is_none(self) -> None:
        assert DeliveryLog.__table__.c.attempted_at.default is None


# ---------------------------------------------------------------------------
# delivered_at column
# ---------------------------------------------------------------------------


class TestDeliveryLogDeliveredAt:
    def test_delivered_at_column_exists(self) -> None:
        assert "delivered_at" in DeliveryLog.__table__.c

    def test_delivered_at_type_is_timestamptz(self) -> None:
        col = DeliveryLog.__table__.c.delivered_at
        assert isinstance(col.type, DateTime)
        assert col.type.timezone is True

    def test_delivered_at_is_nullable(self) -> None:
        assert DeliveryLog.__table__.c.delivered_at.nullable is True

    def test_delivered_at_default_is_none(self) -> None:
        assert DeliveryLog.__table__.c.delivered_at.default is None


# ---------------------------------------------------------------------------
# Mixin-inherited columns
# ---------------------------------------------------------------------------


class TestDeliveryLogTimestamps:
    def test_created_at_column_exists(self) -> None:
        assert "created_at" in DeliveryLog.__table__.c

    def test_updated_at_column_exists(self) -> None:
        assert "updated_at" in DeliveryLog.__table__.c

    def test_created_at_is_not_nullable(self) -> None:
        assert DeliveryLog.__table__.c.created_at.nullable is False

    def test_updated_at_is_not_nullable(self) -> None:
        assert DeliveryLog.__table__.c.updated_at.nullable is False


class TestDeliveryLogSoftDelete:
    def test_deleted_at_column_exists(self) -> None:
        assert "deleted_at" in DeliveryLog.__table__.c

    def test_is_deleted_column_exists(self) -> None:
        assert "is_deleted" in DeliveryLog.__table__.c

    def test_deleted_at_is_nullable(self) -> None:
        assert DeliveryLog.__table__.c.deleted_at.nullable is True

    def test_is_deleted_is_not_nullable(self) -> None:
        assert DeliveryLog.__table__.c.is_deleted.nullable is False

    def test_is_deleted_default_is_false(self) -> None:
        assert DeliveryLog.__table__.c.is_deleted.default.arg is False


# ---------------------------------------------------------------------------
# Indexes (declared via __table_args__)
# ---------------------------------------------------------------------------


class TestDeliveryLogIndexes:
    @staticmethod
    def _has_index(name: str) -> bool:
        return any(
            idx.name == name for idx in DeliveryLog.__table__.indexes
        )

    def test_notification_id_index_exists(self) -> None:
        assert self._has_index("ix_delivery_logs_notification_id")

    def test_device_id_index_exists(self) -> None:
        assert self._has_index("ix_delivery_logs_device_id")

    def test_status_index_exists(self) -> None:
        assert self._has_index("ix_delivery_logs_status")

    def test_retry_count_index_exists(self) -> None:
        assert self._has_index("ix_delivery_logs_retry_count")

    def test_attempted_at_index_exists(self) -> None:
        assert self._has_index("ix_delivery_logs_attempted_at")

    def test_created_at_index_exists(self) -> None:
        assert self._has_index("ix_delivery_logs_created_at")

    def test_exactly_six_indexes(self) -> None:
        # The six explicit indexes named in the design doc.
        named = {idx.name for idx in DeliveryLog.__table__.indexes}
        assert named == {
            "ix_delivery_logs_notification_id",
            "ix_delivery_logs_device_id",
            "ix_delivery_logs_status",
            "ix_delivery_logs_retry_count",
            "ix_delivery_logs_attempted_at",
            "ix_delivery_logs_created_at",
        }

    def test_notification_id_index_columns(self) -> None:
        idx = next(
            i for i in DeliveryLog.__table__.indexes
            if i.name == "ix_delivery_logs_notification_id"
        )
        assert [c.name for c in idx.columns] == ["notification_id"]


# ---------------------------------------------------------------------------
# Python-level instantiation (no DB)
# ---------------------------------------------------------------------------


class TestDeliveryLogInstantiation:
    def test_can_instantiate_with_minimum_fields(self) -> None:
        d = DeliveryLog(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
        )
        assert d.notification_id is not None
        assert d.device_id is not None

    def test_can_set_all_optional_fields(self) -> None:
        now = datetime.now(timezone.utc)
        d = DeliveryLog(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            status=DeliveryStatus.SENT,
            retry_count=2,
            provider_message_id="msg-123",
            provider_name="FCM",
            error_code=None,
            error_message=None,
            attempted_at=now,
            delivered_at=now,
        )
        assert d.status is DeliveryStatus.SENT
        assert d.retry_count == 2
        assert d.provider_message_id == "msg-123"
        assert d.provider_name == "FCM"
        assert d.attempted_at == now
        assert d.delivered_at == now

    def test_repr_contains_class_name(self) -> None:
        d = DeliveryLog(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
        )
        r = repr(d)
        assert isinstance(r, str)
        assert "DeliveryLog" in r
