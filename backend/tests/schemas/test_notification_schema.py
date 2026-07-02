"""Tests for the Notification Pydantic schemas.

Exercises every field-by-field rule the spec called out:
title length, body length, priority enum, status enum, payload
type, and the ``extra="forbid"`` contract on every input
schema.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

import pytest
from pydantic import ValidationError

from app.models.notification import (
    Notification,
    NotificationStatus,
    NotificationType,
    Priority,
)
from app.schemas.notification import (
    NotificationCreate,
    NotificationInDB,
    NotificationRead,
    NotificationStatusUpdate,
    NotificationUpdate,
)


# ---------------------------------------------------------------------------
# Shared factory
# ---------------------------------------------------------------------------


def _make_notification(
    *,
    id: uuid.UUID | None = None,  # noqa: A002
    user_id: uuid.UUID | None = None,
    title: str = "Hello",
    body: str = "World",
    data_payload: dict[str, Any] | None = {"k": "v"},
    notification_type: NotificationType = NotificationType.TRANSACTIONAL,
    priority: Priority = Priority.NORMAL,
    status: NotificationStatus = NotificationStatus.PENDING,
    scheduled_at: datetime | None = None,
    expires_at: datetime | None = None,
    is_deleted: bool = False,
) -> Notification:
    """Build a populated ``Notification`` instance for schema tests.

    All defaults are populated so that ``NotificationRead``
    (which requires every field) can validate the instance
    without a database flush.
    """
    now = datetime.now(timezone.utc)
    return Notification(
        id=id or uuid.uuid4(),
        user_id=user_id or uuid.uuid4(),
        title=title,
        body=body,
        data_payload=data_payload,
        notification_type=notification_type,
        priority=priority,
        status=status,
        scheduled_at=scheduled_at,
        expires_at=expires_at,
        is_deleted=is_deleted,
        created_at=now,
        updated_at=now,
    )


# ---------------------------------------------------------------------------
# NotificationCreate
# ---------------------------------------------------------------------------


class TestNotificationCreate:
    def test_accepts_valid_input(self) -> None:
        u = NotificationCreate(
            user_id=uuid.uuid4(),
            title="Hello",
            body="World",
            notification_type=NotificationType.TRANSACTIONAL,
            priority=Priority.NORMAL,
        )
        assert u.title == "Hello"
        assert u.body == "World"
        assert u.notification_type is NotificationType.TRANSACTIONAL
        assert u.priority is Priority.NORMAL

    def test_data_payload_defaults_to_empty_dict(self) -> None:
        u = NotificationCreate(
            user_id=uuid.uuid4(),
            title="t",
            body="b",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.LOW,
        )
        assert u.data_payload == {}

    def test_data_payload_accepts_dict(self) -> None:
        u = NotificationCreate(
            user_id=uuid.uuid4(),
            title="t",
            body="b",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.LOW,
            data_payload={"screen": "orders", "order_id": "12345"},
        )
        assert u.data_payload == {"screen": "orders", "order_id": "12345"}

    def test_data_payload_can_be_none(self) -> None:
        u = NotificationCreate(
            user_id=uuid.uuid4(),
            title="t",
            body="b",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.LOW,
            data_payload=None,
        )
        assert u.data_payload is None

    def test_user_id_is_required(self) -> None:
        with pytest.raises(ValidationError):
            NotificationCreate(  # type: ignore[call-arg]
                title="t",
                body="b",
                notification_type=NotificationType.SYSTEM,
                priority=Priority.LOW,
            )

    def test_title_is_required(self) -> None:
        with pytest.raises(ValidationError):
            NotificationCreate(  # type: ignore[call-arg]
                user_id=uuid.uuid4(),
                body="b",
                notification_type=NotificationType.SYSTEM,
                priority=Priority.LOW,
            )

    def test_body_is_required(self) -> None:
        with pytest.raises(ValidationError):
            NotificationCreate(  # type: ignore[call-arg]
                user_id=uuid.uuid4(),
                title="t",
                notification_type=NotificationType.SYSTEM,
                priority=Priority.LOW,
            )

    def test_notification_type_is_required(self) -> None:
        with pytest.raises(ValidationError):
            NotificationCreate(  # type: ignore[call-arg]
                user_id=uuid.uuid4(),
                title="t",
                body="b",
                priority=Priority.LOW,
            )

    def test_priority_is_required(self) -> None:
        with pytest.raises(ValidationError):
            NotificationCreate(  # type: ignore[call-arg]
                user_id=uuid.uuid4(),
                title="t",
                body="b",
                notification_type=NotificationType.SYSTEM,
            )

    def test_rejects_empty_title(self) -> None:
        with pytest.raises(ValidationError):
            NotificationCreate(
                user_id=uuid.uuid4(),
                title="",
                body="b",
                notification_type=NotificationType.SYSTEM,
                priority=Priority.LOW,
            )

    def test_rejects_overlong_title(self) -> None:
        with pytest.raises(ValidationError):
            NotificationCreate(
                user_id=uuid.uuid4(),
                title="x" * 256,
                body="b",
                notification_type=NotificationType.SYSTEM,
                priority=Priority.LOW,
            )

    def test_accepts_max_length_title(self) -> None:
        u = NotificationCreate(
            user_id=uuid.uuid4(),
            title="x" * 255,
            body="b",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.LOW,
        )
        assert len(u.title) == 255

    def test_rejects_empty_body(self) -> None:
        with pytest.raises(ValidationError):
            NotificationCreate(
                user_id=uuid.uuid4(),
                title="t",
                body="",
                notification_type=NotificationType.SYSTEM,
                priority=Priority.LOW,
            )

    def test_rejects_overlong_body(self) -> None:
        with pytest.raises(ValidationError):
            NotificationCreate(
                user_id=uuid.uuid4(),
                title="t",
                body="x" * 4097,
                notification_type=NotificationType.SYSTEM,
                priority=Priority.LOW,
            )

    def test_accepts_max_length_body(self) -> None:
        u = NotificationCreate(
            user_id=uuid.uuid4(),
            title="t",
            body="x" * 4096,
            notification_type=NotificationType.SYSTEM,
            priority=Priority.LOW,
        )
        assert len(u.body) == 4096

    def test_accepts_enum_member(self) -> None:
        u = NotificationCreate(
            user_id=uuid.uuid4(),
            title="t",
            body="b",
            notification_type=NotificationType.MARKETING,
            priority=Priority.CRITICAL,
        )
        assert u.notification_type is NotificationType.MARKETING
        assert u.priority is Priority.CRITICAL

    def test_accepts_enum_string_value(self) -> None:
        # Pydantic v2 coerces enum strings transparently.
        u = NotificationCreate(
            user_id=uuid.uuid4(),
            title="t",
            body="b",
            notification_type="custom",  # type: ignore[arg-type]
            priority="high",  # type: ignore[arg-type]
        )
        assert u.notification_type is NotificationType.CUSTOM
        assert u.priority is Priority.HIGH

    def test_rejects_invalid_type(self) -> None:
        with pytest.raises(ValidationError):
            NotificationCreate(
                user_id=uuid.uuid4(),
                title="t",
                body="b",
                notification_type="advert",  # type: ignore[arg-type]
                priority=Priority.LOW,
            )

    def test_rejects_invalid_priority(self) -> None:
        with pytest.raises(ValidationError):
            NotificationCreate(
                user_id=uuid.uuid4(),
                title="t",
                body="b",
                notification_type=NotificationType.SYSTEM,
                priority="urgent",  # type: ignore[arg-type]
            )

    def test_scheduled_at_can_be_set(self) -> None:
        when = datetime.now(timezone.utc)
        u = NotificationCreate(
            user_id=uuid.uuid4(),
            title="t",
            body="b",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.LOW,
            scheduled_at=when,
        )
        assert u.scheduled_at == when

    def test_expires_at_can_be_set(self) -> None:
        when = datetime.now(timezone.utc)
        u = NotificationCreate(
            user_id=uuid.uuid4(),
            title="t",
            body="b",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.LOW,
            expires_at=when,
        )
        assert u.expires_at == when

    def test_scheduled_at_defaults_to_none(self) -> None:
        u = NotificationCreate(
            user_id=uuid.uuid4(),
            title="t",
            body="b",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.LOW,
        )
        assert u.scheduled_at is None

    def test_expires_at_defaults_to_none(self) -> None:
        u = NotificationCreate(
            user_id=uuid.uuid4(),
            title="t",
            body="b",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.LOW,
        )
        assert u.expires_at is None

    def test_does_not_carry_id(self) -> None:
        with pytest.raises(ValidationError):
            NotificationCreate(  # type: ignore[call-arg]
                id=uuid.uuid4(),
                user_id=uuid.uuid4(),
                title="t",
                body="b",
                notification_type=NotificationType.SYSTEM,
                priority=Priority.LOW,
            )

    def test_does_not_carry_status(self) -> None:
        # ``status`` is server-managed.
        with pytest.raises(ValidationError):
            NotificationCreate(  # type: ignore[call-arg]
                user_id=uuid.uuid4(),
                title="t",
                body="b",
                notification_type=NotificationType.SYSTEM,
                priority=Priority.LOW,
                status=NotificationStatus.PENDING,
            )

    def test_strips_whitespace(self) -> None:
        u = NotificationCreate(
            user_id=uuid.uuid4(),
            title="  Hello  ",
            body="  World  ",
            notification_type=NotificationType.SYSTEM,
            priority=Priority.LOW,
        )
        assert u.title == "Hello"
        assert u.body == "World"


# ---------------------------------------------------------------------------
# NotificationRead
# ---------------------------------------------------------------------------


class TestNotificationRead:
    def test_built_from_notification(self) -> None:
        n = _make_notification(
            title="t",
            body="b",
            notification_type=NotificationType.MARKETING,
            priority=Priority.CRITICAL,
        )
        r = NotificationRead.model_validate(n)
        assert r.title == "t"
        assert r.body == "b"
        assert r.notification_type is NotificationType.MARKETING
        assert r.priority is Priority.CRITICAL
        assert r.status is NotificationStatus.PENDING

    def test_does_not_expose_soft_delete_columns(self) -> None:
        n = _make_notification(is_deleted=True)
        r = NotificationRead.model_validate(n)
        assert not hasattr(r, "is_deleted")
        assert not hasattr(r, "deleted_at")
        assert "is_deleted" not in r.model_dump()
        assert "deleted_at" not in r.model_dump_json()

    def test_serializes_to_dict(self) -> None:
        r = NotificationRead.model_validate(_make_notification())
        d = r.model_dump()
        assert d["title"] == "Hello"
        assert d["status"] == NotificationStatus.PENDING
        assert "is_deleted" not in d

    def test_serializes_to_json(self) -> None:
        r = NotificationRead.model_validate(_make_notification())
        j = r.model_dump_json()
        assert "Hello" in j
        assert "is_deleted" not in j
        # The lowercase enum value is what the JSON dump
        # contains, not the qualified ``NotificationStatus.``
        # repr.
        assert "pending" in j

    def test_includes_scheduled_at(self) -> None:
        when = datetime.now(timezone.utc)
        r = NotificationRead.model_validate(_make_notification(scheduled_at=when))
        assert r.scheduled_at == when

    def test_scheduled_at_can_be_none(self) -> None:
        r = NotificationRead.model_validate(_make_notification(scheduled_at=None))
        assert r.scheduled_at is None

    def test_includes_data_payload(self) -> None:
        r = NotificationRead.model_validate(
            _make_notification(data_payload={"k": "v"})
        )
        assert r.data_payload == {"k": "v"}

    def test_constructible_directly(self) -> None:
        r = NotificationRead(
            id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            title="t",
            body="b",
            data_payload=None,
            notification_type=NotificationType.SYSTEM,
            priority=Priority.LOW,
            status=NotificationStatus.QUEUED,
            scheduled_at=None,
            expires_at=None,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        assert r.status is NotificationStatus.QUEUED


# ---------------------------------------------------------------------------
# NotificationUpdate
# ---------------------------------------------------------------------------


class TestNotificationUpdate:
    def test_all_fields_optional(self) -> None:
        u = NotificationUpdate()
        assert u.title is None
        assert u.body is None
        assert u.data_payload is None
        assert u.priority is None
        assert u.scheduled_at is None
        assert u.expires_at is None

    def test_accepts_partial_update(self) -> None:
        u = NotificationUpdate(title="New title", priority=Priority.HIGH)
        assert u.title == "New title"
        assert u.priority is Priority.HIGH
        assert u.body is None

    def test_validates_title_length(self) -> None:
        with pytest.raises(ValidationError):
            NotificationUpdate(title="")
        with pytest.raises(ValidationError):
            NotificationUpdate(title="x" * 256)

    def test_validates_body_length(self) -> None:
        with pytest.raises(ValidationError):
            NotificationUpdate(body="")
        with pytest.raises(ValidationError):
            NotificationUpdate(body="x" * 4097)

    def test_validates_priority_enum(self) -> None:
        with pytest.raises(ValidationError):
            NotificationUpdate(priority="urgent")  # type: ignore[arg-type]

    def test_does_not_accept_user_id(self) -> None:
        with pytest.raises(ValidationError):
            NotificationUpdate(user_id=uuid.uuid4())  # type: ignore[call-arg]

    def test_does_not_accept_id(self) -> None:
        with pytest.raises(ValidationError):
            NotificationUpdate(id=uuid.uuid4())  # type: ignore[call-arg]

    def test_does_not_accept_status(self) -> None:
        # ``status`` transitions go through
        # ``NotificationStatusUpdate``.
        with pytest.raises(ValidationError):
            NotificationUpdate(status=NotificationStatus.QUEUED)  # type: ignore[call-arg]

    def test_does_not_accept_notification_type(self) -> None:
        # ``notification_type`` is immutable.
        with pytest.raises(ValidationError):
            NotificationUpdate(notification_type=NotificationType.SYSTEM)  # type: ignore[call-arg]

    def test_can_update_data_payload(self) -> None:
        u = NotificationUpdate(data_payload={"new": "data"})
        assert u.data_payload == {"new": "data"}

    def test_can_clear_data_payload(self) -> None:
        # Setting ``data_payload=None`` is the way to clear
        # the payload.
        u = NotificationUpdate(data_payload=None)
        assert u.data_payload is None


# ---------------------------------------------------------------------------
# NotificationInDB
# ---------------------------------------------------------------------------


class TestNotificationInDB:
    def test_inherits_notification_read(self) -> None:
        assert issubclass(NotificationInDB, NotificationRead)

    def test_built_from_notification(self) -> None:
        n = _make_notification(
            data_payload={"k": "v"},
            status=NotificationStatus.QUEUED,
        )
        u = NotificationInDB.model_validate(n)
        assert u.data_payload == {"k": "v"}
        assert u.status is NotificationStatus.QUEUED

    def test_serializes_to_dict(self) -> None:
        u = NotificationInDB.model_validate(_make_notification())
        d = u.model_dump()
        assert d["title"] == "Hello"
        assert d["status"] == NotificationStatus.PENDING


# ---------------------------------------------------------------------------
# NotificationStatusUpdate
# ---------------------------------------------------------------------------


class TestNotificationStatusUpdate:
    def test_accepts_valid_status(self) -> None:
        u = NotificationStatusUpdate(status=NotificationStatus.QUEUED)
        assert u.status is NotificationStatus.QUEUED

    def test_status_is_required(self) -> None:
        with pytest.raises(ValidationError):
            NotificationStatusUpdate()  # type: ignore[call-arg]

    def test_rejects_invalid_status(self) -> None:
        # ``sending`` is a value from the Phase 1.5
        # placeholder enum, not the current contract.
        with pytest.raises(ValidationError):
            NotificationStatusUpdate(status="sending")  # type: ignore[arg-type]

    def test_accepts_each_known_status(self) -> None:
        for status in NotificationStatus:
            u = NotificationStatusUpdate(status=status)
            assert u.status is status

    def test_does_not_accept_other_fields(self) -> None:
        with pytest.raises(ValidationError):
            NotificationStatusUpdate(  # type: ignore[call-arg]
                status=NotificationStatus.QUEUED,
                title="oops",
            )
