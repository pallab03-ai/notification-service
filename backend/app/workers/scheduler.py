"""Notification scheduler — domain wrapper over Celery ``send_task`` (does NOT send notifications)."""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta
from typing import Any

from celery.result import AsyncResult

from app.workers.celery_app import (
    NOTIFICATION_QUEUE,
    CeleryManager,
    get_celery_manager,
)
from app.workers.schedule_manager import ScheduleManager
from app.workers.schedule_models import (
    ScheduleCancelledException,
    ScheduleException,
    ScheduleInfo,
    ScheduleNotFoundException,
    ScheduleStatus,
)

#: Default task name for notification delivery.
DEFAULT_TASK_NAME: str = "app.workers.deliver_notification"


class NotificationScheduler:

    def __init__(
        self,
        manager: ScheduleManager | None = None,
        celery_manager: CeleryManager | None = None,
    ) -> None:
        self._manager = manager if manager is not None else ScheduleManager()
        self._celery = celery_manager if celery_manager is not None else get_celery_manager()

    @property
    def manager(self) -> ScheduleManager:
        return self._manager

    @property
    def celery_manager(self) -> CeleryManager:
        return self._celery

    def schedule_now(
        self,
        notification_id: str,
        task_name: str = DEFAULT_TASK_NAME,
        queue: str = NOTIFICATION_QUEUE,
        task_id: str | None = None,
    ) -> ScheduleInfo:
        return self._schedule(
            notification_id=notification_id, task_name=task_name, queue=queue, task_id=task_id
        )

    def schedule_at(
        self,
        notification_id: str,
        when: datetime,
        task_name: str = DEFAULT_TASK_NAME,
        queue: str = NOTIFICATION_QUEUE,
        task_id: str | None = None,
    ) -> ScheduleInfo:
        if not isinstance(when, datetime):
            raise ScheduleException(
                f"when must be a datetime, got {type(when).__name__}", code="invalid_when"
            )
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        return self._schedule(
            notification_id=notification_id,
            task_name=task_name,
            queue=queue,
            task_id=task_id,
            eta=when,
        )

    def schedule_after(
        self,
        notification_id: str,
        seconds: float,
        task_name: str = DEFAULT_TASK_NAME,
        queue: str = NOTIFICATION_QUEUE,
        task_id: str | None = None,
    ) -> ScheduleInfo:
        if not isinstance(seconds, (int, float)) or isinstance(seconds, bool):
            raise ScheduleException(
                f"seconds must be a non-negative number, got {seconds!r}", code="invalid_seconds"
            )
        if seconds < 0:
            raise ScheduleException(f"seconds must be non-negative, got {seconds!r}", code="negative_seconds")
        return self._schedule(
            notification_id=notification_id,
            task_name=task_name,
            queue=queue,
            task_id=task_id,
            countdown=float(seconds),
        )

    def cancel_schedule(self, task_id: str) -> ScheduleInfo:
        info = self._manager.get(task_id)
        if info.status == ScheduleStatus.CANCELLED:
            raise ScheduleCancelledException(
                f"Schedule {task_id!r} is already cancelled", code="already_cancelled"
            )
        result = AsyncResult(task_id, app=self._celery.app)
        try:
            result.revoke()
        except Exception as exc:
            raise ScheduleException(
                f"Failed to revoke task {task_id!r}: {exc}", code="revoke_failed"
            ) from exc
        return self._manager.update_status(task_id, ScheduleStatus.CANCELLED)

    def reschedule(
        self,
        task_id: str,
        when: datetime | None = None,
        seconds: float | None = None,
        queue: str | None = None,
    ) -> ScheduleInfo:
        if when is None and seconds is None:
            raise ScheduleException(
                "reschedule requires either 'when' or 'seconds'", code="missing_schedule_time"
            )
        old = self._manager.get(task_id)
        target_queue = queue if queue is not None else old.queue
        if old.status == ScheduleStatus.SCHEDULED:
            # Race: a concurrent cancel is fine; we still dispatch the new schedule.
            with contextlib.suppress(ScheduleCancelledException):
                self.cancel_schedule(task_id)
        if when is not None:
            return self.schedule_at(
                notification_id=old.notification_id, when=when, queue=target_queue
            )
        return self.schedule_after(
            notification_id=old.notification_id, seconds=seconds, queue=target_queue  # type: ignore[arg-type]
        )

    def get_schedule(self, task_id: str) -> ScheduleInfo:
        return self._manager.get(task_id)

    def list_schedules(self) -> list[ScheduleInfo]:
        return self._manager.list()

    # ponytail: one dispatch path — every Celery call goes through here so the bookkeeping stays consistent.
    def _schedule(
        self,
        *,
        notification_id: str,
        task_name: str,
        queue: str,
        task_id: str | None,
        eta: datetime | None = None,
        countdown: float | None = None,
    ) -> ScheduleInfo:
        if not notification_id:
            raise ScheduleException(
                "notification_id must be a non-empty string", code="empty_notification_id"
            )
        if not task_name:
            raise ScheduleException("task_name must be a non-empty string", code="empty_task_name")
        if not queue:
            raise ScheduleException("queue must be a non-empty string", code="empty_queue")
        app = self._celery.app
        send_kwargs: dict[str, Any] = {"queue": queue}
        if task_id is not None:
            send_kwargs["task_id"] = task_id
        if eta is not None:
            send_kwargs["eta"] = eta
        if countdown is not None:
            send_kwargs["countdown"] = float(countdown)
        try:
            async_result = app.send_task(task_name, args=[notification_id], **send_kwargs)
        except Exception as exc:
            raise ScheduleException(
                f"send_task failed for {task_name!r}: {exc}", code="send_task_failed"
            ) from exc
        now = datetime.now(UTC)
        if eta is not None:
            scheduled_time = eta
        elif countdown is not None:
            scheduled_time = now + timedelta(seconds=countdown)
        else:
            scheduled_time = now
        info = ScheduleInfo(
            task_id=async_result.id,
            notification_id=notification_id,
            scheduled_time=scheduled_time,
            status=ScheduleStatus.SCHEDULED,
            queue=queue,
            created_at=now,
        )
        self._manager.add(info)
        return info


__all__ = [
    "DEFAULT_TASK_NAME",
    "NotificationScheduler",
    "ScheduleCancelledException",
    "ScheduleException",
    "ScheduleNotFoundException",
]
