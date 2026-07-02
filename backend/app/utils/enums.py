"""Common enumerations used across the application."""

from __future__ import annotations

import enum


class AppEnvironment(str, enum.Enum):
    """The deployment environment the application is running in."""

    DEVELOPMENT = "development"
    TESTING = "testing"
    STAGING = "staging"
    PRODUCTION = "production"


class WorkerStatus(str, enum.Enum):
    """Lifecycle status of a background worker process."""

    IDLE = "idle"
    RUNNING = "running"
    STOPPED = "stopped"
    ERRORED = "errored"


class NotificationStatus(str, enum.Enum):


    PENDING = "pending"
    QUEUED = "queued"
    SENDING = "sending"
    DELIVERED = "delivered"
    FAILED = "failed"
    CANCELLED = "cancelled"
