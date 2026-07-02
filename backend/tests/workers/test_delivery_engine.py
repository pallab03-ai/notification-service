"""Tests for :mod:`app.workers.delivery_engine` and :mod:`app.workers.retry_policy`.

Coverage:

* :class:`RetryPolicy` — ``max_retries``, ``retry_delay``
  (exponential backoff with cap), ``should_retry`` (only
  transient Firebase codes), ``is_invalid_token``,
  ``is_config_error``, and the four-way ``classify``;
* :class:`DeliveryResult` — defaults, ``to_dict``
  serialisation, the frozen-dataclass invariant;
* :class:`NotificationDeliveryEngine` — construction;
  the full ``deliver()`` flow (notification missing →
  ``not_found``; not QUEUED → ``not_processable``; happy
  path → SENT + COMPLETED; mixed → partial; all fail →
  FAILED; no devices → ``skipped``);
* the device-filter helper — inactive dropped silently,
  duplicates de-duped, order preserved on the active list;
* the failure-recording helper — invalid-token /
  transient / config / unknown classifications;
* the typed exceptions — default code, explicit code,
  ``__str__`` / ``__repr__`` shape.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from firebase_admin import exceptions as fb_exceptions
from sqlalchemy.exc import OperationalError

from app.integrations.firebase_client import (
    FirebaseClient,
    FirebaseInitializationException,
)
from app.models.delivery_log import DeliveryLog, DeliveryStatus
from app.models.device import Device, Platform
from app.models.notification import (
    Notification,
    NotificationStatus,
    NotificationType,
    Priority,
)
from app.services.delivery_log_service import DeliveryLogService
from app.services.device_service import DeviceService
from app.services.exceptions import NotFoundException, ValidationException
from app.services.notification_service import NotificationService
from app.workers.delivery_engine import (
    DeliveryException,
    DeliveryResult,
    NotificationDeliveryEngine,
    RetryExceededException,
)
from app.workers.message_builder import FirebaseMessageBuilder
from app.workers.retry_policy import (
    RETRY_BASE_DELAY,
    RETRY_MAX_ATTEMPTS,
    RETRY_MAX_DELAY,
    RetryPolicy,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def notification() -> Notification:
    return Notification(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        title="Hi",
        body="There",
        notification_type=NotificationType.MARKETING,
        priority=Priority.NORMAL,
        data_payload=None,
        status=NotificationStatus.QUEUED,
    )


def _make_device(
    *, token: str = "fixture-token", active: bool = True, platform: Platform = Platform.ANDROID  # noqa: S107
) -> Device:
    return Device(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        device_token=token,
        platform=platform,
        is_active=active,
    )


def _build_log(*, id: uuid.UUID | None = None) -> DeliveryLog:
    """Build a DeliveryLog with a stable id (for test assertions)."""
    return DeliveryLog(
        id=id or uuid.uuid4(),
        notification_id=uuid.uuid4(),
        device_id=uuid.uuid4(),
        status=DeliveryStatus.PENDING,
    )


_SENTINEL: Any = object()


def _build_engine(
    *,
    notification: Notification | None = None,
    devices: list[Device] | None = None,
    send_return: Any = _SENTINEL,
    send_side_effect: BaseException | None = None,
    firebase_init: bool = True,
) -> tuple[
    NotificationDeliveryEngine,
    AsyncMock,
    AsyncMock,
    AsyncMock,
    MagicMock,
]:
    """Build a fully-mocked engine with stable, hand-rolled fakes.

    Returns the engine and its four mock dependencies
    (notification service, device service, delivery log
    service, firebase client) so tests can assert on the
    calls made during ``deliver()``.

    ``devices`` is treated as "use this list verbatim";
    callers that want the default one-device list pass
    ``None``. To exercise the empty-device path, pass an
    explicit ``[]``.

    ``send_return`` uses a sentinel default so ``None``
    is a meaningful value (the engine's defensive guard
    for "FCM returned no message id" can be tested).
    """
    notification = notification or Notification(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        title="Hi",
        body="There",
        notification_type=NotificationType.MARKETING,
        priority=Priority.NORMAL,
        status=NotificationStatus.QUEUED,
    )
    if devices is None:
        devices = [_make_device()]
    if send_return is _SENTINEL:
        send_return = "message-id-1"

    notification_service = AsyncMock(spec=NotificationService)
    notification_service.get_notification_by_id = AsyncMock(
        return_value=notification
    )
    notification_service.update_notification_status = AsyncMock(
        return_value=notification
    )

    device_service = AsyncMock(spec=DeviceService)
    device_service.list_user_devices = AsyncMock(return_value=devices)

    log = _build_log()
    delivery_log_service = AsyncMock(spec=DeliveryLogService)
    delivery_log_service.create_delivery_log = AsyncMock(return_value=log)
    delivery_log_service.mark_sent = AsyncMock(return_value=log)
    delivery_log_service.mark_failed = AsyncMock(return_value=log)
    delivery_log_service.update_delivery_status = AsyncMock(return_value=log)

    messaging_module = MagicMock()
    if send_side_effect is not None:
        messaging_module.send = MagicMock(side_effect=send_side_effect)
    else:
        messaging_module.send = MagicMock(return_value=send_return)

    firebase_client = MagicMock(spec=FirebaseClient)
    if firebase_init:
        firebase_client.get_messaging = MagicMock(return_value=messaging_module)
    else:
        firebase_client.get_messaging = MagicMock(
            side_effect=FirebaseInitializationException(
                "not initialized", code="not_initialized"
            )
        )

    engine = NotificationDeliveryEngine(
        notification_service=notification_service,
        device_service=device_service,
        delivery_log_service=delivery_log_service,
        firebase_client=firebase_client,
        message_builder=FirebaseMessageBuilder(),
        retry_policy=RetryPolicy(),
    )
    return engine, notification_service, device_service, delivery_log_service, firebase_client


# ===========================================================================
# RetryPolicy
# ===========================================================================


def test_retry_policy_max_retries() -> None:
    assert RetryPolicy().max_retries() == RETRY_MAX_ATTEMPTS == 5


def test_retry_policy_retry_delay_attempt_zero() -> None:
    assert RetryPolicy().retry_delay(0) == RETRY_BASE_DELAY == 1


def test_retry_policy_retry_delay_doubles() -> None:
    policy = RetryPolicy()
    assert policy.retry_delay(0) == 1
    assert policy.retry_delay(1) == 2
    assert policy.retry_delay(2) == 4
    assert policy.retry_delay(3) == 8


def test_retry_policy_retry_delay_caps_at_max() -> None:
    policy = RetryPolicy()
    assert policy.retry_delay(20) == RETRY_MAX_DELAY == 300


def test_retry_policy_retry_delay_negative_returns_base() -> None:
    assert RetryPolicy().retry_delay(-1) == RETRY_BASE_DELAY


def test_retry_policy_retry_delay_non_int_raises() -> None:
    with pytest.raises(TypeError, match="attempt"):
        RetryPolicy().retry_delay("1")  # type: ignore[arg-type]


def test_retry_policy_retry_delay_bool_raises() -> None:
    # ``bool`` is an ``int`` subclass; the guard explicitly rejects it.
    with pytest.raises(TypeError, match="attempt"):
        RetryPolicy().retry_delay(True)  # type: ignore[arg-type]


def test_retry_policy_should_retry_unavailable() -> None:
    assert RetryPolicy().should_retry("UNAVAILABLE") is True


def test_retry_policy_should_retry_deadline_exceeded() -> None:
    assert RetryPolicy().should_retry("DEADLINE_EXCEEDED") is True


def test_retry_policy_should_retry_internal() -> None:
    assert RetryPolicy().should_retry("INTERNAL") is True


def test_retry_policy_should_retry_resource_exhausted() -> None:
    assert RetryPolicy().should_retry("RESOURCE_EXHAUSTED") is True


def test_retry_policy_should_retry_aborted() -> None:
    assert RetryPolicy().should_retry("ABORTED") is True


def test_retry_policy_should_retry_unknown_code_is_false() -> None:
    assert RetryPolicy().should_retry("UNKNOWN") is False


def test_retry_policy_should_retry_invalid_registration_is_false() -> None:
    """``NOT_FOUND`` (UnregisteredError) is permanent — not retried."""
    assert RetryPolicy().should_retry("NOT_FOUND") is False


def test_retry_policy_should_retry_sender_id_mismatch_is_false() -> None:
    assert RetryPolicy().should_retry("PERMISSION_DENIED") is False


def test_retry_policy_should_retry_none_is_false() -> None:
    assert RetryPolicy().should_retry(None) is False


def test_retry_policy_should_retry_with_exception() -> None:
    """``should_retry`` accepts an exception carrying a ``code`` attribute."""
    exc = fb_exceptions.UnavailableError("server down")
    assert RetryPolicy().should_retry(exc) is True


def test_retry_policy_should_retry_with_exception_not_retryable() -> None:
    exc = fb_exceptions.NotFoundError("gone")
    assert RetryPolicy().should_retry(exc) is False


def test_retry_policy_is_invalid_token() -> None:
    policy = RetryPolicy()
    assert policy.is_invalid_token("NOT_FOUND") is True
    assert policy.is_invalid_token("INVALID_ARGUMENT") is True
    assert policy.is_invalid_token("UNAVAILABLE") is False


def test_retry_policy_is_config_error() -> None:
    policy = RetryPolicy()
    assert policy.is_config_error("PERMISSION_DENIED") is True
    assert policy.is_config_error("UNAUTHENTICATED") is True
    assert policy.is_config_error("UNAVAILABLE") is False


def test_retry_policy_classify_retry() -> None:
    assert RetryPolicy().classify("UNAVAILABLE") == "retry"


def test_retry_policy_classify_invalid_token() -> None:
    assert RetryPolicy().classify("NOT_FOUND") == "invalid_token"


def test_retry_policy_classify_config() -> None:
    assert RetryPolicy().classify("PERMISSION_DENIED") == "config"


def test_retry_policy_classify_permanent_default() -> None:
    assert RetryPolicy().classify("SOMETHING_ELSE") == "permanent"


def test_retry_policy_classify_none_is_permanent() -> None:
    assert RetryPolicy().classify(None) == "permanent"


def test_retry_policy_classify_with_non_string_code_attribute() -> None:
    """An exception whose ``code`` attribute is not a string returns ``None``."""
    exc = Exception("oops")
    exc.code = 42  # type: ignore[attr-defined]
    assert RetryPolicy().should_retry(exc) is False
    assert RetryPolicy().classify(exc) == "permanent"


# ===========================================================================
# DeliveryResult
# ===========================================================================


def test_delivery_result_defaults() -> None:
    r = DeliveryResult(
        notification_id=uuid.uuid4(), success_count=0, failure_count=0
    )
    assert r.success_count == 0
    assert r.failure_count == 0
    assert r.invalid_tokens == []
    assert r.message_ids == []
    assert r.status == "delivered"


def test_delivery_result_to_dict() -> None:
    nid = uuid.uuid4()
    started = datetime(2026, 7, 2, tzinfo=UTC)
    finished = datetime(2026, 7, 2, 0, 0, 1, tzinfo=UTC)
    r = DeliveryResult(
        notification_id=nid,
        success_count=2,
        failure_count=1,
        invalid_tokens=[uuid.uuid4()],
        message_ids=["m1", "m2"],
        status="partial",
        started_at=started,
        finished_at=finished,
    )
    d = r.to_dict()
    assert d["notification_id"] == str(nid)
    assert d["success_count"] == 2
    assert d["failure_count"] == 1
    assert d["status"] == "partial"
    assert d["started_at"] == "2026-07-02T00:00:00+00:00"
    assert d["finished_at"] == "2026-07-02T00:00:01+00:00"
    assert len(d["invalid_tokens"]) == 1
    assert d["message_ids"] == ["m1", "m2"]


def test_delivery_result_is_frozen() -> None:
    r = DeliveryResult(
        notification_id=uuid.uuid4(), success_count=0, failure_count=0
    )
    with pytest.raises((AttributeError, TypeError)):
        r.success_count = 99  # type: ignore[misc]


# ===========================================================================
# NotificationDeliveryEngine — happy path
# ===========================================================================


@pytest.mark.asyncio
async def test_engine_deliver_happy_path() -> None:
    engine, notif_svc, _dev_svc, _log_svc, _fb = _build_engine()
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    assert result.status == "delivered"
    assert result.success_count == 1
    assert result.failure_count == 0
    # QUEUED → PROCESSING → COMPLETED
    assert notif_svc.update_notification_status.await_count == 2
    assert notif_svc.update_notification_status.await_args_list[0].args == (
        result.notification_id,
        NotificationStatus.PROCESSING,
    )


@pytest.mark.asyncio
async def test_engine_deliver_returns_dict_payload() -> None:
    engine, *_ = _build_engine()
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    d = result.to_dict()
    assert d["status"] == "delivered"
    assert d["success_count"] == 1
    assert isinstance(d["message_ids"], list)


@pytest.mark.asyncio
async def test_engine_multiple_devices_all_succeed() -> None:
    devices = [_make_device(token=f"tok-{i}") for i in range(3)]
    engine, _notif_svc, _dev_svc, log_svc, _fb = _build_engine(
        devices=devices, send_return="message-id-1"
    )
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    assert result.status == "delivered"
    assert result.success_count == 3
    assert log_svc.mark_sent.await_count == 3


@pytest.mark.asyncio
async def test_engine_send_returns_none_message_id_is_skipped() -> None:
    """A defensive guard: if ``messaging.send`` returns ``None`` we don't append."""
    engine, _notif, _dev, _log, _fb = _build_engine(send_return=None)
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    assert result.success_count == 1
    assert result.message_ids == []


