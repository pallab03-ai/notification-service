"""Domain-specific service Protocols."""

from __future__ import annotations

import uuid
from typing import Any, Protocol, runtime_checkable

from app.models.delivery_log import DeliveryLog
from app.models.device import Device
from app.models.notification import Notification, NotificationStatus
from app.models.user import User


@runtime_checkable
class UserServiceProtocol(Protocol):

    async def create_user(
        self,
        *,
        email: str,
        password_hash: str,
        full_name: str | None = None,
    ) -> User:
        """Create a new user from an already-hashed credential."""
        ...

    async def get_user_by_id(self, user_id: uuid.UUID) -> User | None:
        """Return the user with ``user_id``, or ``None``."""
        ...

    async def get_user_by_email(self, email: str) -> User | None:
        """Return the user with ``email``, or ``None``."""
        ...

    async def update_user(
        self,
        user_id: uuid.UUID,
        *,
        email: str | None = None,
        full_name: str | None = None,
        is_active: bool | None = None,
        is_verified: bool | None = None,
    ) -> User:
        """Partially update the user identified by ``user_id``."""
        ...

    async def delete_user(self, user_id: uuid.UUID) -> bool:
        """Soft-delete the user identified by ``user_id``."""
        ...

    async def list_active_users(
        self, *, skip: int = 0, limit: int = 100
    ) -> list[User]:
        """Return a page of active, non-soft-deleted users."""
        ...

    async def user_exists(self, user_id: uuid.UUID) -> bool:
        """Return ``True`` if a non-soft-deleted user with ``user_id`` exists."""
        ...

    async def count_users(self) -> int:
        """Return the total number of users (including soft-deleted)."""
        ...





