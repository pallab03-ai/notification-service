"""Tests for :mod:`app.services.dependencies` — FastAPI DI providers.

The four ``get_*_service()`` functions must:

* be importable
* return a service instance with the matching model class
* inject the real :class:`BaseRepository` for the same model
* expose the session they were given
* expose the :class:`ServiceContext` they were given

Tests use plain function calls (no FastAPI ``TestClient``) because
``Depends`` resolves at the request level; the provider functions
themselves are plain ``def``s that take their dependencies as
default-valued keyword arguments. Calling them directly with the
dependencies is equivalent to what FastAPI does at request time.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.delivery_log import DeliveryLog
from app.models.device import Device
from app.models.notification import Notification
from app.models.user import User
from app.services.context import ServiceContext
from app.services.dependencies import (
    DeliveryLogService,
    DeliveryLogService as _DeliveryLogServiceAlias,
    DeviceService,
    NotificationService,
    UserService,
    get_delivery_log_service,
    get_device_service,
    get_notification_service,
    get_service_context,
    get_user_service,
)
from app.services.interfaces import (
    DeliveryLogServiceProtocol,
    DeviceServiceProtocol,
    NotificationServiceProtocol,
    UserServiceProtocol,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def session() -> AsyncSession:
    return MagicMock(spec=AsyncSession)


@pytest.fixture
def context() -> ServiceContext:
    return ServiceContext(request_id=__import__("uuid").uuid4())


# ---------------------------------------------------------------------------
# Provider existence and shape
# ---------------------------------------------------------------------------


def test_all_four_providers_importable() -> None:
    from app.services import dependencies

    for name in (
        "get_user_service",
        "get_device_service",
        "get_notification_service",
        "get_delivery_log_service",
    ):
        assert callable(getattr(dependencies, name)), (
            f"{name} must be callable"
        )


def test_get_service_context_callable() -> None:
    from app.services import dependencies

    assert callable(dependencies.get_service_context)


# ---------------------------------------------------------------------------
# get_service_context
# ---------------------------------------------------------------------------


def test_get_service_context_returns_service_context() -> None:
    ctx = get_service_context()
    assert isinstance(ctx, ServiceContext)


def test_get_service_context_returns_fresh_instance() -> None:
    a = get_service_context()
    b = get_service_context()
    assert a is not b


def test_get_service_context_timestamp_is_recent() -> None:
    from datetime import datetime, timedelta, timezone

    ctx = get_service_context()
    now = datetime.now(timezone.utc)
    assert now - ctx.timestamp < timedelta(seconds=2)


# ---------------------------------------------------------------------------
# get_user_service
# ---------------------------------------------------------------------------


def test_get_user_service_returns_user_service(
    session: AsyncSession, context: ServiceContext
) -> None:
    svc = get_user_service(session=session, context=context)
    assert isinstance(svc, UserService)


def test_get_user_service_injects_user_repository(
    session: AsyncSession, context: ServiceContext
) -> None:
    from app.repositories.user_repository import UserRepository

    svc = get_user_service(session=session, context=context)
    assert isinstance(svc.repository, UserRepository)
    assert svc.repository.model is User


def test_get_user_service_exposes_session_and_context(
    session: AsyncSession, context: ServiceContext
) -> None:
    svc = get_user_service(session=session, context=context)
    assert svc.session is session
    assert svc.context is context


def test_get_user_service_default_context_resolves_to_service_context(
    session: AsyncSession,
) -> None:
    """Outside a FastAPI request, ``Depends(get_service_context)``
    shows up as a ``Depends`` wrapper; the real ``ServiceContext``
    is what FastAPI would inject at request time. We replicate
    that here by calling the dependency function directly.
    """
    svc = get_user_service(
        session=session,
        context=get_service_context(),
    )
    assert isinstance(svc.context, ServiceContext)


# ---------------------------------------------------------------------------
# get_device_service
# ---------------------------------------------------------------------------


def test_get_device_service_returns_device_service(
    session: AsyncSession, context: ServiceContext
) -> None:
    svc = get_device_service(session=session, context=context)
    assert isinstance(svc, DeviceService)


def test_get_device_service_injects_device_repository(
    session: AsyncSession, context: ServiceContext
) -> None:
    from app.repositories.device_repository import DeviceRepository

    svc = get_device_service(session=session, context=context)
    assert isinstance(svc.repository, DeviceRepository)
    assert svc.repository.model is Device


# ---------------------------------------------------------------------------
# get_notification_service
# ---------------------------------------------------------------------------


def test_get_notification_service_returns_notification_service(
    session: AsyncSession, context: ServiceContext
) -> None:
    svc = get_notification_service(session=session, context=context)
    assert isinstance(svc, NotificationService)


def test_get_notification_service_injects_notification_repository(
    session: AsyncSession, context: ServiceContext
) -> None:
    from app.repositories.notification_repository import (
        NotificationRepository,
    )

    svc = get_notification_service(session=session, context=context)
    assert isinstance(svc.repository, NotificationRepository)
    assert svc.repository.model is Notification


# ---------------------------------------------------------------------------
# get_delivery_log_service
# ---------------------------------------------------------------------------


def test_get_delivery_log_service_returns_delivery_log_service(
    session: AsyncSession, context: ServiceContext
) -> None:
    svc = get_delivery_log_service(session=session, context=context)
    assert isinstance(svc, DeliveryLogService)


def test_get_delivery_log_service_injects_delivery_log_repository(
    session: AsyncSession, context: ServiceContext
) -> None:
    from app.repositories.delivery_log_repository import (
        DeliveryLogRepository,
    )

    svc = get_delivery_log_service(session=session, context=context)
    assert isinstance(svc.repository, DeliveryLogRepository)
    assert svc.repository.model is DeliveryLog


# ---------------------------------------------------------------------------
# Cross-cutting: the provider graph is internally consistent
# ---------------------------------------------------------------------------


def test_each_service_has_a_distinct_repository(session: AsyncSession) -> None:
    """No two services share a repository instance (each is bound to
    its own model class)."""
    user = get_user_service(session=session)
    device = get_device_service(session=session)
    notif = get_notification_service(session=session)
    log = get_delivery_log_service(session=session)

    repos = {user.repository, device.repository, notif.repository, log.repository}
    assert len(repos) == 4


def test_each_service_has_its_own_logger_name(session: AsyncSession) -> None:
    services = {
        get_user_service(session=session),
        get_device_service(session=session),
        get_notification_service(session=session),
        get_delivery_log_service(session=session),
    }
    names = {s.logger.name for s in services}
    assert len(names) == 4