# ===========================================================================
# NotificationDeliveryEngine — device filtering
# ===========================================================================


@pytest.mark.asyncio
async def test_engine_inactive_devices_skipped_silently() -> None:
    devices = [
        _make_device(token="active-1", active=True),
        _make_device(token="inactive-1", active=False),
        _make_device(token="active-2", active=True),
    ]
    engine, _notif, _dev, log_svc, _fb = _build_engine(devices=devices)
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    # 2 active devices succeed; the inactive one is
    # dropped without a log row.
    assert result.success_count == 2
    assert result.failure_count == 0
    assert log_svc.create_delivery_log.await_count == 2


@pytest.mark.asyncio
async def test_engine_duplicate_tokens_deduped() -> None:
    devices = [
        _make_device(token="shared", active=True),
        _make_device(token="shared", active=True),  # duplicate
        _make_device(token="shared", active=True),  # duplicate
        _make_device(token="unique", active=True),
    ]
    engine, _notif, _dev, log_svc, _fb = _build_engine(devices=devices)
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    # 2 unique tokens → 2 sends; the 2 duplicates are
    # recorded in ``invalid_tokens`` and written to
    # delivery_logs as FAILED with code "duplicate_token".
    assert result.success_count == 2
    assert result.failure_count == 0
    assert len(result.invalid_tokens) == 2
    assert log_svc.mark_sent.await_count == 2
    # 2 duplicate rows + 2 active sent rows = 4 logs total.
    assert log_svc.create_delivery_log.await_count == 4


