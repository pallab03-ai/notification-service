"""Tests for the Notification ORM model and the related enums.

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
from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID

from app.database.base import Base
from app.database.mixins import SoftDeleteMixin, TimestampMixin, UUIDMixin
from app.models.notification import (
    Notification,
    NotificationStatus,
    NotificationType,
    Priority,
)


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class TestNotificationTypeEnum:
    def test_is_str_subclass(self) -> None:
        assert issubclass(NotificationType, str)

    def test_is_enum_subclass(self) -> None:
        assert issubclass(NotificationType, enum.Enum)

    def test_marketing_member(self) -> None:
        assert NotificationType.MARKETING.value == "marketing"

    def test_transactional_member(self) -> None:
        assert NotificationType.TRANSACTIONAL.value == "transactional"

    def test_system_member(self) -> None:
        assert NotificationType.SYSTEM.value == "system"

    def test_custom_member(self) -> None:
        assert NotificationType.CUSTOM.value == "custom"

    def test_exactly_four_members(self) -> None:
        # Guard against accidental additions; the database
        # CHECK constraint and the schema enum are aligned on
        # this set.
        assert {m.name for m in NotificationType} == {
            "MARKETING",
            "TRANSACTIONAL",
            "SYSTEM",
            "CUSTOM",
        }

    def test_value_is_lowercase(self) -> None:
        for member in NotificationType:
            assert member.value == member.value.lower()


class TestPriorityEnum:
    def test_is_str_subclass(self) -> None:
        assert issubclass(Priority, str)

    def test_is_enum_subclass(self) -> None:
        assert issubclass(Priority, enum.Enum)

    def test_low_member(self) -> None:
        assert Priority.LOW.value == "low"

    def test_normal_member(self) -> None:
        assert Priority.NORMAL.value == "normal"

    def test_high_member(self) -> None:
        assert Priority.HIGH.value == "high"

    def test_critical_member(self) -> None:
        assert Priority.CRITICAL.value == "critical"

    def test_exactly_four_members(self) -> None:
        assert {m.name for m in Priority} == {"LOW", "NORMAL", "HIGH", "CRITICAL"}

    def test_value_is_lowercase(self) -> None:
        for member in Priority:
            assert member.value == member.value.lower()


class TestNotificationStatusEnum:
    def test_is_str_subclass(self) -> None:
        assert issubclass(NotificationStatus, str)

    def test_is_enum_subclass(self) -> None:
        assert issubclass(NotificationStatus, enum.Enum)

    def test_pending_member(self) -> None:
        assert NotificationStatus.PENDING.value == "pending"

    def test_queued_member(self) -> None:
        assert NotificationStatus.QUEUED.value == "queued"

    def test_processing_member(self) -> None:
        assert NotificationStatus.PROCESSING.value == "processing"

    def test_completed_member(self) -> None:
        assert NotificationStatus.COMPLETED.value == "completed"

    def test_failed_member(self) -> None:
        assert NotificationStatus.FAILED.value == "failed"

    def test_cancelled_member(self) -> None:
        assert NotificationStatus.CANCELLED.value == "cancelled"

    def test_exactly_six_members(self) -> None:
        assert {m.name for m in NotificationStatus} == {
            "PENDING",
            "QUEUED",
            "PROCESSING",
            "COMPLETED",
            "FAILED",
            "CANCELLED",
        }

    def test_value_is_lowercase(self) -> None:
        for member in NotificationStatus:
            assert member.value == member.value.lower()


# ---------------------------------------------------------------------------
# Class structure
# ---------------------------------------------------------------------------


class TestNotificationClassStructure:
    def test_tablename(self) -> None:
        assert Notification.__tablename__ == "notifications"

    def test_registered_in_base_metadata(self) -> None:
        assert "notifications" in Base.metadata.tables

    def test_inherits_from_base(self) -> None:
        assert issubclass(Notification, Base)

    def test_inherits_from_uuid_mixin(self) -> None:
        assert issubclass(Notification, UUIDMixin)

    def test_inherits_from_timestamp_mixin(self) -> None:
        assert issubclass(Notification, TimestampMixin)

    def test_inherits_from_soft_delete_mixin(self) -> None:
        assert issubclass(Notification, SoftDeleteMixin)

    def test_all_expected_columns_present(self) -> None:
        # Mixin columns + entity columns = the full set.
        expected = {
            "id",
            "created_at",
            "updated_at",
            "deleted_at",
            "is_deleted",
            "user_id",
            "title",
            "body",
            "data_payload",
            "notification_type",
            "priority",
            "status",
            "scheduled_at",
            "expires_at",
        }
        assert set(Notification.__table__.c.keys()) == expected


# ---------------------------------------------------------------------------
# Primary key
# ---------------------------------------------------------------------------


class TestNotificationPrimaryKey:
    def test_id_column_exists(self) -> None:
        assert "id" in Notification.__table__.c

    def test_id_is_primary_key(self) -> None:
        assert Notification.__table__.c.id.primary_key is True

    def test_id_is_not_nullable(self) -> None:
        assert Notification.__table__.c.id.nullable is False

    def test_id_default_is_uuid_factory(self) -> None:
        # SQLAlchemy wraps the default callable in a
        # context-receiver; assert on the closure rather
        # than identity.
        default = Notification.__table__.c.id.default.arg
        assert callable(default)
        closure_cells = default.__closure__ or ()
        assert any(
            getattr(cell.cell_contents, "__name__", "") == "uuid4"
            for cell in closure_cells
        )


# ---------------------------------------------------------------------------
# user_id foreign key
# ---------------------------------------------------------------------------


class TestNotificationUserIdFK:
    def test_user_id_column_exists(self) -> None:
        assert "user_id" in Notification.__table__.c

    def test_user_id_type_is_postgres_uuid(self) -> None:
        assert isinstance(Notification.__table__.c.user_id.type, PG_UUID)

    def test_user_id_is_not_nullable(self) -> None:
        assert Notification.__table__.c.user_id.nullable is False

    def test_user_id_has_foreign_key_to_users_id(self) -> None:
        fks = list(Notification.__table__.c.user_id.foreign_keys)
        assert len(fks) == 1
        assert fks[0].target_fullname == "users.id"

    def test_user_id_foreign_key_ondelete_cascade(self) -> None:
        fks = list(Notification.__table__.c.user_id.foreign_keys)
        assert fks[0].ondelete == "CASCADE"

    def test_user_id_no_relationship_declared(self) -> None:
        # The module spec forbids ``relationship()``.
        assert not hasattr(Notification, "user") or "user" not in Notification.__dict__


# ---------------------------------------------------------------------------
# title column
# ---------------------------------------------------------------------------


class TestNotificationTitle:
    def test_title_column_exists(self) -> None:
        assert "title" in Notification.__table__.c

    def test_title_type_is_varchar_255(self) -> None:
        col = Notification.__table__.c.title
        assert isinstance(col.type, String)
        assert col.type.length == 255

    def test_title_is_not_nullable(self) -> None:
        assert Notification.__table__.c.title.nullable is False

    def test_title_has_no_default(self) -> None:
        assert Notification.__table__.c.title.default is None


# ---------------------------------------------------------------------------
# body column
# ---------------------------------------------------------------------------


class TestNotificationBody:
    def test_body_column_exists(self) -> None:
        assert "body" in Notification.__table__.c

    def test_body_type_is_text(self) -> None:
        assert isinstance(Notification.__table__.c.body.type, Text)

    def test_body_is_not_nullable(self) -> None:
        assert Notification.__table__.c.body.nullable is False

    def test_body_has_no_default(self) -> None:
        assert Notification.__table__.c.body.default is None


# ---------------------------------------------------------------------------
# data_payload column
# ---------------------------------------------------------------------------


class TestNotificationDataPayload:
    def test_data_payload_column_exists(self) -> None:
        assert "data_payload" in Notification.__table__.c

    def test_data_payload_type_is_jsonb(self) -> None:
        assert isinstance(Notification.__table__.c.data_payload.type, JSONB)

    def test_data_payload_is_nullable(self) -> None:
        assert Notification.__table__.c.data_payload.nullable is True

    def test_data_payload_default_is_empty_dict(self) -> None:
        # SQLAlchemy wraps ``default=dict`` in a
        # context-receiver; the underlying callable closes
        # over the ``dict`` type.
        default = Notification.__table__.c.data_payload.default
        assert callable(default.arg)
        closure_cells = default.arg.__closure__ or ()
        assert any(cell.cell_contents is dict for cell in closure_cells)


# ---------------------------------------------------------------------------
# notification_type column
# ---------------------------------------------------------------------------


class TestNotificationTypeColumn:
    def test_notification_type_column_exists(self) -> None:
        assert "notification_type" in Notification.__table__.c

    def test_notification_type_type_is_sqlalchemy_enum(self) -> None:
        assert isinstance(Notification.__table__.c.notification_type.type, SAEnum)

    def test_notification_type_enum_class_is_notification_type(self) -> None:
        assert Notification.__table__.c.notification_type.type.enum_class is NotificationType

    def test_notification_type_is_not_nullable(self) -> None:
        assert Notification.__table__.c.notification_type.nullable is False

    def test_notification_type_stored_as_varchar_not_native(self) -> None:
        # ``native_enum=False`` keeps the schema migration a
        # simple ``DROP CONSTRAINT / ADD CONSTRAINT`` instead
        # of ``ALTER TYPE``.
        assert Notification.__table__.c.notification_type.type.native_enum is False
        assert Notification.__table__.c.notification_type.type.length == 20

    def test_notification_type_validates_strings(self) -> None:
        col = Notification.__table__.c.notification_type.type
        assert col.create_constraint is False
        assert col.values_callable is not None

    def test_notification_type_has_no_default(self) -> None:
        assert Notification.__table__.c.notification_type.default is None


# ---------------------------------------------------------------------------
# priority column
# ---------------------------------------------------------------------------


class TestNotificationPriorityColumn:
    def test_priority_column_exists(self) -> None:
        assert "priority" in Notification.__table__.c

    def test_priority_type_is_sqlalchemy_enum(self) -> None:
        assert isinstance(Notification.__table__.c.priority.type, SAEnum)

    def test_priority_enum_class_is_priority(self) -> None:
        assert Notification.__table__.c.priority.type.enum_class is Priority

    def test_priority_is_not_nullable(self) -> None:
        assert Notification.__table__.c.priority.nullable is False

    def test_priority_has_no_default(self) -> None:
        # Clients must specify the priority on creation.
        assert Notification.__table__.c.priority.default is None

    def test_priority_stored_as_varchar_not_native(self) -> None:
        assert Notification.__table__.c.priority.type.native_enum is False
        assert Notification.__table__.c.priority.type.length == 20

    def test_priority_validates_strings(self) -> None:
        col = Notification.__table__.c.priority.type
        assert col.create_constraint is False
        assert col.values_callable is not None


# ---------------------------------------------------------------------------
# status column
# ---------------------------------------------------------------------------


class TestNotificationStatusColumn:
    def test_status_column_exists(self) -> None:
        assert "status" in Notification.__table__.c

    def test_status_type_is_sqlalchemy_enum(self) -> None:
        assert isinstance(Notification.__table__.c.status.type, SAEnum)

    def test_status_enum_class_is_notification_status(self) -> None:
        assert Notification.__table__.c.status.type.enum_class is NotificationStatus

    def test_status_is_not_nullable(self) -> None:
        assert Notification.__table__.c.status.nullable is False

    def test_status_default_is_pending(self) -> None:
        # New rows start in PENDING; the worker (a future
        # module) drives the rest of the lifecycle.
        assert Notification.__table__.c.status.default.arg is NotificationStatus.PENDING

    def test_status_stored_as_varchar_not_native(self) -> None:
        assert Notification.__table__.c.status.type.native_enum is False
        assert Notification.__table__.c.status.type.length == 20

    def test_status_validates_strings(self) -> None:
        col = Notification.__table__.c.status.type
        assert col.create_constraint is False
        assert col.values_callable is not None


# ---------------------------------------------------------------------------
# scheduled_at column
# ---------------------------------------------------------------------------


class TestNotificationScheduledAt:
    def test_scheduled_at_column_exists(self) -> None:
        assert "scheduled_at" in Notification.__table__.c

    def test_scheduled_at_type_is_timestamptz(self) -> None:
        col = Notification.__table__.c.scheduled_at
        assert isinstance(col.type, DateTime)
        assert col.type.timezone is True

    def test_scheduled_at_is_nullable(self) -> None:
        assert Notification.__table__.c.scheduled_at.nullable is True

    def test_scheduled_at_default_is_none(self) -> None:
        assert Notification.__table__.c.scheduled_at.default is None


# ---------------------------------------------------------------------------
# expires_at column
# ---------------------------------------------------------------------------


class TestNotificationExpiresAt:
    def test_expires_at_column_exists(self) -> None:
        assert "expires_at" in Notification.__table__.c

    def test_expires_at_type_is_timestamptz(self) -> None:
        col = Notification.__table__.c.expires_at
        assert isinstance(col.type, DateTime)
        assert col.type.timezone is True

    def test_expires_at_is_nullable(self) -> None:
        assert Notification.__table__.c.expires_at.nullable is True

    def test_expires_at_default_is_none(self) -> None:
        assert Notification.__table__.c.expires_at.default is None


# ---------------------------------------------------------------------------
# Mixin-inherited columns
# ---------------------------------------------------------------------------


class TestNotificationTimestamps:
    def test_created_at_column_exists(self) -> None:
        assert "created_at" in Notification.__table__.c

    def test_updated_at_column_exists(self) -> None:
        assert "updated_at" in Notification.__table__.c

    def test_created_at_is_not_nullable(self) -> None:
        assert Notification.__table__.c.created_at.nullable is False

    def test_updated_at_is_not_nullable(self) -> None:
        assert Notification.__table__.c.updated_at.nullable is False


class TestNotificationSoftDelete:
    def test_deleted_at_column_exists(self) -> None:
        assert "deleted_at" in Notification.__table__.c

    def test_is_deleted_column_exists(self) -> None:
        assert "is_deleted" in Notification.__table__.c

    def test_deleted_at_is_nullable(self) -> None:
        assert Notification.__table__.c.deleted_at.nullable is True

    def test_is_deleted_is_not_nullable(self) -> None:
        assert Notification.__table__.c.is_deleted.nullable is False

    def test_is_deleted_default_is_false(self) -> None:
        assert Notification.__table__.c.is_deleted.default.arg is False


# ---------------------------------------------------------------------------
# Indexes (declared via __table_args__)
# ---------------------------------------------------------------------------


class TestNotificationIndexes:
    @staticmethod
    def _has_index(name: str) -> bool:
        return any(idx.name == name for idx in Notification.__table__.indexes)

    def test_user_id_index_exists(self) -> None:
        assert self._has_index("ix_notifications_user_id")

    def test_status_index_exists(self) -> None:
        assert self._has_index("ix_notifications_status")

    def test_priority_index_exists(self) -> None:
        assert self._has_index("ix_notifications_priority")

    def test_scheduled_at_index_exists(self) -> None:
        assert self._has_index("ix_notifications_scheduled_at")

    def test_created_at_index_exists(self) -> None:
        assert self._has_index("ix_notifications_created_at")

    def test_exactly_five_indexes(self) -> None:
        # The five explicit indexes named in the design doc.
        named = {idx.name for idx in Notification.__table__.indexes}
        assert named == {
            "ix_notifications_user_id",
            "ix_notifications_status",
            "ix_notifications_priority",
            "ix_notifications_scheduled_at",
            "ix_notifications_created_at",
        }

    def test_user_id_index_columns(self) -> None:
        idx = next(
            i for i in Notification.__table__.indexes
            if i.name == "ix_notifications_user_id"
        )
        assert [c.name for c in idx.columns] == ["user_id"]


# ---------------------------------------------------------------------------
# Python-level instantiation (no DB)
# ---------------------------------------------------------------------------


class TestNotificationInstantiation:
    def test_can_instantiate_with_minimum_fields(self) -> None:
        n = Notification(
            user_id=uuid.uuid4(),
            title="Hello",
            body="World",
            notification_type=NotificationType.TRANSACTIONAL,
            priority=Priority.NORMAL,
        )
        assert n.title == "Hello"
        assert n.body == "World"
        assert n.notification_type is NotificationType.TRANSACTIONAL
        assert n.priority is Priority.NORMAL

    def test_can_set_all_optional_fields(self) -> None:
        now = datetime.now(timezone.utc)
        n = Notification(
            user_id=uuid.uuid4(),
            title="Hello",
            body="World",
            data_payload={"k": "v"},
            notification_type=NotificationType.MARKETING,
            priority=Priority.HIGH,
            scheduled_at=now,
            expires_at=now,
        )
        assert n.data_payload == {"k": "v"}
        assert n.scheduled_at == now
        assert n.expires_at == now

    def test_data_payload_defaults_to_empty_dict_via_column(self) -> None:
        # The column default is a callable returning ``{}``.
        # The Python instance has no value until flushed, so
        # we don't assert on the instance attribute here —
        # the column-default test pins the schema contract.
        n = Notification(
            user_id=uuid.uuid4(),
            title="t",
            body="b",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.LOW,
        )
        assert getattr(n, "data_payload", None) is None

    def test_repr_contains_class_name(self) -> None:
        n = Notification(
            user_id=uuid.uuid4(),
            title="t",
            body="b",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.LOW,
        )
        r = repr(n)
        assert isinstance(r, str)
        assert "Notification" in r
