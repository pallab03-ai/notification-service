"""Notification delivery engine."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy.exc import SQLAlchemyError

from app.models.delivery_log import DeliveryStatus
from app.models.notification import NotificationStatus
from app.services.exceptions import NotFoundException, ValidationException
from app.workers.message_builder import MessageBuildException

if TYPE_CHECKING:
    import uuid

    from app.integrations.firebase_client import FirebaseClient
    from app.models.device import Device
    from app.models.notification import Notification
    from app.services.delivery_log_service import DeliveryLogService
    from app.services.device_service import DeviceService
    from app.services.notification_service import NotificationService
    from app.workers.message_builder import FirebaseMessageBuilder
    from app.workers.retry_policy import RetryPolicy

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DeliveryResult:
    """Immutable summary of one delivery pass (status: delivered / partial / failed / skipped / not_found / not_processable)."""

    notification_id: uuid.UUID
    success_count: int
    failure_count: int
    invalid_tokens: list[uuid.UUID] = field(default_factory=list)
    message_ids: list[str] = field(default_factory=list)
    status: str = "delivered"
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly dict (UUIDs and datetimes as strings)."""
        return {
            "notification_id": str(self.notification_id),
            "success_count": self.success_count,
            "failure_count": self.failure_count,
            "invalid_tokens": [str(t) for t in self.invalid_tokens],
            "message_ids": list(self.message_ids),
            "status": self.status,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat(),
        }


