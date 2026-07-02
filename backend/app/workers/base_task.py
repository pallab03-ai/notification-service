"""Base class for every Celery task in the push-notification system."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from celery import Task

if TYPE_CHECKING:

    from app.workers.celery_app import (  # noqa: F401
        TaskRegistrationException,
        WorkerConfigurationException,
        WorkerConnectionException,
    )

logger = logging.getLogger(__name__)


BASE_TASK_MAX_RETRIES: int = 5

BASE_TASK_RETRY_BACKOFF_MAX: int = 300

BASE_TASK_RETRY_JITTER: bool = True


class BaseTask(Task):

    abstract = True

    autoretry_for: tuple[type[BaseException], ...] = ()
    max_retries: int | None = BASE_TASK_MAX_RETRIES
    retry_backoff: bool = True
    retry_backoff_max: int = BASE_TASK_RETRY_BACKOFF_MAX
    retry_jitter: bool = BASE_TASK_RETRY_JITTER

    @property
    def task_id(self) -> str | None:
        try:
            return self.request.id
        except AttributeError:
            return None

    @property
    def task_name(self) -> str:
        return self.name

    @property
    def retries(self) -> int:
        try:
            return self.request.retries or 0
        except AttributeError:
            return 0

    def on_success(
        self,
        retval: Any,
        task_id: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> None:
        # ponytail: keys avoid args / kwargs (LogRecord namespacing).
        logger.info(
            "task_success",
            extra={
                "task_id": task_id,
                "task_name": self.name,
                "retries": self.retries,
                "task_args": args,
                "task_kwargs": kwargs,
            },
        )

    def on_failure(
        self,
        exc: BaseException,
        task_id: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        einfo: Any,
    ) -> None:
        code = self._classify_exception(exc)
        logger.error(
            "task_failure",
            extra={
                "task_id": task_id,
                "task_name": self.name,
                "retries": self.retries,
                "exc_type": type(exc).__name__,
                "exc_code": code,
                "exc_message": str(exc),
                "task_args": args,
                "task_kwargs": kwargs,
            },
            exc_info=exc,
        )

    def on_retry(
        self,
        exc: BaseException,
        task_id: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        einfo: Any,
    ) -> None:
        code = self._classify_exception(exc)
        logger.warning(
            "task_retry",
            extra={
                "task_id": task_id,
                "task_name": self.name,
                "retries": self.retries,
                "exc_type": type(exc).__name__,
                "exc_code": code,
                "exc_message": str(exc),
                "task_args": args,
                "task_kwargs": kwargs,
            },
            exc_info=exc,
        )

    @staticmethod
    def _classify_exception(exc: BaseException) -> str:
        """Return a stable error ``code`` for the given exception."""
        # ponytail: lazy import breaks the cycle with celery_app.
        from app.workers.celery_app import (  # noqa: PLC0415
            TaskRegistrationException,
            WorkerConfigurationException,
            WorkerConnectionException,
        )

        if isinstance(
            exc,
            (
                TaskRegistrationException,
                WorkerConnectionException,
                WorkerConfigurationException,
            ),
        ):
            return getattr(exc, "code", type(exc).__name__)
        if isinstance(exc, (ConnectionError, TimeoutError)):
            return "connection_error"
        if isinstance(exc, NotImplementedError):
            return "not_implemented"
        return type(exc).__name__


__all__ = [
    "BASE_TASK_MAX_RETRIES",
    "BASE_TASK_RETRY_BACKOFF_MAX",
    "BASE_TASK_RETRY_JITTER",
    "BaseTask",
]
