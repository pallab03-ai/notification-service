"""Abstract base for background workers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from app.interfaces.worker import Worker
from app.utils.enums import WorkerStatus


class BaseWorker(Worker, ABC):

    def __init__(self, name: str) -> None:
        if not name:
            raise ValueError("Worker name must be a non-empty string.")
        self._name = name
        self._status: WorkerStatus = WorkerStatus.IDLE

    @property
    def name(self) -> str:
        """Return the worker's logical name (used in logs and metrics)."""
        return self._name

    @property
    def status(self) -> WorkerStatus:
        """Return the worker's current :class:`WorkerStatus`."""
        return self._status

    def _set_status(self, status: WorkerStatus) -> None:
        """Update the worker's status. Used by subclasses."""
        self._status = status

    @abstractmethod
    async def run(self) -> None:  # type: ignore[override]
        raise NotImplementedError

    @abstractmethod
    async def stop(self) -> None:  # type: ignore[override]
        raise NotImplementedError

    @abstractmethod
    async def health(self) -> bool:  # type: ignore[override]
        raise NotImplementedError

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} name={self._name!r} status={self._status.value!r}>"

    def __eq__(self, other: Any) -> bool:
        if not isinstance(other, BaseWorker):
            return NotImplemented
        return self._name == other._name and self._status == other._status

    def __hash__(self) -> int:
        return hash((self._name, self._status))
