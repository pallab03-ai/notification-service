"""DeliveryLog HTTP API (v1) — read-only endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from app.api.dependencies import get_current_user, translate_service_errors
from app.api.schemas.delivery_log import (
    DeliveryLogListResponse,
    DeliveryLogResponse,
    NotificationDeliveryLogResponse,
)
from app.models.user import User
from app.schemas.response import APIResponse
from app.services.delivery_log_service import DeliveryLogService
from app.services.dependencies import (
    get_delivery_log_service,
    get_device_service,
    get_notification_service,
)
from app.services.device_service import DeviceService
from app.services.exceptions import NotFoundException
from app.services.notification_service import NotificationService


router = APIRouter(tags=["delivery-logs"])


DeliveryLogIdPath = Annotated[
    uuid.UUID,
    Path(..., description="Delivery log identifier (UUID)."),
]
NotificationIdPath = Annotated[
    uuid.UUID,
    Path(..., description="Notification identifier (UUID)."),
]
DeviceIdPath = Annotated[
    uuid.UUID,
    Path(..., description="Device identifier (UUID)."),
]


async def _owned_log(
    delivery_log_id: uuid.UUID,
    current_user: User,
    delivery_log_service: DeliveryLogService,
    notification_service: NotificationService,
):
    log = await delivery_log_service.get_delivery_log_by_id(delivery_log_id)
    if log is None:
        raise NotFoundException(
            f"Delivery log {delivery_log_id} not found",
            code="delivery_log_not_found",
        )
    notification = await notification_service.get_notification_by_id(
        log.notification_id
    )
    if notification is None or notification.user_id != current_user.id:
        # Cross-tenant or orphaned log: mask the existence.
        raise NotFoundException(
            f"Delivery log {delivery_log_id} not found",
            code="delivery_log_not_found",
        )
    return log


async def _owned_notification(
    notification_id: uuid.UUID,
    current_user: User,
    notification_service: NotificationService,
):
    notification = await notification_service.get_notification_by_id(
        notification_id
    )
    if notification is None or notification.user_id != current_user.id:
        raise NotFoundException(
            f"Notification {notification_id} not found",
            code="notification_not_found",
        )
    return notification


async def _owned_device(
    device_id: uuid.UUID,
    current_user: User,
    device_service: DeviceService,
):
    device = await device_service.get_device_by_id(device_id)
    if device is None or device.user_id != current_user.id:
        raise NotFoundException(
            f"Device {device_id} not found", code="device_not_found"
        )
    return device




@router.get(
    "/delivery-logs",
    response_model=APIResponse[DeliveryLogListResponse],
    status_code=status.HTTP_200_OK,
    summary="List the authenticated user's delivery logs",
    description=(
        "Return every non-soft-deleted delivery log whose parent "
        "notification is owned by the caller. All statuses "
        "(PENDING, SENT, FAILED, RETRIED, INVALID_TOKEN, TIMEOUT, "
        "EXPIRED) are included."
    ),
    responses={
        200: {"description": "Delivery logs retrieved."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
    },
)
async def list_user_delivery_logs(
    current_user: User = Depends(get_current_user),
    service: DeliveryLogService = Depends(get_delivery_log_service),
) -> APIResponse[DeliveryLogListResponse]:
    async with translate_service_errors():
        logs = await service.list_user_delivery_logs(current_user.id)
    return APIResponse[DeliveryLogListResponse](
        success=True,
        message="Delivery logs retrieved.",
        data=DeliveryLogListResponse(
            delivery_logs=[
                DeliveryLogResponse.model_validate(l) for l in logs
            ],
            count=len(logs),
        ),
    )




@router.get(
    "/delivery-logs/{delivery_log_id}",
    response_model=APIResponse[DeliveryLogResponse],
    status_code=status.HTTP_200_OK,
    summary="Get a delivery log by id",
    description=(
        "Return a delivery log the caller owns (via the parent "
        "notification's owner). Returns 404 for unknown ids, "
        "soft-deleted logs, and logs whose parent notification "
        "is owned by another user."
    ),
    responses={
        200: {"description": "Delivery log retrieved."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
        404: {"description": "Delivery log not found, soft-deleted, or not owned by the caller."},
    },
)
async def get_delivery_log(
    delivery_log_id: DeliveryLogIdPath,
    current_user: User = Depends(get_current_user),
    delivery_log_service: DeliveryLogService = Depends(get_delivery_log_service),
    notification_service: NotificationService = Depends(get_notification_service),
) -> APIResponse[DeliveryLogResponse]:
    async with translate_service_errors():
        log = await _owned_log(
            delivery_log_id,
            current_user,
            delivery_log_service,
            notification_service,
        )
    return APIResponse[DeliveryLogResponse](
        success=True,
        message="Delivery log retrieved.",
        data=DeliveryLogResponse.model_validate(log),
    )



@router.get(
    "/notifications/{notification_id}/delivery-logs",
    response_model=APIResponse[NotificationDeliveryLogResponse],
    status_code=status.HTTP_200_OK,
    summary="List delivery logs for a notification",
    description=(
        "Return every non-soft-deleted delivery log for the "
        "given notification. The notification must be owned "
        "by the caller; otherwise the route returns 404."
    ),
    responses={
        200: {"description": "Delivery logs retrieved."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
        404: {"description": "Notification not found or not owned by the caller."},
    },
)
async def list_notification_delivery_logs(
    notification_id: NotificationIdPath,
    current_user: User = Depends(get_current_user),
    notification_service: NotificationService = Depends(get_notification_service),
    delivery_log_service: DeliveryLogService = Depends(get_delivery_log_service),
) -> APIResponse[NotificationDeliveryLogResponse]:
    async with translate_service_errors():
        notification = await _owned_notification(
            notification_id, current_user, notification_service
        )
        logs = await delivery_log_service.list_notification_logs(
            notification_id
        )
    return APIResponse[NotificationDeliveryLogResponse](
        success=True,
        message="Delivery logs retrieved.",
        data=NotificationDeliveryLogResponse(
            notification_id=str(notification.id),
            delivery_logs=[
                DeliveryLogResponse.model_validate(l) for l in logs
            ],
            count=len(logs),
        ),
    )



@router.get(
    "/devices/{device_id}/delivery-logs",
    response_model=APIResponse[DeliveryLogListResponse],
    status_code=status.HTTP_200_OK,
    summary="List delivery logs for a device",
    description=(
        "Return every non-soft-deleted delivery log targeting "
        "the given device. The device must be owned by the "
        "caller; otherwise the route returns 404."
    ),
    responses={
        200: {"description": "Delivery logs retrieved."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
        404: {"description": "Device not found or not owned by the caller."},
    },
)
async def list_device_delivery_logs(
    device_id: DeviceIdPath,
    current_user: User = Depends(get_current_user),
    device_service: DeviceService = Depends(get_device_service),
    delivery_log_service: DeliveryLogService = Depends(get_delivery_log_service),
) -> APIResponse[DeliveryLogListResponse]:
    async with translate_service_errors():
        await _owned_device(device_id, current_user, device_service)
        logs = await delivery_log_service.list_device_logs(device_id)
    return APIResponse[DeliveryLogListResponse](
        success=True,
        message="Delivery logs retrieved.",
        data=DeliveryLogListResponse(
            delivery_logs=[
                DeliveryLogResponse.model_validate(l) for l in logs
            ],
            count=len(logs),
        ),
    )