# ===========================================================================
# NotificationDeliveryEngine — error paths at the notification level
# ===========================================================================


@pytest.mark.asyncio
async def test_engine_notification_not_found() -> None:
    notif = Notification(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        title="x",
        body="y",
        notification_type=NotificationType.MARKETING,
        priority=Priority.NORMAL,
        status=NotificationStatus.QUEUED,
    )
    engine, notif_svc, _dev, _log, _fb = _build_engine(notification=notif)
    notif_svc.get_notification_by_id = AsyncMock(return_value=None)
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    assert result.status == "not_found"
    assert result.success_count == 0
    # No status transition happened.
    notif_svc.update_notification_status.assert_not_awaited()


@pytest.mark.asyncio
async def test_engine_notification_not_processable() -> None:
    notif = Notification(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        title="x",
        body="y",
        notification_type=NotificationType.MARKETING,
        priority=Priority.NORMAL,
        status=NotificationStatus.COMPLETED,  # terminal
    )
    engine, notif_svc, _dev, _log, _fb = _build_engine(notification=notif)
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    assert result.status == "not_processable"
    notif_svc.update_notification_status.assert_not_awaited()


@pytest.mark.asyncio
async def test_engine_no_devices_returns_skipped() -> None:
    engine, _notif, _dev, _log, _fb = _build_engine(devices=[])
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    assert result.status == "skipped"
    assert result.success_count == 0
    assert result.failure_count == 0


