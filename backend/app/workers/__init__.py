"""Background worker package: BaseWorker (Phase 1.5), Celery infrastructure (Phase 6.2), scheduler (Phase 6.3), delivery engine (Phase 7.2)."""

from app.workers.base import BaseWorker
from app.workers.base_task import BaseTask
from app.workers.celery_app import (
    DEAD_LETTER_QUEUE,
    DEFAULT_QUEUES,
    NOTIFICATION_QUEUE,
    RETRY_QUEUE,
    CeleryManager,
    TaskRegistrationException,
    WorkerConfigurationException,
    WorkerConnectionException,
    create_celery_app,
    diagnostic_info,
    get_celery_manager,
    health_check,
    set_celery_manager,
)
from app.workers.celery_config import CeleryConfig
from app.workers.delivery_engine import (
    DeliveryException,
    DeliveryResult,
    NotificationDeliveryEngine,
    RetryExceededException,
)
from app.workers.health import WorkerHealth
from app.workers.message_builder import (
    DEFAULT_TTL_SECONDS,
    MAX_BODY_LENGTH,
    MAX_TITLE_LENGTH,
    FirebaseMessageBuilder,
    MessageBuildException,
)
from app.workers.notification_worker import (
    DELIVER_NOTIFICATION_TASK,
    deliver_notification,
    get_delivery_engine,
    set_delivery_engine,
)
from app.workers.retry_policy import (
    RETRY_BASE_DELAY,
    RETRY_MAX_ATTEMPTS,
    RETRY_MAX_DELAY,
    RetryPolicy,
)
from app.workers.schedule_manager import ScheduleManager
from app.workers.schedule_models import (
    ScheduleCancelledException,
    ScheduleException,
    ScheduleInfo,
    ScheduleNotFoundException,
    ScheduleStatus,
)
from app.workers.scheduler import DEFAULT_TASK_NAME, NotificationScheduler

__all__ = [
    "DEAD_LETTER_QUEUE",
    "DEFAULT_QUEUES",
    "DEFAULT_TASK_NAME",
    "DEFAULT_TTL_SECONDS",
    "DELIVER_NOTIFICATION_TASK",
    "MAX_BODY_LENGTH",
    "MAX_TITLE_LENGTH",
    "NOTIFICATION_QUEUE",
    "RETRY_BASE_DELAY",
    "RETRY_MAX_ATTEMPTS",
    "RETRY_MAX_DELAY",
    "RETRY_QUEUE",
    "BaseTask",
    "BaseWorker",
    "CeleryConfig",
    "CeleryManager",
    "DeliveryException",
    "DeliveryResult",
    "FirebaseMessageBuilder",
    "MessageBuildException",
    "NotificationDeliveryEngine",
    "NotificationScheduler",
    "RetryExceededException",
    "RetryPolicy",
    "ScheduleCancelledException",
    "ScheduleException",
    "ScheduleInfo",
    "ScheduleManager",
    "ScheduleNotFoundException",
    "ScheduleStatus",
    "TaskRegistrationException",
    "WorkerConfigurationException",
    "WorkerConnectionException",
    "WorkerHealth",
    "create_celery_app",
    "deliver_notification",
    "diagnostic_info",
    "get_celery_manager",
    "get_delivery_engine",
    "health_check",
    "set_celery_manager",
    "set_delivery_engine",
]