@runtime_checkable
class DeviceServiceProtocol(Protocol):

    async def register_device(
        self,
        *,
        user_id: uuid.UUID,
        device_token: str,
        platform: Any,
        device_name: str | None = None,
        device_model: str | None = None,
        os_version: str | None = None,
        app_version: str | None = None,
    ) -> Device:
        """Register a new device (or return the existing one for the token)."""
        ...

    async def get_device_by_id(
        self, device_id: uuid.UUID
    ) -> Device | None:
        """Return the device with ``device_id``, or ``None``."""
        ...

    async def get_device_by_token(
        self, device_token: str
    ) -> Device | None:
        """Return the device with ``device_token``, or ``None``."""
        ...

    async def list_user_devices(
        self,
        user_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[Device]:
        """Return every non-soft-deleted device owned by ``user_id``."""
        ...

    async def update_device(
        self,
        device_id: uuid.UUID,
        *,
        device_name: str | None = None,
        device_model: str | None = None,
        os_version: str | None = None,
        app_version: str | None = None,
        is_active: bool | None = None,
    ) -> Device:
        """Partially update the device identified by ``device_id``."""
        ...

    async def update_device_token(
        self, device_id: uuid.UUID, new_token: str
    ) -> Device:
        """Rotate the device's push token, updating ``last_seen``."""
        ...

    async def update_last_seen(
        self, device_id: uuid.UUID
    ) -> Device:
        """Bump the device's ``last_seen`` to the current UTC time."""
        ...

    async def activate_device(
        self, device_id: uuid.UUID
    ) -> Device:
        """Mark the device as active (eligible to receive pushes)."""
        ...

    async def deactivate_device(
        self, device_id: uuid.UUID
    ) -> Device:
        """Mark the device as inactive (not eligible to receive pushes)."""
        ...

    async def delete_device(
        self, device_id: uuid.UUID
    ) -> bool:
        """Soft-delete the device identified by ``device_id``."""
        ...

    async def device_exists(
        self, device_id: uuid.UUID
    ) -> bool:
        """Return ``True`` if a non-soft-deleted device with ``device_id`` exists."""
        ...

    async def count_devices(self) -> int:
        """Return the total number of devices (including soft-deleted)."""
        ...





@runtime_checkable
class NotificationServiceProtocol(Protocol):

    async def create_notification(
        self,
        *,
        user_id: uuid.UUID,
        title: str,
        body: str,
        notification_type: Any,
        priority: Any,
        data_payload: dict[str, Any] | None = None,
        scheduled_at: Any = None,
        expires_at: Any = None,
    ) -> Notification:
        """Create a new push-notification request."""
        ...

    async def get_notification_by_id(
        self, notification_id: uuid.UUID
    ) -> Notification | None:
        """Return the notification with ``notification_id``, or ``None``."""
        ...

    async def list_user_notifications(
        self,
        user_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[Notification]:
        """Return every non-soft-deleted notification addressed to ``user_id``."""
        ...

    async def list_pending_notifications(
        self, *, skip: int = 0, limit: int = 100
    ) -> list[Notification]:
        """Return non-soft-deleted notifications whose status is :attr:`PENDING`."""
        ...

    async def list_scheduled_notifications(
        self,
        *,
        before: Any = None,
        skip: int = 0,
        limit: int = 100,
    ) -> list[Notification]:
        """Return non-soft-deleted notifications due before ``before``."""
        ...

    async def update_notification(
        self,
        notification_id: uuid.UUID,
        *,
        title: str | None = None,
        body: str | None = None,
        data_payload: dict[str, Any] | None = None,
        priority: Any = None,
        scheduled_at: Any = None,
        expires_at: Any = None,
    ) -> Notification:
        """Partially update the notification identified by ``notification_id``."""
        ...

    async def update_notification_status(
        self,
        notification_id: uuid.UUID,
        new_status: NotificationStatus,
    ) -> Notification:
        """Transition a notification to ``new_status`` (state-machine enforced)."""
        ...

    async def cancel_notification(
        self, notification_id: uuid.UUID
    ) -> Notification:
        """Cancel a PENDING or QUEUED notification."""
        ...

    async def expire_notification(
        self, notification_id: uuid.UUID
    ) -> Notification:
        """Expire a PENDING or QUEUED notification."""
        ...

    async def delete_notification(
        self, notification_id: uuid.UUID
    ) -> bool:
        """Soft-delete the notification identified by ``notification_id``."""
        ...

    async def notification_exists(
        self, notification_id: uuid.UUID
    ) -> bool:
        """Return ``True`` if a non-soft-deleted notification with ``notification_id`` exists."""
        ...

    async def count_notifications(self) -> int:
        """Return the total number of notifications (including soft-deleted)."""
        ...





@runtime_checkable
class DeliveryLogServiceProtocol(Protocol):

    async def create_delivery_log(
        self,
        *,
        notification_id: uuid.UUID,
        device_id: uuid.UUID,
        status: Any = ...,
        retry_count: int = 0,
        provider_message_id: str | None = None,
        provider_name: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> DeliveryLog:
        """Create a new delivery-attempt record."""
        ...

    async def get_delivery_log_by_id(
        self, delivery_log_id: uuid.UUID
    ) -> DeliveryLog | None:
        """Return the delivery log with ``delivery_log_id``, or ``None``."""
        ...

    async def list_notification_logs(
        self,
        notification_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[DeliveryLog]:
        """Return every non-soft-deleted log for ``notification_id``."""
        ...

    async def list_device_logs(
        self,
        device_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[DeliveryLog]:
        """Return every non-soft-deleted log targeting ``device_id``."""
        ...

    async def list_user_delivery_logs(
        self,
        user_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[DeliveryLog]:
        """Return every non-soft-deleted log for notifications owned by ``user_id``."""
        ...

    async def list_failed_logs(
        self, *, skip: int = 0, limit: int = 100
    ) -> list[DeliveryLog]:
        """Return non-soft-deleted logs whose status is a failure state."""
        ...

    async def update_delivery_status(
        self,
        delivery_log_id: uuid.UUID,
        new_status: Any,
    ) -> DeliveryLog:
        """Transition a delivery log to ``new_status`` (state-machine enforced)."""
        ...

    async def increment_retry_count(
        self, delivery_log_id: uuid.UUID
    ) -> DeliveryLog:
        """Bump ``retry_count`` by one, raising if it would exceed the configured cap."""
        ...

    async def mark_sent(
        self,
        delivery_log_id: uuid.UUID,
        *,
        provider_message_id: str | None = None,
        provider_name: str | None = None,
    ) -> DeliveryLog:
        """Mark the log as SENT and stamp the provider response fields."""
        ...

    async def mark_failed(
        self,
        delivery_log_id: uuid.UUID,
        *,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> DeliveryLog:
        """Mark the log as FAILED and stamp the error fields."""
        ...

    async def delete_delivery_log(
        self, delivery_log_id: uuid.UUID
    ) -> bool:
        """Soft-delete the delivery log identified by ``delivery_log_id``."""
        ...

    async def delivery_log_exists(
        self, delivery_log_id: uuid.UUID
    ) -> bool:
        """Return ``True`` if a non-soft-deleted log with ``delivery_log_id`` exists."""
        ...

    async def count_delivery_logs(self) -> int:
        """Return the total number of delivery logs (including soft-deleted)."""
        ...
