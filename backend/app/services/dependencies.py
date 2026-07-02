"""FastAPI dependency providers for the service layer."""

from __future__ import annotations

from typing import Any

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_config import AuthConfig
from app.core.jwt import JWTManager
from app.core.password import PasswordHasher
from app.database.dependency import get_db
from app.repositories.delivery_log_repository import DeliveryLogRepository
from app.repositories.device_repository import DeviceRepository
from app.repositories.notification_repository import NotificationRepository
from app.repositories.user_repository import UserRepository
from app.services.auth_service import AuthService
from app.services.context import ServiceContext
from app.services.delivery_log_service import DeliveryLogService
from app.services.device_service import DeviceService
from app.services.notification_service import NotificationService
from app.services.user_service import UserService
from app.workers.celery_app import get_celery_manager
from app.workers.schedule_manager import ScheduleManager
from app.workers.scheduler import NotificationScheduler


def get_service_context() -> ServiceContext:
    return ServiceContext()


def get_user_service(
    session: AsyncSession = Depends(get_db),
    context: ServiceContext = Depends(get_service_context),
) -> UserService:
    return UserService(
        repository=UserRepository(session),
        session=session,
        context=context,
    )


def get_device_service(
    session: AsyncSession = Depends(get_db),
    context: ServiceContext = Depends(get_service_context),
) -> DeviceService:
    return DeviceService(
        repository=DeviceRepository(session),
        session=session,
        context=context,
    )


def get_notification_service(
    session: AsyncSession = Depends(get_db),
    context: ServiceContext = Depends(get_service_context),
) -> NotificationService:
    return NotificationService(
        repository=NotificationRepository(session),
        session=session,
        context=context,
    )


def get_delivery_log_service(
    session: AsyncSession = Depends(get_db),
    context: ServiceContext = Depends(get_service_context),
) -> DeliveryLogService:
    return DeliveryLogService(
        repository=DeliveryLogRepository(session),
        session=session,
        context=context,
    )


def get_auth_config() -> AuthConfig:
    return AuthConfig()


def get_password_hasher(
    config: AuthConfig = Depends(get_auth_config),
) -> PasswordHasher:
    return PasswordHasher(rounds=config.bcrypt_rounds)


def get_jwt_manager(
    config: AuthConfig = Depends(get_auth_config),
) -> JWTManager:
    return JWTManager(config)


def get_auth_service(
    user_service: UserService = Depends(get_user_service),
    password_hasher: PasswordHasher = Depends(get_password_hasher),
    jwt_manager: JWTManager = Depends(get_jwt_manager),
    context: ServiceContext = Depends(get_service_context),
) -> AuthService:
    return AuthService(
        user_service=user_service,
        password_hasher=password_hasher,
        jwt_manager=jwt_manager,
        context=context,
    )


def get_notification_scheduler() -> NotificationScheduler:
    return NotificationScheduler(
        manager=ScheduleManager(),
        celery_manager=get_celery_manager(),
    )
