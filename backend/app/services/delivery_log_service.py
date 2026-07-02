"""Delivery-attempt business logic."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.models.delivery_log import DeliveryLog, DeliveryStatus
from app.repositories.delivery_log_repository import DeliveryLogRepository
from app.services.base import BaseService
from app.services.exceptions import (
    ConflictException,
    InfrastructureException,
    NotFoundException,
    ValidationException,
)



MAX_RETRY_COUNT: int = 5


_PROVIDER_NAME_MAX_LENGTH: int = 50


_PROVIDER_MESSAGE_ID_MAX_LENGTH: int = 512


_ERROR_CODE_MAX_LENGTH: int = 100


_ALLOWED_TRANSITIONS: dict[DeliveryStatus, frozenset[DeliveryStatus]] = {
    DeliveryStatus.PENDING: frozenset(
        {DeliveryStatus.SENT, DeliveryStatus.FAILED}
    ),
    DeliveryStatus.FAILED: frozenset({DeliveryStatus.RETRIED}),
    DeliveryStatus.RETRIED: frozenset(
        {
            DeliveryStatus.SENT,
            DeliveryStatus.FAILED,
            DeliveryStatus.INVALID_TOKEN,
            DeliveryStatus.TIMEOUT,
            DeliveryStatus.EXPIRED,
        }
    ),
    DeliveryStatus.SENT: frozenset(),
    DeliveryStatus.INVALID_TOKEN: frozenset(),
    DeliveryStatus.TIMEOUT: frozenset(),
    DeliveryStatus.EXPIRED: frozenset(),
}


class DeliveryLogService(BaseService[DeliveryLog]):


    model = DeliveryLog  # type: ignore[assignment]

    # Command-pattern entry point (kept from BaseService)

    async def execute(self, *args: Any, **kwargs: Any) -> Any:  

        raise NotImplementedError(
            "DeliveryLogService.execute is the abstract command-pattern seam. "
            "Use the typed methods (create_delivery_log, get_delivery_log_by_id, ...)."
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
        self, delivery_log_id: uuid.UUID
    ) -> DeliveryLog:
        """Return the live (non-soft-deleted) log, or raise NotFoundException."""
        log = await self._repository.get_by_id(delivery_log_id)
        if log is None or log.is_deleted:
            raise NotFoundException(
                f"Delivery log {delivery_log_id} not found",
                code="delivery_log_not_found",
            )
        return log

    @staticmethod
    def _validate_optional_text(
        value: str | None,
        *,
        name: str,
        max_length: int,
    ) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValidationException(
                f"{name} must be a string", code=f"invalid_{name}"
            )
        if len(value) > max_length:
            raise ValidationException(
                f"{name} must be at most {max_length} characters",
                code=f"{name}_too_long",
            )
        return value

    @staticmethod
    def _validate_retry_count(value: int) -> int:
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValidationException(
                "retry_count must be an integer", code="invalid_retry_count"
            )
        if value < 0:
            raise ValidationException(
                "retry_count must be >= 0",
                code="invalid_retry_count",
            )
        if value > MAX_RETRY_COUNT:
            raise ValidationException(
                f"retry_count must not exceed {MAX_RETRY_COUNT}",
                code="retry_limit_exceeded",
            )
        return value

    # Create

    async def create_delivery_log(
        self,
        *,
        notification_id: uuid.UUID,
        device_id: uuid.UUID,
        status: DeliveryStatus = ...,
        retry_count: int = 0,
        provider_message_id: str | None = None,
        provider_name: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> DeliveryLog:
       
        self._require_uuid(notification_id, name="notification_id")
        self._require_uuid(device_id, name="device_id")
        # Sentinel ``...`` → PENDING; explicit value → validate.
        if status is ...:
            status = DeliveryStatus.PENDING
        elif not isinstance(status, DeliveryStatus):
            raise ValidationException(
                f"status must be a DeliveryStatus member, got {status!r}",
                code="invalid_status",
            )
        self._validate_retry_count(retry_count)
        self._validate_optional_text(
            provider_name,
            name="provider_name",
            max_length=_PROVIDER_NAME_MAX_LENGTH,
        )
        self._validate_optional_text(
            provider_message_id,
            name="provider_message_id",
            max_length=_PROVIDER_MESSAGE_ID_MAX_LENGTH,
        )
        self._validate_optional_text(
            error_code, name="error_code", max_length=_ERROR_CODE_MAX_LENGTH
        )

        log = DeliveryLog(
            notification_id=notification_id,
            device_id=device_id,
            status=status,
            retry_count=retry_count,
            provider_message_id=provider_message_id,
            provider_name=provider_name,
            error_code=error_code,
            error_message=error_message,
        )
        try:
            return await self._repository.create(log)
        except IntegrityError as exc:
            await self.rollback()
           
            raise ConflictException(
                "notification_id or device_id does not match a known row",
                code="unknown_notification_or_device",
            ) from exc
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during delivery-log creation",
                code="db_error_create_delivery_log",
            ) from exc

    # Read

    async def get_delivery_log_by_id(
        self, delivery_log_id: uuid.UUID
    ) -> DeliveryLog | None:
       
        self._require_uuid(delivery_log_id, name="delivery_log_id")
        log = await self._repository.get_by_id(delivery_log_id)
        if log is None or log.is_deleted:
            return None
        return log

    async def list_notification_logs(
        self,
        notification_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[DeliveryLog]:
        
        self._require_uuid(notification_id, name="notification_id")
        if skip < 0:
            raise ValidationException(
                "skip must be >= 0", code="invalid_skip"
            )
        if limit <= 0:
            raise ValidationException(
                "limit must be > 0", code="invalid_limit"
            )
        logs = await self._repository.get_by_notification(
            notification_id, skip=skip, limit=limit
        )
        return [l for l in logs if not l.is_deleted]

    async def list_device_logs(
        self,
        device_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[DeliveryLog]:
        
        self._require_uuid(device_id, name="device_id")
        if skip < 0:
            raise ValidationException(
                "skip must be >= 0", code="invalid_skip"
            )
        if limit <= 0:
            raise ValidationException(
                "limit must be > 0", code="invalid_limit"
            )
        logs = await self._repository.get_by_device(
            device_id, skip=skip, limit=limit
        )
        return [l for l in logs if not l.is_deleted]

    async def list_user_delivery_logs(
        self,
        user_id: uuid.UUID,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[DeliveryLog]:
       
        self._require_uuid(user_id, name="user_id")
        if skip < 0:
            raise ValidationException(
                "skip must be >= 0", code="invalid_skip"
            )
        if limit <= 0:
            raise ValidationException(
                "limit must be > 0", code="invalid_limit"
            )
        logs = await self._repository.get_by_user(
            user_id, skip=skip, limit=limit
        )
        return [l for l in logs if not l.is_deleted]

    async def list_failed_logs(
        self, *, skip: int = 0, limit: int = 100
    ) -> list[DeliveryLog]:
       
        if skip < 0:
            raise ValidationException(
                "skip must be >= 0", code="invalid_skip"
            )
        if limit <= 0:
            raise ValidationException(
                "limit must be > 0", code="invalid_limit"
            )
        logs = await self._repository.list_failed(skip=skip, limit=limit)
        return [l for l in logs if not l.is_deleted]

    async def delivery_log_exists(
        self, delivery_log_id: uuid.UUID
    ) -> bool:
        
        self._require_uuid(delivery_log_id, name="delivery_log_id")
        log = await self._repository.get_by_id(delivery_log_id)
        return log is not None and not log.is_deleted

    async def count_delivery_logs(self) -> int:
        
        return await self._repository.count()

    # Update

    async def update_delivery_status(
        self,
        delivery_log_id: uuid.UUID,
        new_status: DeliveryStatus,
    ) -> DeliveryLog:
        
        self._require_uuid(delivery_log_id, name="delivery_log_id")
        if not isinstance(new_status, DeliveryStatus):
            raise ValidationException(
                f"new_status must be a DeliveryStatus member, "
                f"got {new_status!r}",
                code="invalid_status",
            )

        log = await self._require_live(delivery_log_id)
        current = log.status
        allowed = _ALLOWED_TRANSITIONS.get(current, frozenset())
        if new_status not in allowed:
            raise ValidationException(
                f"Invalid status transition: {current.value} -> {new_status.value}",
                code="invalid_status_transition",
            )

        log.status = new_status
        try:
            await self.flush()
            await self.refresh(log)
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during status update",
                code="db_error_update_status",
            ) from exc
        return log

    async def increment_retry_count(
        self, delivery_log_id: uuid.UUID
    ) -> DeliveryLog:
        
        self._require_uuid(delivery_log_id, name="delivery_log_id")
        log = await self._require_live(delivery_log_id)
        if log.retry_count >= MAX_RETRY_COUNT:
            raise ValidationException(
                f"retry_count is already at the maximum ({MAX_RETRY_COUNT}); "
                "no further retries are allowed",
                code="retry_limit_exceeded",
            )
        try:
            updated = await self._repository.increment_retry(
                delivery_log_id
            )
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during retry-count increment",
                code="db_error_increment_retry",
            ) from exc
        if updated is None:
            # Race: the log was deleted between the live check
            # and the increment.
            raise NotFoundException(
                f"Delivery log {delivery_log_id} not found",
                code="delivery_log_not_found",
            )
        return updated

    async def mark_sent(
        self,
        delivery_log_id: uuid.UUID,
        *,
        provider_message_id: str | None = None,
        provider_name: str | None = None,
    ) -> DeliveryLog:
        
        self._require_uuid(delivery_log_id, name="delivery_log_id")
        self._validate_optional_text(
            provider_name,
            name="provider_name",
            max_length=_PROVIDER_NAME_MAX_LENGTH,
        )
        self._validate_optional_text(
            provider_message_id,
            name="provider_message_id",
            max_length=_PROVIDER_MESSAGE_ID_MAX_LENGTH,
        )

        log = await self._require_live(delivery_log_id)
        current = log.status
        if DeliveryStatus.SENT not in _ALLOWED_TRANSITIONS.get(
            current, frozenset()
        ):
            raise ValidationException(
                f"Cannot mark a log in status {current.value!r} as SENT",
                code="invalid_status_transition",
            )

        log.status = DeliveryStatus.SENT
        log.delivered_at = datetime.now(timezone.utc)
        if provider_message_id is not None:
            log.provider_message_id = provider_message_id
        if provider_name is not None:
            log.provider_name = provider_name
        try:
            await self.flush()
            await self.refresh(log)
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during mark-sent",
                code="db_error_mark_sent",
            ) from exc
        return log

    async def mark_failed(
        self,
        delivery_log_id: uuid.UUID,
        *,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> DeliveryLog:
        
        self._require_uuid(delivery_log_id, name="delivery_log_id")
        self._validate_optional_text(
            error_code, name="error_code", max_length=_ERROR_CODE_MAX_LENGTH
        )

        log = await self._require_live(delivery_log_id)
        current = log.status
        if DeliveryStatus.FAILED not in _ALLOWED_TRANSITIONS.get(
            current, frozenset()
        ):
            raise ValidationException(
                f"Cannot mark a log in status {current.value!r} as FAILED",
                code="invalid_status_transition",
            )

        log.status = DeliveryStatus.FAILED
        log.attempted_at = datetime.now(timezone.utc)
        if error_code is not None:
            log.error_code = error_code
        if error_message is not None:
            log.error_message = error_message
        try:
            await self.flush()
            await self.refresh(log)
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during mark-failed",
                code="db_error_mark_failed",
            ) from exc
        return log

    # Delete

    async def delete_delivery_log(
        self, delivery_log_id: uuid.UUID
    ) -> bool:
       
        self._require_uuid(delivery_log_id, name="delivery_log_id")
        log = await self._repository.get_by_id(delivery_log_id)
        if log is None or log.is_deleted:
            return False
        try:
            await self._repository.soft_delete(delivery_log_id)
        except SQLAlchemyError as exc:
            await self.rollback()
            raise InfrastructureException(
                "Database error during delivery-log delete",
                code="db_error_delete_delivery_log",
            ) from exc
        return True
