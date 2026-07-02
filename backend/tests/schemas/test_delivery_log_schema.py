"""Tests for the DeliveryLog Pydantic schemas.

Exercises every field-by-field rule the spec called out:
``retry_count >= 0``, status enum, ``provider_name`` /
``error_code`` length, and the ``extra="forbid"`` contract
on every input schema.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.models.delivery_log import DeliveryLog, DeliveryStatus
from app.schemas.delivery_log import (
    DeliveryLogCreate,
    DeliveryLogInDB,
    DeliveryLogRead,
    DeliveryLogUpdate,
    DeliveryStatusUpdate,
)


# ---------------------------------------------------------------------------
# Shared factory
# ---------------------------------------------------------------------------


def _make_delivery_log(
    *,
    id: uuid.UUID | None = None,  # noqa: A002
    notification_id: uuid.UUID | None = None,
    device_id: uuid.UUID | None = None,
    status: DeliveryStatus = DeliveryStatus.PENDING,
    retry_count: int = 0,
    provider_message_id: str | None = None,
    provider_name: str | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    attempted_at: datetime | None = None,
    delivered_at: datetime | None = None,
    is_deleted: bool = False,
) -> DeliveryLog:
    """Build a populated ``DeliveryLog`` instance for schema tests.

    All defaults are populated so that ``DeliveryLogRead``
    (which requires every field) can validate the instance
    without a database flush.
    """
    now = datetime.now(timezone.utc)
    return DeliveryLog(
        id=id or uuid.uuid4(),
        notification_id=notification_id or uuid.uuid4(),
        device_id=device_id or uuid.uuid4(),
        status=status,
        retry_count=retry_count,
        provider_message_id=provider_message_id,
        provider_name=provider_name,
        error_code=error_code,
        error_message=error_message,
        attempted_at=attempted_at,
        delivered_at=delivered_at,
        is_deleted=is_deleted,
        created_at=now,
        updated_at=now,
    )


# ---------------------------------------------------------------------------
# DeliveryLogCreate
# ---------------------------------------------------------------------------


class TestDeliveryLogCreate:
    def test_accepts_minimum_input(self) -> None:
        u = DeliveryLogCreate(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
        )
        assert u.notification_id is not None
        assert u.device_id is not None
        assert u.status is DeliveryStatus.PENDING
        assert u.retry_count == 0

    def test_status_defaults_to_pending(self) -> None:
        u = DeliveryLogCreate(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
        )
        assert u.status is DeliveryStatus.PENDING

    def test_retry_count_defaults_to_zero(self) -> None:
        u = DeliveryLogCreate(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
        )
        assert u.retry_count == 0

    def test_notification_id_is_required(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryLogCreate(device_id=uuid.uuid4())  # type: ignore[call-arg]

    def test_device_id_is_required(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryLogCreate(notification_id=uuid.uuid4())  # type: ignore[call-arg]

    def test_retry_count_rejects_negative(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryLogCreate(
                notification_id=uuid.uuid4(),
                device_id=uuid.uuid4(),
                retry_count=-1,
            )

    def test_retry_count_accepts_zero(self) -> None:
        u = DeliveryLogCreate(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            retry_count=0,
        )
        assert u.retry_count == 0

    def test_retry_count_accepts_positive(self) -> None:
        u = DeliveryLogCreate(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            retry_count=3,
        )
        assert u.retry_count == 3

    def test_accepts_enum_member_status(self) -> None:
        u = DeliveryLogCreate(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            status=DeliveryStatus.SENT,
        )
        assert u.status is DeliveryStatus.SENT

    def test_accepts_enum_string_value(self) -> None:
        # Pydantic v2 coerces enum strings transparently.
        u = DeliveryLogCreate(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            status="failed",  # type: ignore[arg-type]
        )
        assert u.status is DeliveryStatus.FAILED

    def test_rejects_invalid_status(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryLogCreate(
                notification_id=uuid.uuid4(),
                device_id=uuid.uuid4(),
                status="unknown",  # type: ignore[arg-type]
            )

    def test_accepts_each_known_status(self) -> None:
        for status in DeliveryStatus:
            u = DeliveryLogCreate(
                notification_id=uuid.uuid4(),
                device_id=uuid.uuid4(),
                status=status,
            )
            assert u.status is status

    def test_provider_name_max_length_50(self) -> None:
        u = DeliveryLogCreate(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            provider_name="x" * 50,
        )
        assert len(u.provider_name) == 50

    def test_provider_name_rejects_overlong(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryLogCreate(
                notification_id=uuid.uuid4(),
                device_id=uuid.uuid4(),
                provider_name="x" * 51,
            )

    def test_provider_name_accepts_fcm(self) -> None:
        u = DeliveryLogCreate(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            provider_name="FCM",
        )
        assert u.provider_name == "FCM"

    def test_error_code_max_length_100(self) -> None:
        u = DeliveryLogCreate(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            error_code="x" * 100,
        )
        assert len(u.error_code) == 100

    def test_error_code_rejects_overlong(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryLogCreate(
                notification_id=uuid.uuid4(),
                device_id=uuid.uuid4(),
                error_code="x" * 101,
            )

    def test_provider_message_id_unlimited(self) -> None:
        # ``provider_message_id`` is TEXT; no length cap.
        u = DeliveryLogCreate(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            provider_message_id="x" * 10000,
        )
        assert len(u.provider_message_id) == 10000

    def test_does_not_carry_id(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryLogCreate(  # type: ignore[call-arg]
                id=uuid.uuid4(),
                notification_id=uuid.uuid4(),
                device_id=uuid.uuid4(),
            )

    def test_does_not_carry_created_at(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryLogCreate(  # type: ignore[call-arg]
                notification_id=uuid.uuid4(),
                device_id=uuid.uuid4(),
                created_at=datetime.now(timezone.utc),
            )

    def test_optional_fields_default_to_none(self) -> None:
        u = DeliveryLogCreate(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
        )
        assert u.provider_message_id is None
        assert u.provider_name is None
        assert u.error_code is None
        assert u.error_message is None
        assert u.attempted_at is None
        assert u.delivered_at is None

    def test_strips_whitespace(self) -> None:
        u = DeliveryLogCreate(
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            provider_name="  FCM  ",
            error_code="  ERR  ",
        )
        assert u.provider_name == "FCM"
        assert u.error_code == "ERR"


# ---------------------------------------------------------------------------
# DeliveryLogRead
# ---------------------------------------------------------------------------


class TestDeliveryLogRead:
    def test_built_from_delivery_log(self) -> None:
        d = _make_delivery_log(
            status=DeliveryStatus.SENT,
            retry_count=1,
        )
        r = DeliveryLogRead.model_validate(d)
        assert r.status is DeliveryStatus.SENT
        assert r.retry_count == 1

    def test_does_not_expose_soft_delete_columns(self) -> None:
        d = _make_delivery_log(is_deleted=True)
        r = DeliveryLogRead.model_validate(d)
        assert not hasattr(r, "is_deleted")
        assert not hasattr(r, "deleted_at")
        assert "is_deleted" not in r.model_dump()
        assert "deleted_at" not in r.model_dump_json()

    def test_serializes_to_dict(self) -> None:
        r = DeliveryLogRead.model_validate(_make_delivery_log())
        d = r.model_dump()
        assert d["status"] == DeliveryStatus.PENDING
        assert d["retry_count"] == 0
        assert "is_deleted" not in d

    def test_serializes_to_json(self) -> None:
        r = DeliveryLogRead.model_validate(_make_delivery_log())
        j = r.model_dump_json()
        assert "pending" in j
        assert "is_deleted" not in j

    def test_includes_all_optional_fields(self) -> None:
        when = datetime.now(timezone.utc)
        d = _make_delivery_log(
            provider_message_id="msg-1",
            provider_name="FCM",
            error_code="INVALID_TOKEN",
            error_message="bad token",
            attempted_at=when,
            delivered_at=when,
        )
        r = DeliveryLogRead.model_validate(d)
        assert r.provider_message_id == "msg-1"
        assert r.provider_name == "FCM"
        assert r.error_code == "INVALID_TOKEN"
        assert r.error_message == "bad token"
        assert r.attempted_at == when
        assert r.delivered_at == when

    def test_constructible_directly(self) -> None:
        r = DeliveryLogRead(
            id=uuid.uuid4(),
            notification_id=uuid.uuid4(),
            device_id=uuid.uuid4(),
            status=DeliveryStatus.FAILED,
            retry_count=0,
            provider_message_id=None,
            provider_name=None,
            error_code=None,
            error_message=None,
            attempted_at=None,
            delivered_at=None,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        assert r.status is DeliveryStatus.FAILED


# ---------------------------------------------------------------------------
# DeliveryLogUpdate
# ---------------------------------------------------------------------------


class TestDeliveryLogUpdate:
    def test_all_fields_optional(self) -> None:
        u = DeliveryLogUpdate()
        assert u.status is None
        assert u.retry_count is None
        assert u.provider_message_id is None
        assert u.provider_name is None
        assert u.error_code is None
        assert u.error_message is None
        assert u.attempted_at is None
        assert u.delivered_at is None

    def test_accepts_partial_update(self) -> None:
        u = DeliveryLogUpdate(
            status=DeliveryStatus.SENT,
            provider_message_id="msg-1",
        )
        assert u.status is DeliveryStatus.SENT
        assert u.provider_message_id == "msg-1"
        assert u.retry_count is None

    def test_validates_retry_count_non_negative(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryLogUpdate(retry_count=-1)

    def test_validates_status_enum(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryLogUpdate(status="unknown")  # type: ignore[arg-type]

    def test_validates_provider_name_length(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryLogUpdate(provider_name="x" * 51)

    def test_validates_error_code_length(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryLogUpdate(error_code="x" * 101)

    def test_does_not_accept_notification_id(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryLogUpdate(notification_id=uuid.uuid4())  # type: ignore[call-arg]

    def test_does_not_accept_device_id(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryLogUpdate(device_id=uuid.uuid4())  # type: ignore[call-arg]

    def test_does_not_accept_id(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryLogUpdate(id=uuid.uuid4())  # type: ignore[call-arg]

    def test_can_clear_provider_message_id(self) -> None:
        # Setting ``provider_message_id=None`` is the way
        # to clear it.
        u = DeliveryLogUpdate(provider_message_id=None)
        assert u.provider_message_id is None


# ---------------------------------------------------------------------------
# DeliveryLogInDB
# ---------------------------------------------------------------------------


class TestDeliveryLogInDB:
    def test_inherits_delivery_log_read(self) -> None:
        assert issubclass(DeliveryLogInDB, DeliveryLogRead)

    def test_built_from_delivery_log(self) -> None:
        d = _make_delivery_log(
            status=DeliveryStatus.RETRIED,
            retry_count=2,
        )
        u = DeliveryLogInDB.model_validate(d)
        assert u.status is DeliveryStatus.RETRIED
        assert u.retry_count == 2

    def test_serializes_to_dict(self) -> None:
        u = DeliveryLogInDB.model_validate(_make_delivery_log())
        d = u.model_dump()
        assert d["status"] == DeliveryStatus.PENDING
        assert d["retry_count"] == 0


# ---------------------------------------------------------------------------
# DeliveryStatusUpdate
# ---------------------------------------------------------------------------


class TestDeliveryStatusUpdate:
    def test_accepts_valid_status(self) -> None:
        u = DeliveryStatusUpdate(status=DeliveryStatus.SENT)
        assert u.status is DeliveryStatus.SENT

    def test_status_is_required(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryStatusUpdate()  # type: ignore[call-arg]

    def test_rejects_invalid_status(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryStatusUpdate(status="unknown")  # type: ignore[arg-type]

    def test_accepts_each_known_status(self) -> None:
        for status in DeliveryStatus:
            u = DeliveryStatusUpdate(status=status)
            assert u.status is status

    def test_does_not_accept_other_fields(self) -> None:
        with pytest.raises(ValidationError):
            DeliveryStatusUpdate(  # type: ignore[call-arg]
                status=DeliveryStatus.SENT,
                retry_count=2,
            )
