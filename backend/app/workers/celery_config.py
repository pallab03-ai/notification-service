"""Celery configuration loaded from environment variables (CELERY_* prefix)."""

from __future__ import annotations

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

CELERY_BROKER_URL_DEFAULT: str = "memory://"

#: Default result backend (in-process cache; not for production).
CELERY_RESULT_BACKEND_DEFAULT: str = "cache+memory://"

#: Default queue for un-routed tasks.
CELERY_DEFAULT_QUEUE_DEFAULT: str = "notification"

#: Default task payload serializer.
CELERY_TASK_SERIALIZER_DEFAULT: str = "json"

#: Default result payload serializer.
CELERY_RESULT_SERIALIZER_DEFAULT: str = "json"

#: Default accept-content list (a single value, comma-parseable).
CELERY_ACCEPT_CONTENT_DEFAULT: str = "json"

#: Default timezone (UTC is the production standard).
CELERY_TIMEZONE_DEFAULT: str = "UTC"

#: Default prefetch multiplier (4 ≈ 50 ms of work per worker slot).
CELERY_PREFETCH_MULTIPLIER_MIN: int = 1
CELERY_PREFETCH_MULTIPLIER_MAX: int = 100
CELERY_PREFETCH_MULTIPLIER_DEFAULT: int = 4

#: Inclusive lower bound for queue-name length.
CELERY_QUEUE_NAME_MIN_LENGTH: int = 1

#: Inclusive upper bound for queue-name length (Redis key cap).
CELERY_QUEUE_NAME_MAX_LENGTH: int = 255

#: Inclusive lower bound for serializer-name length.
CELERY_SERIALIZER_MIN_LENGTH: int = 1

#: Inclusive upper bound for serializer-name length.
CELERY_SERIALIZER_MAX_LENGTH: int = 32


class CeleryConfig(BaseSettings):

    model_config = SettingsConfigDict(
        env_prefix="CELERY_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    broker_url: str = Field(
        default=CELERY_BROKER_URL_DEFAULT,
        min_length=1,
        description="Celery broker URL (e.g. redis://host:port/db)",
    )

    result_backend: str | None = Field(
        default=CELERY_RESULT_BACKEND_DEFAULT,
        description="Celery result backend URL (None disables results)",
    )

    default_queue: str = Field(
        default=CELERY_DEFAULT_QUEUE_DEFAULT,
        min_length=CELERY_QUEUE_NAME_MIN_LENGTH,
        max_length=CELERY_QUEUE_NAME_MAX_LENGTH,
        description="Default queue for un-routed tasks",
    )

    task_serializer: str = Field(
        default=CELERY_TASK_SERIALIZER_DEFAULT,
        min_length=CELERY_SERIALIZER_MIN_LENGTH,
        max_length=CELERY_SERIALIZER_MAX_LENGTH,
        description="Serializer for task payloads",
    )

    result_serializer: str = Field(
        default=CELERY_RESULT_SERIALIZER_DEFAULT,
        min_length=CELERY_SERIALIZER_MIN_LENGTH,
        max_length=CELERY_SERIALIZER_MAX_LENGTH,
        description="Serializer for result payloads",
    )

    accept_content: str = Field(
        default=CELERY_ACCEPT_CONTENT_DEFAULT,
        min_length=1,
        description="Comma-separated list of accepted content types",
    )

    timezone: str = Field(
        default=CELERY_TIMEZONE_DEFAULT,
        min_length=1,
        max_length=64,
        description="Celery timezone for scheduled tasks",
    )

    enable_utc: bool = Field(
        default=True,
        description="Use UTC for all datetimes",
    )

    task_acks_late: bool = Field(
        default=True,
        description="Acknowledge after task completes (safer for retries)",
    )

    worker_prefetch_multiplier: int = Field(
        default=CELERY_PREFETCH_MULTIPLIER_DEFAULT,
        ge=CELERY_PREFETCH_MULTIPLIER_MIN,
        le=CELERY_PREFETCH_MULTIPLIER_MAX,
        description="Tasks prefetched per worker slot (1-100)",
    )

    @field_validator("broker_url", "default_queue", "task_serializer",
                     "result_serializer", "accept_content", "timezone")
    @classmethod
    def _strip_whitespace(cls, value: str) -> str:
        return value.strip()


    def accept_content_list(self) -> list[str]:
        return [
            s.strip() for s in self.accept_content.split(",") if s.strip()
        ]


__all__ = [
    "CELERY_ACCEPT_CONTENT_DEFAULT",
    "CELERY_BROKER_URL_DEFAULT",
    "CELERY_DEFAULT_QUEUE_DEFAULT",
    "CELERY_PREFETCH_MULTIPLIER_DEFAULT",
    "CELERY_PREFETCH_MULTIPLIER_MAX",
    "CELERY_PREFETCH_MULTIPLIER_MIN",
    "CELERY_QUEUE_NAME_MAX_LENGTH",
    "CELERY_QUEUE_NAME_MIN_LENGTH",
    "CELERY_RESULT_BACKEND_DEFAULT",
    "CELERY_RESULT_SERIALIZER_DEFAULT",
    "CELERY_SERIALIZER_MAX_LENGTH",
    "CELERY_SERIALIZER_MIN_LENGTH",
    "CELERY_TASK_SERIALIZER_DEFAULT",
    "CELERY_TIMEZONE_DEFAULT",
    "CeleryConfig",
]
