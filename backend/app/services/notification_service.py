"""Notification-domain business logic."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.models.notification import (
    Notification,
    NotificationStatus,
    NotificationType,
    Priority,
)
from app.repositories.notification_repository import NotificationRepository
from app.services.base import BaseService
from app.services.exceptions import (
    ConflictException,
    InfrastructureException,
    NotFoundException,
    ValidationException,
)



_ALLOWED_TRANSITIONS: dict[NotificationStatus, frozenset[NotificationStatus]] = {
    NotificationStatus.PENDING: frozenset({NotificationStatus.QUEUED}),
    NotificationStatus.QUEUED: frozenset({NotificationStatus.PROCESSING}),
    NotificationStatus.PROCESSING: frozenset(
        {NotificationStatus.COMPLETED, NotificationStatus.FAILED}
    ),
    NotificationStatus.COMPLETED: frozenset(),
    NotificationStatus.FAILED: frozenset(),
    NotificationStatus.CANCELLED: frozenset(),
}

_CANCELLABLE_STATES: frozenset[NotificationStatus] = frozenset(
    {NotificationStatus.PENDING, NotificationStatus.QUEUED}
)


class NotificationService(BaseService[Notification]):


    model = Notification  

    async def execute(self, *args: Any, **kwargs: Any) -> Any:  
        
        raise NotImplementedError(
            "NotificationService.execute is the abstract command-pattern seam. "
            "Use the typed methods (create_notification, get_notification_by_id, ...)."
        )

    # Helpers

    @staticmethod
    def _require_uuid(value: Any, *, name: str) -> uuid.UUID:
        if not isinstance(value, uuid.UUID):
            raise ValidationException(
                f"{name} must be a UUID", code=f"invalid_{name}"
            )
        return value

    async def _require_live(
        self, notification_id: uuid.UUID
    ) -> Notification:

        notification = await self._repository.get_by_id(notification_id)
        if notification is None or notification.is_deleted:
            raise NotFoundException(
                f"Notification {notification_id} not found",
                code="notification_not_found",
            )
        return notification

    @staticmethod
    def _validate_text(value: str, *, name: str) -> str:
        stripped = (value or "").strip()
        if not stripped:
            raise ValidationException(
                f"{name} must not be empty", code=f"empty_{name}"
            )
        return stripped

    @staticmethod
    def _coerce_utc(value: datetime) -> datetime:

        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    @classmethod
    def _validate_schedule(
        cls,
        scheduled_at: datetime | None,
        expires_at: datetime | None,
    ) -> tuple[datetime | None, datetime | None]:
       
        if scheduled_at is not None:
            scheduled_at = cls._coerce_utc(scheduled_at)
            if scheduled_at < datetime.now(timezone.utc):
                raise ValidationException(
                    "scheduled_at must not be before the current UTC time",
                    code="scheduled_at_in_past",
                )
        if expires_at is not None and scheduled_at is not None:
            expires_at = cls._coerce_utc(expires_at)
            if expires_at <= scheduled_at:
                raise ValidationException(
                    "expires_at must be greater than scheduled_at",
                    code="expires_at_before_scheduled_at",
                )
        return scheduled_at, expires_at

    # Create

    async def create_notification(
        self,
        *,
        user_id: uuid.UUID,
        title: str,
        body: str,
        notification_type: NotificationType,
        priority: Priority,
        data_payload: dict[str, Any] | None = None,
        scheduled_at: datetime | None = None,
        expires_at: datetime | None = None,
    ) -> Notification:
       
        self._require_uuid(user_id, name="user_id")
        title = title.strip()
        body = body.strip()
        # Silent push: data_payload without title/body is valid
        if not title and not body and not data_payload:
            raise ValidationException(
                "title, body, or data_payload must be provided", code="empty_notification"
            )
        if not isinstance(notification_type, NotificationType):
            raise ValidationException(
                f"notification_type must be a NotificationType member, "
                f"got {notification_type!r}",
                code="invalid_notification_type",
            )
        if not isinstance(priority, Priority):
            raise ValidationException(
                f"priority must be a Priority member, got {priority!r}",
                code="invalid_priority",
            )
        scheduled_at, expires_at = self._validate_schedule(
            scheduled_at, expires_at
        )

        notification = Notification(
            user_id=user_id,
            title=title,
            body=body,
            notification_type=notification_type,
            priority=priority,
            data_payload=data_payload if data_payload is not None else {},
            scheduled_at=scheduled_at,
            expires_at=expires_at,
        )
        try:
            return await self._repository.create(notification)
        except IntegrityError as exc:
            await self.rollback()
           
            raise ConflictException(
                f"user_id {user_id!r} does not match a known user",
                code="unknown_user",
            ) from exc
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during notification creation",
                code="db_error_create_notification",
            ) from exc

    # Read

    async def get_notification_by_id(
        self, notification_id: uuid.UUID
    ) -> Notification | None:
        """Return the notification with ``notification_id``, or ``None``.

        Soft-deleted notifications are treated as not-found.
        """
        self._require_uuid(notification_id, name="notification_id")
        notification = await self._repository.get_by_id(notification_id)
        if notification is None or notification.is_deleted:
            return None
        return notification

    async def list_user_notifications(
        self,
        user_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[Notification]:
        """Return a page of non-soft-deleted notifications addressed to ``user_id``."""
        self._require_uuid(user_id, name="user_id")
        if skip < 0:
            raise ValidationException(
                "skip must be >= 0", code="invalid_skip"
            )
        if limit <= 0:
            raise ValidationException(
                "limit must be > 0", code="invalid_limit"
            )
        notifications = await self._repository.get_by_user(
            user_id, skip=skip, limit=limit
        )
        return [n for n in notifications if not n.is_deleted]

    async def list_pending_notifications(
        self, *, skip: int = 0, limit: int = 100
    ) -> list[Notification]:
        """Return a page of non-soft-deleted PENDING notifications."""
        if skip < 0:
            raise ValidationException(
                "skip must be >= 0", code="invalid_skip"
            )
        if limit <= 0:
            raise ValidationException(
                "limit must be > 0", code="invalid_limit"
            )
        notifications = await self._repository.list_pending(
            skip=skip, limit=limit
        )
        return [n for n in notifications if not n.is_deleted]

    async def list_scheduled_notifications(
        self,
        *,
        before: datetime | None = None,
        skip: int = 0,
        limit: int = 100,
    ) -> list[Notification]:
        
        if skip < 0:
            raise ValidationException(
                "skip must be >= 0", code="invalid_skip"
            )
        if limit <= 0:
            raise ValidationException(
                "limit must be > 0", code="invalid_limit"
            )
        notifications = await self._repository.list_scheduled(
            before=before, skip=skip, limit=limit
        )
        return [n for n in notifications if not n.is_deleted]

    async def notification_exists(
        self, notification_id: uuid.UUID
    ) -> bool:
        """Return ``True`` if a non-soft-deleted notification with ``notification_id`` exists."""
        self._require_uuid(notification_id, name="notification_id")
        notification = await self._repository.get_by_id(notification_id)
        return notification is not None and not notification.is_deleted

    async def count_notifications(self) -> int:
       
        return await self._repository.count()

    # Update

    async def update_notification(
        self,
        notification_id: uuid.UUID,
        *,
        title: str | None = None,
        body: str | None = None,
        data_payload: dict[str, Any] | None = None,
        priority: Priority | None = None,
        scheduled_at: datetime | None = ...,
        expires_at: datetime | None = ...,
    ) -> Notification:
       
        self._require_uuid(notification_id, name="notification_id")
        notification = await self._require_live(notification_id)

        if title is not None:
            notification.title = self._validate_text(title, name="title")
        if body is not None:
            notification.body = self._validate_text(body, name="body")
        if data_payload is not None:
            notification.data_payload = data_payload
        if priority is not None and not isinstance(priority, Priority):
            raise ValidationException(
                f"priority must be a Priority member, got {priority!r}",
                code="invalid_priority",
            )
        if priority is not None:
            notification.priority = priority

       
        if scheduled_at is not ...:
            notification.scheduled_at = scheduled_at
        if expires_at is not ...:
            notification.expires_at = expires_at

      
        notification.scheduled_at, notification.expires_at = (
            self._validate_schedule(
                notification.scheduled_at, notification.expires_at
            )
        )

        try:
            await self.flush()
            await self.refresh(notification)
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during notification update",
                code="db_error_update_notification",
            ) from exc
        return notification

    async def update_notification_status(
        self,
        notification_id: uuid.UUID,
        new_status: NotificationStatus,
    ) -> Notification:
       
        self._require_uuid(notification_id, name="notification_id")
        if not isinstance(new_status, NotificationStatus):
            raise ValidationException(
                f"new_status must be a NotificationStatus member, "
                f"got {new_status!r}",
                code="invalid_status",
            )

        notification = await self._require_live(notification_id)
        current = notification.status
        allowed = _ALLOWED_TRANSITIONS.get(current, frozenset())
        if new_status not in allowed:
            raise ValidationException(
                f"Invalid status transition: {current.value} -> {new_status.value}",
                code="invalid_status_transition",
            )

        notification.status = new_status
        try:
            await self.flush()
            await self.refresh(notification)
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during status update",
                code="db_error_update_status",
            ) from exc
        return notification

    # Cancel / Expire

    async def cancel_notification(
        self, notification_id: uuid.UUID
    ) -> Notification:
        
        self._require_uuid(notification_id, name="notification_id")
        notification = await self._require_live(notification_id)
        if notification.status not in _CANCELLABLE_STATES:
            raise ValidationException(
                f"Cannot cancel a notification in status {notification.status.value!r}",
                code="not_cancellable",
            )
        notification.status = NotificationStatus.CANCELLED
        try:
            await self.flush()
            await self.refresh(notification)
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during notification cancel",
                code="db_error_cancel_notification",
            ) from exc
        return notification

    async def expire_notification(
        self, notification_id: uuid.UUID
    ) -> Notification:
        
        self._require_uuid(notification_id, name="notification_id")
        notification = await self._require_live(notification_id)
        if notification.status not in _CANCELLABLE_STATES:
            raise ValidationException(
                f"Cannot expire a notification in status {notification.status.value!r}",
                code="not_expirable",
            )
        notification.status = NotificationStatus.FAILED
        try:
            await self.flush()
            await self.refresh(notification)
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during notification expire",
                code="db_error_expire_notification",
            ) from exc
        return notification

    # Delete

    async def delete_notification(
        self, notification_id: uuid.UUID
    ) -> bool:
        
        self._require_uuid(notification_id, name="notification_id")
        notification = await self._repository.get_by_id(notification_id)
        if notification is None or notification.is_deleted:
            return False
        try:
            await self._repository.soft_delete(notification_id)
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during notification delete",
                code="db_error_delete_notification",
            ) from exc
        return True
