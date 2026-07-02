"""Tests for :mod:`app.workers.message_builder` — :class:`FirebaseMessageBuilder`.

Coverage:

* :class:`FirebaseMessageBuilder` — construction (default
  + custom TTL, bounds checks), the three validation
  branches (title / body / token), the data-payload
  coercion (str / int / bool / UUID / None), the priority
  mapping (LOW / NORMAL / HIGH / CRITICAL), the
  ``collapse_key`` derives from the notification id, and
  the platform guard (only Android is supported in
  Module 7.2; iOS / WebPush are deferred to future
  modules);
* :class:`MessageBuildException` — default code, explicit
  code, :meth:`str` / :meth:`repr` shape;
* the module-level constants (:data:`DEFAULT_TTL_SECONDS`,
  :data:`MAX_TITLE_LENGTH`, :data:`MAX_BODY_LENGTH`).
"""

from __future__ import annotations

import uuid

import pytest
from firebase_admin import messaging

from app.models.device import Device, Platform
from app.models.notification import (
    Notification,
    NotificationStatus,
    NotificationType,
    Priority,
)
from app.workers.message_builder import (
    DEFAULT_TTL_SECONDS,
    MAX_BODY_LENGTH,
    MAX_TITLE_LENGTH,
    FirebaseMessageBuilder,
    MessageBuildException,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def notification() -> Notification:
    """A live, Android-targeted notification with sensible defaults."""
    return Notification(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        title="Hello",
        body="World",
        notification_type=NotificationType.MARKETING,
        priority=Priority.NORMAL,
        data_payload=None,
        status=NotificationStatus.QUEUED,
    )


@pytest.fixture
def device() -> Device:
    """A live Android device with a placeholder token."""
    return Device(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        device_token="fcm-token-placeholder",
        platform=Platform.ANDROID,
        is_active=True,
    )


# ---------------------------------------------------------------------------
# Constants — public surface
# ---------------------------------------------------------------------------


def test_default_ttl_is_4_hours() -> None:
    assert DEFAULT_TTL_SECONDS == 4 * 60 * 60


def test_max_title_length_matches_column() -> None:
    assert MAX_TITLE_LENGTH == 255


def test_max_body_length_is_4k() -> None:
    assert MAX_BODY_LENGTH == 4096


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


def test_builder_default_ttl() -> None:
    builder = FirebaseMessageBuilder()
    assert builder.ttl_seconds == DEFAULT_TTL_SECONDS


def test_builder_custom_ttl() -> None:
    builder = FirebaseMessageBuilder(ttl_seconds=60)
    assert builder.ttl_seconds == 60


def test_builder_zero_ttl_raises() -> None:
    with pytest.raises(ValueError, match="ttl_seconds"):
        FirebaseMessageBuilder(ttl_seconds=0)


def test_builder_negative_ttl_raises() -> None:
    with pytest.raises(ValueError, match="ttl_seconds"):
        FirebaseMessageBuilder(ttl_seconds=-1)


def test_builder_non_int_ttl_raises() -> None:
    with pytest.raises(TypeError, match="ttl_seconds"):
        FirebaseMessageBuilder(ttl_seconds="60")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Build — happy path
# ---------------------------------------------------------------------------


def test_build_returns_messaging_message(
    notification: Notification, device: Device
) -> None:
    builder = FirebaseMessageBuilder()
    msg = builder.build(notification, device)
    assert isinstance(msg, messaging.Message)


def test_build_sets_token(
    notification: Notification, device: Device
) -> None:
    builder = FirebaseMessageBuilder()
    msg = builder.build(notification, device)
    assert msg.token == "fcm-token-placeholder"


def test_build_sets_notification_title_and_body(
    notification: Notification, device: Device
) -> None:
    builder = FirebaseMessageBuilder()
    msg = builder.build(notification, device)
    assert msg.notification is not None
    assert msg.notification.title == "Hello"
    assert msg.notification.body == "World"


def test_build_data_payload_defaults_to_empty_dict(
    notification: Notification, device: Device
) -> None:
    builder = FirebaseMessageBuilder()
    msg = builder.build(notification, device)
    assert msg.data == {}


def test_build_preserves_string_data_payload(
    notification: Notification, device: Device
) -> None:
    notification.data_payload = {"key": "value", "n": "42"}
    builder = FirebaseMessageBuilder()
    msg = builder.build(notification, device)
    assert msg.data == {"key": "value", "n": "42"}


def test_build_coerces_int_data_payload_to_str(
    notification: Notification, device: Device
) -> None:
    notification.data_payload = {"count": 42}
    builder = FirebaseMessageBuilder()
    msg = builder.build(notification, device)
    assert msg.data == {"count": "42"}


def test_build_coerces_bool_data_payload_to_str(
    notification: Notification, device: Device
) -> None:
    notification.data_payload = {"yes": True, "no": False}
    builder = FirebaseMessageBuilder()
    msg = builder.build(notification, device)
    # ``True`` → "true", ``False`` → "false" (explicit form,
    # not the int ``"1"`` / ``"0"`` that ``str(bool)``
    # would produce).
    assert msg.data == {"yes": "true", "no": "false"}


def test_build_coerces_uuid_data_payload_to_str(
    notification: Notification, device: Device
) -> None:
    target = uuid.uuid4()
    notification.data_payload = {"notification_id": target}
    builder = FirebaseMessageBuilder()
    msg = builder.build(notification, device)
    assert msg.data == {"notification_id": str(target)}


def test_build_coerces_none_data_payload_to_string(
    notification: Notification, device: Device
) -> None:
    """``None`` becomes ``"None"`` (the ``str()`` coercion)."""
    notification.data_payload = {"missing": None}
    builder = FirebaseMessageBuilder()
    msg = builder.build(notification, device)
    # ``str(None)`` is the literal ``"None"`` — that is
    # the documented behaviour of the coercion; an
    # empty string would be a data-loss surprise.
    assert msg.data == {"missing": "None"}


def test_build_coerces_non_string_keys_to_string(
    notification: Notification, device: Device
) -> None:
    """Non-string keys are coerced via ``str(key)``."""
    notification.data_payload = {1: "one", 2.0: "two"}
    builder = FirebaseMessageBuilder()
    msg = builder.build(notification, device)
    assert msg.data == {"1": "one", "2.0": "two"}


def test_build_android_config_priority_low(
    notification: Notification, device: Device
) -> None:
    notification.priority = Priority.LOW
    msg = FirebaseMessageBuilder().build(notification, device)
    assert msg.android is not None
    assert msg.android.priority == "normal"


def test_build_android_config_priority_normal(
    notification: Notification, device: Device
) -> None:
    notification.priority = Priority.NORMAL
    msg = FirebaseMessageBuilder().build(notification, device)
    assert msg.android is not None
    assert msg.android.priority == "normal"


def test_build_android_config_priority_high(
    notification: Notification, device: Device
) -> None:
    notification.priority = Priority.HIGH
    msg = FirebaseMessageBuilder().build(notification, device)
    assert msg.android is not None
    assert msg.android.priority == "high"


def test_build_android_config_priority_critical(
    notification: Notification, device: Device
) -> None:
    notification.priority = Priority.CRITICAL
    msg = FirebaseMessageBuilder().build(notification, device)
    assert msg.android is not None
    assert msg.android.priority == "high"


def test_build_android_config_ttl(
    notification: Notification, device: Device
) -> None:
    msg = FirebaseMessageBuilder(ttl_seconds=120).build(notification, device)
    assert msg.android is not None
    assert msg.android.ttl == 120


def test_build_android_config_collapse_key(
    notification: Notification, device: Device
) -> None:
    msg = FirebaseMessageBuilder().build(notification, device)
    assert msg.android is not None
    assert msg.android.collapse_key == str(notification.id)


# ---------------------------------------------------------------------------
# Build — validation failures
# ---------------------------------------------------------------------------


def test_build_empty_title_raises(
    notification: Notification, device: Device
) -> None:
    notification.title = "   "
    with pytest.raises(MessageBuildException) as exc_info:
        FirebaseMessageBuilder().build(notification, device)
    assert exc_info.value.code == "empty_title"


def test_build_empty_body_raises(
    notification: Notification, device: Device
) -> None:
    notification.body = ""
    with pytest.raises(MessageBuildException) as exc_info:
        FirebaseMessageBuilder().build(notification, device)
    assert exc_info.value.code == "empty_body"


def test_build_over_long_title_raises(
    notification: Notification, device: Device
) -> None:
    notification.title = "x" * (MAX_TITLE_LENGTH + 1)
    with pytest.raises(MessageBuildException) as exc_info:
        FirebaseMessageBuilder().build(notification, device)
    assert exc_info.value.code == "title_too_long"


def test_build_over_long_body_raises(
    notification: Notification, device: Device
) -> None:
    notification.body = "x" * (MAX_BODY_LENGTH + 1)
    with pytest.raises(MessageBuildException) as exc_info:
        FirebaseMessageBuilder().build(notification, device)
    assert exc_info.value.code == "body_too_long"


def test_build_ios_platform_raises(
    notification: Notification, device: Device
) -> None:
    device.platform = Platform.IOS
    with pytest.raises(MessageBuildException) as exc_info:
        FirebaseMessageBuilder().build(notification, device)
    assert exc_info.value.code == "unsupported_platform"


def test_build_web_platform_raises(
    notification: Notification, device: Device
) -> None:
    device.platform = Platform.WEB
    with pytest.raises(MessageBuildException) as exc_info:
        FirebaseMessageBuilder().build(notification, device)
    assert exc_info.value.code == "unsupported_platform"


def test_build_empty_token_raises(
    notification: Notification, device: Device
) -> None:
    device.device_token = ""
    with pytest.raises(MessageBuildException) as exc_info:
        FirebaseMessageBuilder().build(notification, device)
    assert exc_info.value.code == "empty_device_token"


def test_build_whitespace_only_token_raises(
    notification: Notification, device: Device
) -> None:
    device.device_token = "   "
    with pytest.raises(MessageBuildException) as exc_info:
        FirebaseMessageBuilder().build(notification, device)
    assert exc_info.value.code == "empty_device_token"


# ---------------------------------------------------------------------------
# MessageBuildException
# ---------------------------------------------------------------------------


def test_message_build_exception_default_code() -> None:
    exc = MessageBuildException("oops")
    assert exc.message == "oops"
    assert exc.code == "MessageBuildException"
    assert str(exc) == "oops"


def test_message_build_exception_explicit_code() -> None:
    exc = MessageBuildException("oops", code="empty_title")
    assert exc.code == "empty_title"


def test_message_build_exception_repr() -> None:
    exc = MessageBuildException("oops", code="bad")
    r = repr(exc)
    assert "bad" in r
    assert "oops" in r


# ---------------------------------------------------------------------------
# Strip semantics
# ---------------------------------------------------------------------------


def test_build_strips_surrounding_whitespace_from_title(
    notification: Notification, device: Device
) -> None:
    notification.title = "  Hi  "
    msg = FirebaseMessageBuilder().build(notification, device)
    assert msg.notification is not None
    assert msg.notification.title == "Hi"


def test_build_strips_surrounding_whitespace_from_body(
    notification: Notification, device: Device
) -> None:
    notification.body = "  Body  "
    msg = FirebaseMessageBuilder().build(notification, device)
    assert msg.notification is not None
    assert msg.notification.body == "Body"


def test_build_strips_surrounding_whitespace_from_token(
    notification: Notification, device: Device
) -> None:
    device.device_token = "  token-value  "
    msg = FirebaseMessageBuilder().build(notification, device)
    assert msg.token == "token-value"
