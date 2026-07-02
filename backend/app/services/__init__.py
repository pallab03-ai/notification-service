"""Service layer package.

The service layer sits between the transport (HTTP, workers)
and the data-access (repositories) layers. It owns the
business rules; it does not own SQL (the repositories do) or
HTTP concerns (the API does).

Public surface (Module 3.1):

* :class:`BaseService` — abstract base. Owns the standard
  service infrastructure (logger, context, transaction
  helpers, repository slot).
* :class:`ServiceContext` — request-scoped value object.
* :class:`BaseServiceException` and six concrete subclasses —
  the service-layer exception hierarchy.
* Four :class:`Protocol` classes — domain-specific contracts
  every concrete service will satisfy.
* Four ``get_*_service()`` providers — FastAPI dependencies
  that wire the placeholder services with their real
  repositories.

Domain methods are added in Modules 3.2+.
"""

from app.services.auth_service import AuthService
from app.services.base import BaseService
from app.services.context import ServiceContext
from app.services.dependencies import (
    DeliveryLogService,
    DeviceService,
    NotificationService,
    UserService,
    get_auth_config,
    get_auth_service,
    get_delivery_log_service,
    get_device_service,
    get_jwt_manager,
    get_notification_service,
    get_password_hasher,
    get_service_context,
    get_user_service,
)
from app.services.exceptions import (
    AuthorizationException,
    BaseServiceException,
    ConflictException,
    ExternalServiceException,
    InfrastructureException,
    NotFoundException,
    ValidationException,
)
from app.services.interfaces import (
    DeliveryLogServiceProtocol,
    DeviceServiceProtocol,
    NotificationServiceProtocol,
    UserServiceProtocol,
)

__all__ = [
    "AuthService",
    "AuthorizationException",
    "BaseService",
    "BaseServiceException",
    "ConflictException",
    "DeliveryLogService",
    "DeliveryLogServiceProtocol",
    "DeviceService",
    "DeviceServiceProtocol",
    "ExternalServiceException",
    "InfrastructureException",
    "NotFoundException",
    "NotificationService",
    "NotificationServiceProtocol",
    "ServiceContext",
    "UserService",
    "UserServiceProtocol",
    "ValidationException",
    "get_auth_config",
    "get_auth_service",
    "get_delivery_log_service",
    "get_device_service",
    "get_jwt_manager",
    "get_notification_service",
    "get_password_hasher",
    "get_service_context",
    "get_user_service",
]
