"""Tests for :mod:`app.services.interfaces` — the four domain Protocols.

The Protocols are pure declarations. These tests verify:

* the four Protocols import
* the expected method names exist on each Protocol
* the Protocols are ``runtime_checkable`` so a service can be
  ``isinstance``-tested against its Protocol
* the placeholder service classes (Module 3.1) and the future
  method shape are pinned
"""

from __future__ import annotations

import inspect
import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.delivery_log import DeliveryLog
from app.models.device import Device
from app.models.notification import Notification, NotificationStatus
from app.models.user import User
from app.services.dependencies import (
    DeliveryLogService,
    DeviceService,
    NotificationService,
    UserService,
)
from app.services.interfaces import (
    DeliveryLogServiceProtocol,
    DeviceServiceProtocol,
    NotificationServiceProtocol,
    UserServiceProtocol,
)


# ---------------------------------------------------------------------------
# Import + identity
# ---------------------------------------------------------------------------


def test_all_four_protocols_importable() -> None:
    from app.services import interfaces

    assert hasattr(interfaces, "UserServiceProtocol")
    assert hasattr(interfaces, "DeviceServiceProtocol")
    assert hasattr(interfaces, "NotificationServiceProtocol")
    assert hasattr(interfaces, "DeliveryLogServiceProtocol")


def test_protocols_are_distinct() -> None:
    assert UserServiceProtocol is not DeviceServiceProtocol
    assert DeviceServiceProtocol is not NotificationServiceProtocol
    assert (
        NotificationServiceProtocol is not DeliveryLogServiceProtocol
    )


def test_protocols_are_runtime_checkable() -> None:
    for proto in (
        UserServiceProtocol,
        DeviceServiceProtocol,
        NotificationServiceProtocol,
        DeliveryLogServiceProtocol,
    ):
        # The decorator sets ``_is_runtime_protocol`` on the class.
        assert getattr(proto, "_is_runtime_protocol", False), (
            f"{proto.__name__} must be runtime-checkable"
        )


# ---------------------------------------------------------------------------
# Method shape - declared method names exist on each Protocol
# ---------------------------------------------------------------------------


def test_user_service_protocol_methods() -> None:
    methods = _protocol_methods(UserServiceProtocol)
    assert "create_user" in methods
    assert "get_user_by_id" in methods
    assert "get_user_by_email" in methods
    assert "update_user" in methods
    assert "delete_user" in methods
    assert "list_active_users" in methods
    assert "user_exists" in methods
    assert "count_users" in methods


def test_device_service_protocol_methods() -> None:
    methods = _protocol_methods(DeviceServiceProtocol)
    assert "register_device" in methods
    assert "get_device_by_id" in methods
    assert "get_device_by_token" in methods
    assert "list_user_devices" in methods
    assert "update_device" in methods
    assert "update_device_token" in methods
    assert "update_last_seen" in methods
    assert "activate_device" in methods
    assert "deactivate_device" in methods
    assert "delete_device" in methods
    assert "device_exists" in methods
    assert "count_devices" in methods


def test_notification_service_protocol_methods() -> None:
    methods = _protocol_methods(NotificationServiceProtocol)
    assert "create_notification" in methods
    assert "get_notification_by_id" in methods
    assert "list_user_notifications" in methods
    assert "list_pending_notifications" in methods
    assert "list_scheduled_notifications" in methods
    assert "update_notification" in methods
    assert "update_notification_status" in methods
    assert "cancel_notification" in methods
    assert "expire_notification" in methods
    assert "delete_notification" in methods
    assert "notification_exists" in methods
    assert "count_notifications" in methods


def test_delivery_log_service_protocol_methods() -> None:
    methods = _protocol_methods(DeliveryLogServiceProtocol)
    assert "create_delivery_log" in methods
    assert "get_delivery_log_by_id" in methods
    assert "list_notification_logs" in methods
    assert "list_device_logs" in methods
    assert "list_failed_logs" in methods
    assert "update_delivery_status" in methods
    assert "increment_retry_count" in methods
    assert "mark_sent" in methods
    assert "mark_failed" in methods
    assert "delete_delivery_log" in methods
    assert "delivery_log_exists" in methods
    assert "count_delivery_logs" in methods


