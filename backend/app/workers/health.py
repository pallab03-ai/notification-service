"""Worker health and introspection utilities (read-only view over :class:`CeleryManager`)."""

from __future__ import annotations

from typing import Any

from app.workers.celery_app import CeleryManager, get_celery_manager


class WorkerHealth:

    def __init__(self, manager: CeleryManager | None = None) -> None:
        self._manager = manager if manager is not None else get_celery_manager()

    @property
    def manager(self) -> CeleryManager:
        """Return the underlying :class:`~app.workers.celery_app.CeleryManager`."""
        return self._manager

    def ping(self) -> bool:
        """Quick liveness probe — ``True`` when a manager and an app are wired up (no network call)."""
        return self._manager is not None and self._manager.app is not None

    def broker_connected(self, timeout: float = 1.0) -> bool:
        """Return ``True`` if the configured broker is reachable."""
        return self._manager.is_broker_connected(timeout=timeout)

    def worker_info(self) -> dict[str, Any]:
        """Return a dict of worker configuration and registered state."""
        return self._manager.worker_info()

    def registered_queues(self) -> list[str]:
        """Return the names of every queue registered with the app."""
        return self._manager.registered_queues()

    def registered_tasks(self) -> list[str]:
        """Return the names of every app-registered task (excludes ``celery.*``)."""
        return self._manager.registered_tasks()


__all__ = ["WorkerHealth"]
