"""Schedule data model and typed exceptions (no Celery import; pure dataclass + str-enum)."""

from __future__ import annotations

import enum
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any


class ScheduleStatus(enum.StrEnum):  # noqa: UP042

    SCHEDULED = "scheduled"
    QUEUED = "queued"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class ScheduleInfo:

    task_id: str
    notification_id: str
    scheduled_time: datetime
    status: ScheduleStatus
    queue: str
    created_at: datetime

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["scheduled_time"] = self.scheduled_time.isoformat()
        d["created_at"] = self.created_at.isoformat()
        d["status"] = self.status.value
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ScheduleInfo:
        return cls(
            task_id=data["task_id"],
            notification_id=data["notification_id"],
            scheduled_time=datetime.fromisoformat(data["scheduled_time"]),
            status=ScheduleStatus(data["status"]),
            queue=data["queue"],
            created_at=datetime.fromisoformat(data["created_at"]),
        )


class ScheduleException(Exception):  # noqa: N818

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(code={self.code!r}, message={self.message!r})"


class ScheduleCancelledException(ScheduleException):
    """Operation refused because the schedule is already cancelled."""


class ScheduleNotFoundException(ScheduleException):
    """No schedule found for the given ``task_id``."""


__all__ = [
    "ScheduleCancelledException",
    "ScheduleException",
    "ScheduleInfo",
    "ScheduleNotFoundException",
    "ScheduleStatus",
]
