"""Celery application factory, manager, and diagnostic tasks."""

from __future__ import annotations

import contextlib
import logging
import os
from datetime import UTC, datetime
from typing import Any

from celery import Celery
from kombu import Queue

from app.workers.base_task import BaseTask
from app.workers.celery_config import CeleryConfig

logger = logging.getLogger(__name__)

#: Primary work queue — new notifications land here.
NOTIFICATION_QUEUE: str = "notification"
#: Retry queue — failed notifications that are eligible for a retry.
RETRY_QUEUE: str = "retry"
#: Dead-letter queue — poison messages that exhausted retries.
DEAD_LETTER_QUEUE: str = "dead_letter"
#: Tuple of the three standard queues (order matches a notification's lifecycle).
DEFAULT_QUEUES: tuple[Queue, ...] = (
    Queue(NOTIFICATION_QUEUE),
    Queue(RETRY_QUEUE),
    Queue(DEAD_LETTER_QUEUE),
)


class WorkerConfigurationException(Exception):  # noqa: N818
    """Celery configuration is invalid (bad broker URL, etc.)."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(code={self.code!r}, message={self.message!r})"


class WorkerConnectionException(Exception):  # noqa: N818
    """Celery broker or result backend is unreachable."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(code={self.code!r}, message={self.message!r})"


class TaskRegistrationException(Exception):  # noqa: N818
    """Task registration with the Celery app failed."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(code={self.code!r}, message={self.message!r})"


def create_celery_app(config: CeleryConfig | None = None) -> Celery:
    """Create and configure a fresh :class:`celery.Celery` app (canonical factory)."""
    cfg = config or CeleryConfig()
    try:
        app = Celery("push_notification_workers")
        app.conf.update(
            broker_url=cfg.broker_url,
            result_backend=cfg.result_backend,
            task_serializer=cfg.task_serializer,
            result_serializer=cfg.result_serializer,
            accept_content=cfg.accept_content_list(),
            timezone=cfg.timezone,
            enable_utc=cfg.enable_utc,
            task_acks_late=cfg.task_acks_late,
            worker_prefetch_multiplier=cfg.worker_prefetch_multiplier,
            task_default_queue=cfg.default_queue,
            task_queues=DEFAULT_QUEUES,
        )
    except Exception as exc:

        raise WorkerConfigurationException(
            f"Failed to build Celery app: {exc}", code="app_build_failed"
        ) from exc

    try:
        app.autodiscover_tasks(["app.workers"], force=False)
    except Exception as exc:
        raise WorkerConfigurationException(
            f"Task autodiscovery failed: {exc}", code="autodiscovery_failed"
        ) from exc

    return app



_celery_app: Celery = create_celery_app()


@_celery_app.task(base=BaseTask, name="app.workers.health_check", bind=False)
def health_check() -> dict[str, Any]:
    """Synchronous liveness probe — returns a tiny status dict (no external calls)."""
    return {"status": "ok", "timestamp": datetime.now(UTC).isoformat()}


@_celery_app.task(base=BaseTask, name="app.workers.diagnostic_info", bind=False)
def diagnostic_info() -> dict[str, Any]:
    """Return a snapshot of the worker environment (no external calls)."""
    return {
        "status": "ok",
        "timestamp": datetime.now(UTC).isoformat(),
        "pid": os.getpid(),
    }


def _is_internal_task(name: str) -> bool:
    """Return ``True`` for Celery's built-in tasks (``celery.*`` prefix)."""
    return name.startswith("celery.")


class CeleryManager:
    """Thin wrapper around a configured :class:`celery.Celery` app (broker / queue / task introspection)."""

    def __init__(self, app: Celery | None = None, config: CeleryConfig | None = None) -> None:
        self._app = app if app is not None else create_celery_app(config)

    @property
    def app(self) -> Celery:
        """Return the underlying :class:`celery.Celery` instance."""
        return self._app

    def is_broker_connected(self, timeout: float = 1.0) -> bool:
        """Return ``True`` if a synchronous broker connection opens (no retry on failure)."""
        try:
            conn = self._app.connection()
        except Exception as exc:
            logger.debug("broker connection open failed: %s", exc)
            return False
        try:
            conn.ensure_connection(max_retries=0, timeout=timeout)
        except Exception as exc:
            logger.debug("broker connection check failed: %s", exc)
            return False
        finally:
            with contextlib.suppress(Exception):
                conn.release()
        return True

    def registered_queues(self) -> list[str]:
        """Return the names of every queue registered with the app."""
        return [q.name for q in self._app.conf.task_queues]

    def registered_tasks(self) -> list[str]:
        """Return the names of every app-registered task (excludes ``celery.*``)."""
        return sorted(name for name in self._app.tasks if not _is_internal_task(name))

    def worker_info(self) -> dict[str, Any]:
        """Return a small introspection dict for ``/health`` and management."""
        conf = self._app.conf
        return {
            "app_name": self._app.main,
            "broker_url": conf.broker_url,
            "result_backend": conf.result_backend,
            "default_queue": conf.task_default_queue,
            "timezone": conf.timezone,
            "enable_utc": conf.enable_utc,
            "task_acks_late": conf.task_acks_late,
            "worker_prefetch_multiplier": conf.worker_prefetch_multiplier,
            "task_serializer": conf.task_serializer,
            "result_serializer": conf.result_serializer,
            "accept_content": list(conf.accept_content),
            "queues": self.registered_queues(),
            "task_count": len(self.registered_tasks()),
            "tasks": self.registered_tasks(),
        }


_celery_manager: CeleryManager | None = None


def get_celery_manager() -> CeleryManager:
    """Return the process-wide :class:`CeleryManager` (built on first call)."""
    global _celery_manager  # noqa: PLW0603
    if _celery_manager is None:
        _celery_manager = CeleryManager(_celery_app)
    return _celery_manager


def set_celery_manager(manager: CeleryManager | None) -> None:
    """Inject a :class:`CeleryManager` (or clear the singleton with ``None``)."""
    global _celery_manager  # noqa: PLW0603
    _celery_manager = manager


__all__ = [
    "DEAD_LETTER_QUEUE",
    "DEFAULT_QUEUES",
    "NOTIFICATION_QUEUE",
    "RETRY_QUEUE",
    "CeleryManager",
    "TaskRegistrationException",
    "WorkerConfigurationException",
    "WorkerConnectionException",
    "create_celery_app",
    "diagnostic_info",
    "get_celery_manager",
    "health_check",
    "set_celery_manager",
]