# ===========================================================================
# NotificationDeliveryEngine — mixed outcomes
# ===========================================================================


@pytest.mark.asyncio
async def test_engine_all_devices_fail() -> None:
    engine, _notif, _dev, log_svc, _fb = _build_engine(
        send_side_effect=fb_exceptions.UnavailableError("down")
    )
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    assert result.status == "failed"
    assert result.success_count == 0
    assert result.failure_count == 1
    log_svc.mark_failed.assert_awaited_once()
    args = log_svc.mark_failed.await_args
    assert args.kwargs["error_code"].startswith("transient_")


@pytest.mark.asyncio
async def test_engine_mixed_success_and_failure_is_partial() -> None:
    """First send succeeds, second raises → ``status='partial'``."""
    devices = [_make_device(token="t-ok"), _make_device(token="t-fail")]

    messaging_module = MagicMock()
    messaging_module.send = MagicMock(
        side_effect=[
            "message-id-1",
            fb_exceptions.UnavailableError("down"),
        ]
    )
    notification_service = AsyncMock(spec=NotificationService)
    notif = Notification(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        title="x",
        body="y",
        notification_type=NotificationType.MARKETING,
        priority=Priority.NORMAL,
        status=NotificationStatus.QUEUED,
    )
    notification_service.get_notification_by_id = AsyncMock(return_value=notif)
    notification_service.update_notification_status = AsyncMock(return_value=notif)
    device_service = AsyncMock(spec=DeviceService)
    device_service.list_user_devices = AsyncMock(return_value=devices)
    log = _build_log()
    delivery_log_service = AsyncMock(spec=DeliveryLogService)
    delivery_log_service.create_delivery_log = AsyncMock(return_value=log)
    delivery_log_service.mark_sent = AsyncMock(return_value=log)
    delivery_log_service.mark_failed = AsyncMock(return_value=log)
    delivery_log_service.update_delivery_status = AsyncMock(return_value=log)
    firebase_client = MagicMock(spec=FirebaseClient)
    firebase_client.get_messaging = MagicMock(return_value=messaging_module)

    engine = NotificationDeliveryEngine(
        notification_service=notification_service,
        device_service=device_service,
        delivery_log_service=delivery_log_service,
        firebase_client=firebase_client,
        message_builder=FirebaseMessageBuilder(),
        retry_policy=RetryPolicy(),
    )
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    assert result.status == "partial"
    assert result.success_count == 1
    assert result.failure_count == 1
    assert result.message_ids == ["message-id-1"]


