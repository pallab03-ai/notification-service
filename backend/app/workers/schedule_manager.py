"""In-memory schedule store (process-local; ``dict`` + ``threading.Lock``; 8 public methods)."""

from __future__ import annotations

import threading
from typing import Any

from app.workers.schedule_models import (
    ScheduleInfo,
    ScheduleNotFoundException,
    ScheduleStatus,
)


class ScheduleManager:

    def __init__(self) -> None:
        self._schedules: dict[str, ScheduleInfo] = {}
        self._lock = threading.Lock()

    def add(self, info: ScheduleInfo) -> None:
        """Store a new schedule, overwriting any existing record with the same task_id."""
        with self._lock:
            self._schedules[info.task_id] = info

    def update_status(self, task_id: str, status: ScheduleStatus) -> ScheduleInfo:
        with self._lock:
            existing = self._schedules.get(task_id)
            if existing is None:
                raise ScheduleNotFoundException(
                    f"No schedule for task_id={task_id!r}", code="schedule_not_found"
                )
            new = ScheduleInfo(
                task_id=existing.task_id,
                notification_id=existing.notification_id,
                scheduled_time=existing.scheduled_time,
                status=status,
                queue=existing.queue,
                created_at=existing.created_at,
            )
            self._schedules[task_id] = new
        return new

    def remove(self, task_id: str) -> None:
        """Drop the record. No error if task_id is unknown."""
        with self._lock:
            self._schedules.pop(task_id, None)

    def clear(self) -> None:
        """Drop every record."""
        with self._lock:
            self._schedules.clear()

    def get(self, task_id: str) -> ScheduleInfo:
        info = self.try_get(task_id)
        if info is None:
            raise ScheduleNotFoundException(
                f"No schedule for task_id={task_id!r}", code="schedule_not_found"
            )
        return info

    def try_get(self, task_id: str) -> ScheduleInfo | None:
        return self._schedules.get(task_id)

    def list(self) -> list[ScheduleInfo]:
        return list(self._schedules.values())

    def list_by_notification(self, notification_id: str) -> list[ScheduleInfo]:
        return [s for s in self._schedules.values() if s.notification_id == notification_id]

    def to_list_dicts(self) -> list[dict[str, Any]]:
        return [s.to_dict() for s in self.list()]

    def __len__(self) -> int:
        return len(self._schedules)

    def __contains__(self, task_id: str) -> bool:
        return task_id in self._schedules

    def __iter__(self) -> Any:
        return iter(self._schedules.values())  # type: ignore[arg-type]


__all__ = ["ScheduleManager"]