class DeliveryException(Exception):  # noqa: N818
    """A delivery pass failed in a way the engine could not record (DB / Firebase init / status-transition failures)."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(code={self.code!r}, message={self.message!r})"


class RetryExceededException(DeliveryException):
    """The retry budget for this delivery is exhausted."""

    def __init__(self, message: str, *, code: str | None = "retry_exceeded") -> None:
        super().__init__(message, code=code)


#: Set of notification statuses the engine refuses to drive.
_PROCESSABLE_STATES: frozenset[NotificationStatus] = frozenset({NotificationStatus.QUEUED})


class NotificationDeliveryEngine:
    """The single object the Celery worker composes for one delivery pass."""

    def __init__(
        self,
        *,
        notification_service: NotificationService,
        device_service: DeviceService,
        delivery_log_service: DeliveryLogService,
        firebase_client: FirebaseClient,
        message_builder: FirebaseMessageBuilder,
        retry_policy: RetryPolicy,
    ) -> None:
        self._notifications = notification_service
        self._devices = device_service
        self._logs = delivery_log_service
        self._firebase = firebase_client
        self._builder = message_builder
        self._retry = retry_policy

    # ponytail: the method is intentionally long — it implements the full state-machine flow the spec requires.
    async def deliver(  # noqa: PLR0912
        self,
        *,
        notification_id: uuid.UUID,
        task_id: str,
        queue: str,
        attempt: int = 0,
    ) -> DeliveryResult:
        """Run one delivery pass for ``notification_id`` (returns ``DeliveryResult`` for every outcome; raises ``DeliveryException`` for engine-level failures)."""
        started_at = datetime.now(UTC)
        log_extra = {
            "notification_id": str(notification_id),
            "task_id": task_id,
            "queue": queue,
            "attempt": attempt,
        }
        logger.info("delivery_start", extra=log_extra)

        notification = await self._notifications.get_notification_by_id(notification_id)
        if notification is None:
            logger.warning("delivery_notification_missing", extra=log_extra)
            return self._result(notification_id=notification_id, status="not_found", started_at=started_at)

        if notification.status not in _PROCESSABLE_STATES:
            logger.info(
                "delivery_notification_not_processable",
                extra={**log_extra, "status": notification.status.value},
            )
            return self._result(notification_id=notification_id, status="not_processable", started_at=started_at)

        try:
            notification = await self._notifications.update_notification_status(
                notification_id, NotificationStatus.PROCESSING
            )
        except (ValidationException, NotFoundException) as exc:
            raise DeliveryException(
                f"Failed to transition notification to PROCESSING: {exc}",
                code="status_transition_failed",
            ) from exc
        except SQLAlchemyError as exc:
            raise DeliveryException(
                "Database error during PROCESSING transition",
                code="db_error_processing",
            ) from exc

        all_devices = await self._devices.list_user_devices(notification.user_id, limit=1000)
        target_devices, skipped_inactive, skipped_duplicate = self._filter_devices(all_devices)
        for device in skipped_inactive:
            logger.info("delivery_device_inactive", extra={**log_extra, "device_id": str(device.id)})
        for device in skipped_duplicate:
            await self._record_skipped(notification_id=notification_id, device=device, reason="duplicate_token")
        invalid_token_ids: list[uuid.UUID] = [d.id for d in skipped_duplicate]

        success_count = 0
        failure_count = 0
        message_ids: list[str] = []
        for device in target_devices:
            ok, message_id, _exc = await self._send_one(
                notification=notification, device=device, attempt=attempt
            )
            if ok:
                success_count += 1
                if message_id is not None:
                    message_ids.append(message_id)
            else:
                failure_count += 1

        # mixed deliveries still end COMPLETED — the user did receive it on at least one device.
        if failure_count == 0 and success_count > 0:
            final_status, overall = NotificationStatus.COMPLETED, "delivered"
        elif success_count == 0 and failure_count > 0:
            final_status, overall = NotificationStatus.FAILED, "failed"
        elif success_count == 0 and failure_count == 0:
            final_status, overall = NotificationStatus.COMPLETED, "skipped"
        else:
            final_status, overall = NotificationStatus.COMPLETED, "partial"

        try:
            await self._notifications.update_notification_status(notification_id, final_status)
        except (ValidationException, NotFoundException) as exc:
            raise DeliveryException(
                f"Failed to transition notification to {final_status.value}: {exc}",
                code="status_transition_failed",
            ) from exc
        except SQLAlchemyError as exc:
            raise DeliveryException(
                f"Database error during {final_status.value} transition",
                code="db_error_terminal_transition",
            ) from exc

        result = self._result(
            notification_id=notification_id,
            status=overall,
            success_count=success_count,
            failure_count=failure_count,
            invalid_tokens=invalid_token_ids,
            message_ids=message_ids,
            started_at=started_at,
        )
        logger.info(
            "delivery_end",
            extra={**log_extra, "status": overall, "success_count": success_count, "failure_count": failure_count},
        )
        return result

    @staticmethod
    def _filter_devices(
        devices: list[Device],
    ) -> tuple[list[Device], list[Device], list[Device]]:
        """Split ``devices`` into ``(active, inactive, duplicate)``; duplicates de-duped by ``device_token`` (first wins)."""
        active: list[Device] = []
        inactive: list[Device] = []
        duplicate: list[Device] = []
        seen_tokens: set[str] = set()
        for device in devices:
            if not device.is_active:
                inactive.append(device)
                continue
            token = (device.device_token or "").strip()
            if not token or token in seen_tokens:
                # empty token treated as inactive; duplicate tokens are recorded as skips
                (inactive if not token else duplicate).append(device)
                continue
            seen_tokens.add(token)
            active.append(device)
        return active, inactive, duplicate

    async def _send_one(
        self,
        *,
        notification: Notification,
        device: Device,
        attempt: int,
    ) -> tuple[bool, str | None, BaseException | None]:
        """Send to a single device, recording the DeliveryLog."""
        log_extra = {
            "notification_id": str(notification.id),
            "device_id": str(device.id),
            "attempt": attempt,
        }

        try:
            message = self._builder.build(notification, device)
        except MessageBuildException as exc:
            logger.warning(
                "delivery_message_build_failed",
                extra={**log_extra, "code": exc.code, "error": exc.message},
            )
            try:
                await self._logs.create_delivery_log(
                    notification_id=notification.id,
                    device_id=device.id,
                    status=DeliveryStatus.FAILED,
                    error_code=f"build_{exc.code}",
                    error_message=exc.message,
                )
            except SQLAlchemyError as db_exc:
                logger.error(  # noqa: TRY400
                    "delivery_log_build_failure_record_failed",
                    extra={"error": str(db_exc)},
                )
            return False, None, exc

        try:
            log = await self._logs.create_delivery_log(
                notification_id=notification.id,
                device_id=device.id,
                status=DeliveryStatus.PENDING,
            )
        except SQLAlchemyError as exc:
            raise DeliveryException(
                "Database error during delivery-log creation", code="db_error_create_log"
            ) from exc

        try:
            messaging_module = self._firebase.get_messaging()
        except Exception as exc:
            logger.error(  # noqa: TRY400
                "delivery_firebase_not_initialized",
                extra={**log_extra, "error": str(exc)},
            )
            raise DeliveryException(
                f"Firebase client is not initialized: {exc}", code="firebase_not_initialized"
            ) from exc

        try:
            message_id = messaging_module.send(message)
        except Exception as exc:
            return await self._record_send_failure(
                log=log, notification=notification, device=device, exc=exc, log_extra=log_extra
            )

        try:
            await self._logs.mark_sent(log.id, provider_message_id=message_id, provider_name="FCM")
        except SQLAlchemyError as exc:
            raise DeliveryException("Database error during mark-sent", code="db_error_mark_sent") from exc
        logger.info("delivery_sent", extra={**log_extra, "message_id": message_id})
        return True, message_id, None

    async def _record_send_failure(
        self,
        *,
        log: Any,
        notification: Notification,
        device: Device,
        exc: BaseException,
        log_extra: dict[str, Any],
    ) -> tuple[bool, None, BaseException]:
        """Translate an SDK exception into a DeliveryLog row (transient_/invalid_token_/config_/failed_ prefix)."""
        classification = self._retry.classify(exc)
        sdk_code = getattr(exc, "code", None) or type(exc).__name__
        prefix = {
            "invalid_token": "invalid_token",
            "config": "config",
            "retry": "transient",
        }.get(classification, "failed")
        error_code = f"{prefix}_{sdk_code}"

        try:
            await self._logs.mark_failed(log.id, error_code=error_code, error_message=str(exc)[:4096])
        except SQLAlchemyError as db_exc:
            logger.error(  # noqa: TRY400
                "delivery_log_failure_record_failed",
                extra={"error_code": error_code, "error": str(db_exc)},
            )
        logger.warning(
            "delivery_send_failed",
            extra={**log_extra, "code": error_code, "classification": classification},
        )
        return False, None, exc

    async def _record_skipped(
        self,
        *,
        notification_id: uuid.UUID,
        device: Device,
        reason: str,
    ) -> None:
        """Record a per-device skip (e.g. duplicate token) as a FAILED DeliveryLog row."""
        try:
            await self._logs.create_delivery_log(
                notification_id=notification_id,
                device_id=device.id,
                status=DeliveryStatus.FAILED,
                error_code=reason,
                error_message=f"device skipped: {reason}",
            )
        except SQLAlchemyError as exc:
            logger.error(  # noqa: TRY400
                "delivery_log_skip_record_failed",
                extra={"error_code": reason, "error": str(exc)},
            )

    @staticmethod
    def _result(
        *,
        notification_id: uuid.UUID,
        status: str,
        success_count: int = 0,
        failure_count: int = 0,
        invalid_tokens: list[uuid.UUID] | None = None,
        message_ids: list[str] | None = None,
        started_at: datetime | None = None,
    ) -> DeliveryResult:
        return DeliveryResult(
            notification_id=notification_id,
            success_count=success_count,
            failure_count=failure_count,
            invalid_tokens=list(invalid_tokens or []),
            message_ids=list(message_ids or []),
            status=status,
            started_at=started_at or datetime.now(UTC),
            finished_at=datetime.now(UTC),
        )


__all__ = [
    "DeliveryException",
    "DeliveryResult",
    "NotificationDeliveryEngine",
    "RetryExceededException",
]