# ===========================================================================
# NotificationDeliveryEngine — exception translation
# ===========================================================================


@pytest.mark.asyncio
async def test_engine_firebase_not_initialized_raises() -> None:
    engine, *_ = _build_engine(firebase_init=False)
    with pytest.raises(DeliveryException) as exc_info:
        await engine.deliver(
            notification_id=uuid.uuid4(),
            task_id="task-1",
            queue="notification",
        )
    assert exc_info.value.code == "firebase_not_initialized"


@pytest.mark.asyncio
async def test_engine_invalid_token_classified() -> None:
    engine, _notif, _dev, log_svc, _fb = _build_engine(
        send_side_effect=fb_exceptions.NotFoundError("gone")
    )
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    assert result.failure_count == 1
    args = log_svc.mark_failed.await_args
    assert args.kwargs["error_code"].startswith("invalid_token_")


@pytest.mark.asyncio
async def test_engine_config_error_classified() -> None:
    engine, _notif, _dev, log_svc, _fb = _build_engine(
        send_side_effect=fb_exceptions.PermissionDeniedError("nope")
    )
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    assert result.failure_count == 1
    args = log_svc.mark_failed.await_args
    assert args.kwargs["error_code"].startswith("config_")


@pytest.mark.asyncio
async def test_engine_invalid_argument_classified_as_invalid_token() -> None:
    """``INVALID_ARGUMENT`` is a malformed token — bucket as invalid_token."""
    engine, _notif, _dev, log_svc, _fb = _build_engine(
        send_side_effect=fb_exceptions.InvalidArgumentError("bad")
    )
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    assert result.failure_count == 1
    args = log_svc.mark_failed.await_args
    assert args.kwargs["error_code"].startswith("invalid_token_")