# ---------------------------------------------------------------------------
# Method signatures are coroutines
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "proto,method_name",
    [
        (UserServiceProtocol, "create_user"),
        (UserServiceProtocol, "get_user_by_id"),
        (UserServiceProtocol, "get_user_by_email"),
        (UserServiceProtocol, "update_user"),
        (UserServiceProtocol, "delete_user"),
        (UserServiceProtocol, "list_active_users"),
        (UserServiceProtocol, "user_exists"),
        (UserServiceProtocol, "count_users"),
        (DeviceServiceProtocol, "register_device"),
        (DeviceServiceProtocol, "get_device_by_id"),
        (DeviceServiceProtocol, "get_device_by_token"),
        (DeviceServiceProtocol, "list_user_devices"),
        (DeviceServiceProtocol, "update_device"),
        (DeviceServiceProtocol, "update_device_token"),
        (DeviceServiceProtocol, "update_last_seen"),
        (DeviceServiceProtocol, "activate_device"),
        (DeviceServiceProtocol, "deactivate_device"),
        (DeviceServiceProtocol, "delete_device"),
        (DeviceServiceProtocol, "device_exists"),
        (DeviceServiceProtocol, "count_devices"),
        (NotificationServiceProtocol, "create_notification"),
        (NotificationServiceProtocol, "get_notification_by_id"),
        (NotificationServiceProtocol, "list_user_notifications"),
        (NotificationServiceProtocol, "list_pending_notifications"),
        (NotificationServiceProtocol, "list_scheduled_notifications"),
        (NotificationServiceProtocol, "update_notification"),
        (NotificationServiceProtocol, "update_notification_status"),
        (NotificationServiceProtocol, "cancel_notification"),
        (NotificationServiceProtocol, "expire_notification"),
        (NotificationServiceProtocol, "delete_notification"),
        (NotificationServiceProtocol, "notification_exists"),
        (NotificationServiceProtocol, "count_notifications"),
        (DeliveryLogServiceProtocol, "create_delivery_log"),
        (DeliveryLogServiceProtocol, "get_delivery_log_by_id"),
        (DeliveryLogServiceProtocol, "list_notification_logs"),
        (DeliveryLogServiceProtocol, "list_device_logs"),
        (DeliveryLogServiceProtocol, "list_failed_logs"),
        (DeliveryLogServiceProtocol, "update_delivery_status"),
        (DeliveryLogServiceProtocol, "increment_retry_count"),
        (DeliveryLogServiceProtocol, "mark_sent"),
        (DeliveryLogServiceProtocol, "mark_failed"),
        (DeliveryLogServiceProtocol, "delete_delivery_log"),
        (DeliveryLogServiceProtocol, "delivery_log_exists"),
        (DeliveryLogServiceProtocol, "count_delivery_logs"),
    ],
)
def test_protocol_method_is_coroutine(
    proto: type, method_name: str
) -> None:
    method = getattr(proto, method_name, None)
    assert method is not None, f"{proto.__name__} missing {method_name}"
    assert inspect.iscoroutinefunction(method), (
        f"{proto.__name__}.{method_name} must be a coroutine"
    )


# ---------------------------------------------------------------------------
# Placeholder services are concrete classes (not yet the implementations)
# ---------------------------------------------------------------------------


def test_placeholder_services_subclass_base_service() -> None:
    from app.services.base import BaseService

    for cls in (
        UserService,
        DeviceService,
        NotificationService,
        DeliveryLogService,
    ):
        assert issubclass(cls, BaseService), (
            f"{cls.__name__} must subclass BaseService"
        )


def test_placeholder_services_can_be_constructed_with_session() -> None:
    session = MagicMock(spec=AsyncSession)
    for cls in (UserService, DeviceService, NotificationService, DeliveryLogService):
        # No repository: allowed at this stage.
        s = cls(session=session)
        assert s.session is session


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _protocol_methods(proto: type) -> set[str]:
    """Return the set of method names declared on a Protocol.

    ``dir(proto)`` would include ``__init__`` and dunder methods;
    the test for "method is coroutine" already filters those out.
    We keep the raw set here so the test reads naturally.
    """
    return {name for name in dir(proto) if not name.startswith("_")}
