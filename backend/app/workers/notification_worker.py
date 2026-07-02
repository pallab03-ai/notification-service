"""Celery task: deliver a single notification to a user's devices."""

from __future__ import annotations

import asyncio
import logging
import sys
import uuid
from typing import Any

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from celery.signals import worker_process_init

from app.database.session import get_session_factory
from app.integrations.firebase_client import get_firebase_client
from app.repositories.delivery_log_repository import DeliveryLogRepository
from app.repositories.device_repository import DeviceRepository
from app.repositories.notification_repository import NotificationRepository
from app.services.delivery_log_service import DeliveryLogService
from app.services.device_service import DeviceService
from app.services.notification_service import NotificationService
from app.workers.base_task import BaseTask
from app.workers.celery_app import _celery_app
from app.workers.delivery_engine import (
    DeliveryException,
    DeliveryResult,
    NotificationDeliveryEngine,
)
from app.workers.message_builder import FirebaseMessageBuilder
from app.workers.retry_policy import RetryPolicy

logger = logging.getLogger(__name__)


@worker_process_init.connect
def _init_worker_firebase(**kwargs: Any) -> None:
    """Initialize Firebase SDK in the worker process before any task runs."""
    try:
        get_firebase_client().initialize()
        logger.info("worker_firebase_initialized")
    except Exception:
        logger.warning("worker_firebase_init_skipped", exc_info=True)

#: Canonical task name (matches the scheduler's DEFAULT_TASK_NAME).
DELIVER_NOTIFICATION_TASK: str = "app.workers.deliver_notification"

_delivery_engine: NotificationDeliveryEngine | None = None


def get_delivery_engine() -> NotificationDeliveryEngine:
    """Return the module-level :class:`NotificationDeliveryEngine` (raises if unset)."""
    if _delivery_engine is None:
        raise RuntimeError(
            "No module-level delivery engine is configured. "
            "Use set_delivery_engine(...) to inject one, or let the task build a default per call."
        )
    return _delivery_engine


def set_delivery_engine(engine: NotificationDeliveryEngine | None) -> None:
    """Inject an engine (used by tests and DI). ``None`` clears it."""
    global _delivery_engine  # noqa: PLW0603
    _delivery_engine = engine


async def _run_delivery_async(
    *,
    notification_id: uuid.UUID,
    task_id: str,
    queue: str,
    attempt: int,
) -> DeliveryResult:
    """Open a per-call session, drive the engine, commit on success, rollback on error, close in finally."""
    if _delivery_engine is not None:
        return await _delivery_engine.deliver(
            notification_id=notification_id, task_id=task_id, queue=queue, attempt=attempt
        )

    session = get_session_factory()()
    try:
        engine = NotificationDeliveryEngine(
            notification_service=NotificationService(
                repository=NotificationRepository(session), session=session
            ),
            device_service=DeviceService(
                repository=DeviceRepository(session), session=session
            ),
            delivery_log_service=DeliveryLogService(
                repository=DeliveryLogRepository(session), session=session
            ),
            firebase_client=get_firebase_client(),
            message_builder=FirebaseMessageBuilder(),
            retry_policy=RetryPolicy(),
        )
        try:
            result = await engine.deliver(
                notification_id=notification_id, task_id=task_id, queue=queue, attempt=attempt
            )
        except Exception:

            await session.rollback()
            raise
        await session.commit()
        return result
    finally:
        await session.close()


@_celery_app.task(  # type: ignore[untyped-decorator]
    base=BaseTask,
    name=DELIVER_NOTIFICATION_TASK,
    bind=True,
    max_retries=RetryPolicy().max_retries(),
)
def deliver_notification(
    self: Any,
    notification_id: str,
    task_id: str | None = None,
    queue: str = "notification",
) -> dict[str, Any]:

    resolved_task_id = task_id or getattr(self.request, "id", None) or ""
    resolved_attempt = int(getattr(self.request, "retries", 0) or 0)
    try:
        parsed_notification_id = uuid.UUID(notification_id)
    except (TypeError, ValueError) as exc:
        # A malformed UUID is a programming error — fail fast, no retry.
        raise DeliveryException(
            f"notification_id is not a valid UUID: {notification_id!r}",
            code="invalid_notification_id",
        ) from exc

    result = asyncio.run(
        _run_delivery_async(
            notification_id=parsed_notification_id,
            task_id=resolved_task_id,
            queue=queue,
            attempt=resolved_attempt,
        )
    )
    return result.to_dict()


__all__ = [
    "DELIVER_NOTIFICATION_TASK",
    "deliver_notification",
    "get_delivery_engine",
    "set_delivery_engine",
]