@pytest.mark.asyncio
async def test_engine_unknown_exception_classified_as_failed() -> None:
    """A bare exception with no ``code`` attribute is ``permanent`` / ``failed_``."""
    engine, _notif, _dev, log_svc, _fb = _build_engine(
        send_side_effect=ValueError("oops")
    )
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    assert result.failure_count == 1
    args = log_svc.mark_failed.await_args
    assert args.kwargs["error_code"].startswith("failed_")


@pytest.mark.asyncio
async def test_engine_terminal_transition_not_found_raises() -> None:
    """A ``NotFoundException`` on the final transition is a DeliveryException."""
    notif = Notification(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        title="x",
        body="y",
        notification_type=NotificationType.MARKETING,
        priority=Priority.NORMAL,
        status=NotificationStatus.QUEUED,
    )
    engine, notif_svc, _dev, _log, _fb = _build_engine(notification=notif)
    notif_svc.update_notification_status = AsyncMock(
        side_effect=[
            notif,  # QUEUED → PROCESSING
            NotFoundException("gone", code="notification_not_found"),
        ]
    )
    with pytest.raises(DeliveryException) as exc_info:
        await engine.deliver(
            notification_id=uuid.uuid4(),
            task_id="task-1",
            queue="notification",
        )
    assert exc_info.value.code == "status_transition_failed"


@pytest.mark.asyncio
async def test_engine_message_build_failure_recorded() -> None:
    """A non-Android platform triggers MessageBuildException, recorded as FAILED."""
    devices = [_make_device(platform=Platform.IOS)]
    engine, _notif, _dev, log_svc, _fb = _build_engine(devices=devices)
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    assert result.failure_count == 1
    log_svc.create_delivery_log.assert_awaited_once()
    args = log_svc.create_delivery_log.await_args
    assert args.kwargs["status"] == DeliveryStatus.FAILED
    assert args.kwargs["error_code"].startswith("build_")


@pytest.mark.asyncio
async def test_engine_db_error_during_status_transition_raises() -> None:
    notif = Notification(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        title="x",
        body="y",
        notification_type=NotificationType.MARKETING,
        priority=Priority.NORMAL,
        status=NotificationStatus.QUEUED,
    )
    engine, notif_svc, _dev, _log, _fb = _build_engine(notification=notif)
    notif_svc.update_notification_status = AsyncMock(
        side_effect=OperationalError("stmt", {}, Exception("db down"))
    )
    with pytest.raises(DeliveryException) as exc_info:
        await engine.deliver(
            notification_id=uuid.uuid4(),
            task_id="task-1",
            queue="notification",
        )
    assert exc_info.value.code == "db_error_processing"


@pytest.mark.asyncio
async def test_engine_invalid_state_transition_raises() -> None:
    notif = Notification(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        title="x",
        body="y",
        notification_type=NotificationType.MARKETING,
        priority=Priority.NORMAL,
        status=NotificationStatus.QUEUED,
    )
    engine, notif_svc, _dev, _log, _fb = _build_engine(notification=notif)
    notif_svc.update_notification_status = AsyncMock(
        side_effect=ValidationException("bad", code="invalid_status_transition")
    )
    with pytest.raises(DeliveryException) as exc_info:
        await engine.deliver(
            notification_id=uuid.uuid4(),
            task_id="task-1",
            queue="notification",
        )
    assert exc_info.value.code == "status_transition_failed"


@pytest.mark.asyncio
async def test_engine_db_error_during_terminal_transition_raises() -> None:
    """A DB error on the PROCESSING → COMPLETED transition is a DeliveryException."""
    notif = Notification(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        title="x",
        body="y",
        notification_type=NotificationType.MARKETING,
        priority=Priority.NORMAL,
        status=NotificationStatus.QUEUED,
    )
    engine, notif_svc, _dev, _log, _fb = _build_engine(notification=notif)
    # First call (QUEUED → PROCESSING) succeeds; second
    # call (PROCESSING → COMPLETED) raises a DB error.
    notif_svc.update_notification_status = AsyncMock(
        side_effect=[
            notif,
            OperationalError("stmt", {}, Exception("db down")),
        ]
    )
    with pytest.raises(DeliveryException) as exc_info:
        await engine.deliver(
            notification_id=uuid.uuid4(),
            task_id="task-1",
            queue="notification",
        )
    assert exc_info.value.code == "db_error_terminal_transition"


@pytest.mark.asyncio
async def test_engine_db_error_during_create_log_raises() -> None:
    engine, _notif, _dev, log_svc, _fb = _build_engine()
    log_svc.create_delivery_log = AsyncMock(
        side_effect=OperationalError("stmt", {}, Exception("db down"))
    )
    with pytest.raises(DeliveryException) as exc_info:
        await engine.deliver(
            notification_id=uuid.uuid4(),
            task_id="task-1",
            queue="notification",
        )
    assert exc_info.value.code == "db_error_create_log"


@pytest.mark.asyncio
async def test_engine_db_error_during_mark_sent_raises() -> None:
    engine, _notif, _dev, log_svc, _fb = _build_engine()
    log_svc.mark_sent = AsyncMock(
        side_effect=OperationalError("stmt", {}, Exception("db down"))
    )
    with pytest.raises(DeliveryException) as exc_info:
        await engine.deliver(
            notification_id=uuid.uuid4(),
            task_id="task-1",
            queue="notification",
        )
    assert exc_info.value.code == "db_error_mark_sent"


@pytest.mark.asyncio
async def test_engine_db_error_during_mark_failed_is_swallowed() -> None:
    """A DB error during ``mark_failed`` is logged but does not raise."""
    engine, _notif, _dev, log_svc, _fb = _build_engine(
        send_side_effect=fb_exceptions.UnavailableError("down")
    )
    log_svc.mark_failed = AsyncMock(
        side_effect=OperationalError("stmt", {}, Exception("db down"))
    )
    # The engine does NOT raise out of a failed
    # mark_failed — the per-device failure is already
    # recorded as ``failure_count = 1`` and the engine
    # continues. The DB error is logged at ERROR.
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    assert result.failure_count == 1
    log_svc.mark_failed.assert_awaited_once()


@pytest.mark.asyncio
async def test_engine_db_error_during_skip_record_is_swallowed() -> None:
    """A DB error during ``_record_skipped`` is logged but does not raise."""
    devices = [
        _make_device(token="shared"),
        _make_device(token="shared"),  # duplicate
    ]
    engine, _notif, _dev, log_svc, _fb = _build_engine(devices=devices)
    # The duplicate's log write fails (it's caught by
    # the engine's defensive ``except``); the active
    # device's log write succeeds.
    log_svc.create_delivery_log = AsyncMock(
        side_effect=[
            OperationalError("stmt", {}, Exception("db down")),
            _build_log(),  # active device's log row
        ]
    )
    # The duplicate's log write fails; the engine
    # keeps going and finishes the run.
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    assert result.success_count == 1


@pytest.mark.asyncio
async def test_engine_message_build_db_error_is_swallowed() -> None:
    """A DB error while recording a message-build failure is logged but does not raise."""
    devices = [_make_device(platform=Platform.IOS)]
    engine, _notif, _dev, log_svc, _fb = _build_engine(devices=devices)
    log_svc.create_delivery_log = AsyncMock(
        side_effect=OperationalError("stmt", {}, Exception("db down"))
    )
    # The message build fails (iOS not supported), the
    # log write fails too, but the engine returns a
    # failure count of 1.
    result = await engine.deliver(
        notification_id=uuid.uuid4(),
        task_id="task-1",
        queue="notification",
    )
    assert result.failure_count == 1


# ===========================================================================
# _filter_devices — pure helper
# ===========================================================================


def test_filter_devices_drops_inactive() -> None:
    devices = [
        _make_device(token="a", active=True),
        _make_device(token="b", active=False),
    ]
    active, inactive, dup = NotificationDeliveryEngine._filter_devices(devices)
    assert len(active) == 1
    assert len(inactive) == 1
    assert len(dup) == 0


def test_filter_devices_dedupes_keeps_first() -> None:
    devices = [
        _make_device(token="dup"),
        _make_device(token="dup"),
        _make_device(token="unique"),
    ]
    active, _inactive, dup = NotificationDeliveryEngine._filter_devices(devices)
    assert len(active) == 2
    assert active[0].device_token == "dup"
    assert active[1].device_token == "unique"
    assert len(dup) == 1


def test_filter_devices_drops_empty_token() -> None:
    devices = [
        _make_device(token=""),
        _make_device(token="ok"),
    ]
    active, inactive, dup = NotificationDeliveryEngine._filter_devices(devices)
    assert len(active) == 1
    assert len(inactive) == 1
    assert len(dup) == 0


def test_filter_devices_empty_input() -> None:
    active, inactive, dup = NotificationDeliveryEngine._filter_devices([])
    assert active == []
    assert inactive == []
    assert dup == []


# ===========================================================================
# DeliveryException / RetryExceededException
# ===========================================================================


def test_delivery_exception_default_code() -> None:
    exc = DeliveryException("boom")
    assert exc.message == "boom"
    assert exc.code == "DeliveryException"
    assert str(exc) == "boom"


def test_delivery_exception_explicit_code() -> None:
    exc = DeliveryException("boom", code="custom")
    assert exc.code == "custom"


def test_delivery_exception_repr() -> None:
    exc = DeliveryException("oops", code="c")
    r = repr(exc)
    assert "c" in r
    assert "oops" in r


def test_retry_exceeded_exception_default_code() -> None:
    exc = RetryExceededException("retries done")
    assert exc.code == "retry_exceeded"
    assert isinstance(exc, DeliveryException)


def test_retry_exceeded_exception_explicit_code() -> None:
    exc = RetryExceededException("done", code="custom_retry")
    assert exc.code == "custom_retry"
