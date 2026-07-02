"""Notification Management HTTP API (v1)."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, status

from app.api.dependencies import get_current_user, translate_service_errors
from app.api.schemas.notification import (
    CancelNotificationRequest,
    CreateNotificationRequest,
    CreateNotificationResponse,
    ExpireNotificationRequest,
    NotificationListResponse,
    NotificationResponse,
    UpdateNotificationRequest,
)
from app.models.notification import NotificationStatus
from app.models.user import User
from app.schemas.response import APIResponse
from app.services.dependencies import (
    get_notification_scheduler,
    get_notification_service,
)
from app.services.exceptions import NotFoundException
from app.services.notification_service import NotificationService
from app.utils.responses import success_response
from app.workers.scheduler import NotificationScheduler


router = APIRouter(
    prefix="/notifications",
    tags=["notifications"],
)


# FastAPI's Path(..., description=...) runs UUID validation
# before the handler; an invalid UUID returns 422, not 404.
# A 404-then-422 mix would leak "this UUID format is wrong"
# before the handler has a chance to mask ownership.
NotificationIdPath = Annotated[
    uuid.UUID,
    Path(..., description="Notification identifier (UUID)."),
]


async def _owned_notification(
    notification_id: uuid.UUID,
    current_user: User,
    service: NotificationService,
):
    """Load the notification and assert the caller owns it.

    Cross-tenant access returns 404 (not 403) so a probing
    client cannot distinguish "notification does not exist"
    from "notification exists but belongs to someone else".
    """
    notification = await service.get_notification_by_id(notification_id)
    if notification is None or notification.user_id != current_user.id:
        raise NotFoundException(
            f"Notification {notification_id} not found",
            code="notification_not_found",
        )
    return notification


def _explicit_kwargs(payload: Any) -> dict[str, Any]:
    """Return the fields the client actually sent.

    The service's :meth:`update_notification` distinguishes
    "do nothing" (default) from "clear" (explicit ``None``)
    for ``scheduled_at`` / ``expires_at``; Pydantic v2's
    ``default=None`` cannot tell the two apart. Reading
    ``model_fields_set`` keeps the partial-update semantics
    end-to-end: a field the client did not include in the
    request body is not forwarded to the service.
    """
    return {
        name: getattr(payload, name)
        for name in payload.model_fields_set
    }


# POST /notifications


@router.post(
    "",
    response_model=APIResponse[CreateNotificationResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create a notification for the authenticated user",
    description=(
        "Create a new push-notification request addressed to the caller. "
        "The notification enters the lifecycle in PENDING. ``scheduled_at`` "
        "and ``expires_at`` are cross-validated: scheduled must be in the "
        "future; expires must be after scheduled."
    ),
    responses={
        201: {"description": "Notification created."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
        422: {"description": "Validation error (empty title, past schedule, ...)."},
    },
)
async def create_notification(
    payload: CreateNotificationRequest,
    current_user: User = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
    scheduler: NotificationScheduler = Depends(get_notification_scheduler),
) -> APIResponse[CreateNotificationResponse]:
    async with translate_service_errors():
        notification = await service.create_notification(
            user_id=current_user.id,
            title=payload.title,
            body=payload.body,
            notification_type=payload.notification_type,
            priority=payload.priority,
            data_payload=payload.data_payload,
            scheduled_at=payload.scheduled_at,
            expires_at=payload.expires_at,
        )
        # Transition PENDING -> QUEUED (the worker only processes QUEUED notifications).
        await service.update_notification_status(
            notification.id, NotificationStatus.QUEUED
        )
        nid = str(notification.id)
        if notification.scheduled_at is not None:
            scheduler.schedule_at(notification_id=nid, when=notification.scheduled_at)
        else:
            scheduler.schedule_now(notification_id=nid)
    return APIResponse[CreateNotificationResponse](
        success=True,
        message="Notification created.",
        data=CreateNotificationResponse.model_validate(notification),
    )


# GET /notifications


@router.get(
    "",
    response_model=APIResponse[NotificationListResponse],
    status_code=status.HTTP_200_OK,
    summary="List the authenticated user's notifications",
    description=(
        "Return every non-soft-deleted notification addressed to the "
        "caller. All statuses (PENDING, QUEUED, PROCESSING, COMPLETED, "
        "FAILED, CANCELLED) are included."
    ),
    responses={
        200: {"description": "Notifications retrieved."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
    },
)
async def list_notifications(
    current_user: User = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
) -> APIResponse[NotificationListResponse]:
    async with translate_service_errors():
        notifications = await service.list_user_notifications(
            current_user.id
        )
    return APIResponse[NotificationListResponse](
        success=True,
        message="Notifications retrieved.",
        data=NotificationListResponse(
            notifications=[
                NotificationResponse.model_validate(n)
                for n in notifications
            ],
            count=len(notifications),
        ),
    )


# GET /notifications/{notification_id}


@router.get(
    "/{notification_id}",
    response_model=APIResponse[NotificationResponse],
    status_code=status.HTTP_200_OK,
    summary="Get a notification by id",
    description=(
        "Return a notification the caller owns. Returns 404 for unknown "
        "ids, soft-deleted notifications, and notifications owned by "
        "another user."
    ),
    responses={
        200: {"description": "Notification retrieved."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
        404: {"description": "Notification not found, soft-deleted, or not owned by the caller."},
    },
)
async def get_notification(
    notification_id: NotificationIdPath,
    current_user: User = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
) -> APIResponse[NotificationResponse]:
    async with translate_service_errors():
        notification = await _owned_notification(
            notification_id, current_user, service
        )
    return APIResponse[NotificationResponse](
        success=True,
        message="Notification retrieved.",
        data=NotificationResponse.model_validate(notification),
    )


# PUT /notifications/{notification_id}


@router.put(
    "/{notification_id}",
    response_model=APIResponse[NotificationResponse],
    status_code=status.HTTP_200_OK,
    summary="Update notification metadata",
    description=(
        "Partially update the caller's notification. Only fields the "
        "client explicitly includes in the request body are forwarded "
        "to the service; fields the client omits are left unchanged. "
        "``user_id``, ``notification_type``, and ``status`` are "
        "server-managed and excluded from the payload."
    ),
    responses={
        200: {"description": "Notification updated."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
        404: {"description": "Notification not found, soft-deleted, or not owned by the caller."},
        422: {"description": "Validation error (empty title, inconsistent schedule, ...)."},
    },
)
async def update_notification(
    notification_id: NotificationIdPath,
    payload: UpdateNotificationRequest,
    current_user: User = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
) -> APIResponse[NotificationResponse]:
    async with translate_service_errors():
        await _owned_notification(notification_id, current_user, service)
        notification = await service.update_notification(
            notification_id, **_explicit_kwargs(payload)
        )
    return APIResponse[NotificationResponse](
        success=True,
        message="Notification updated.",
        data=NotificationResponse.model_validate(notification),
    )


# PATCH /notifications/{notification_id}/cancel


@router.patch(
    "/{notification_id}/cancel",
    response_model=APIResponse[NotificationResponse],
    status_code=status.HTTP_200_OK,
    summary="Cancel a notification",
    description=(
        "Cancel a notification in PENDING or QUEUED. The notification's "
        "status is set to CANCELLED. Notifications in PROCESSING, "
        "COMPLETED, FAILED, or CANCELLED return 422."
    ),
    responses={
        200: {"description": "Notification cancelled."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
        404: {"description": "Notification not found, soft-deleted, or not owned by the caller."},
        422: {"description": "Notification is not in a cancellable state."},
    },
)
async def cancel_notification(
    notification_id: NotificationIdPath,
    payload: CancelNotificationRequest,
    current_user: User = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
) -> APIResponse[NotificationResponse]:
    async with translate_service_errors():
        await _owned_notification(notification_id, current_user, service)
        notification = await service.cancel_notification(notification_id)
    return APIResponse[NotificationResponse](
        success=True,
        message="Notification cancelled.",
        data=NotificationResponse.model_validate(notification),
    )


# PATCH /notifications/{notification_id}/expire


@router.patch(
    "/{notification_id}/expire",
    response_model=APIResponse[NotificationResponse],
    status_code=status.HTTP_200_OK,
    summary="Expire a notification",
    description=(
        "Expire a notification in PENDING or QUEUED. The notification's "
        "status is set to FAILED (an expired notification is, by "
        "definition, one that could not be delivered in time). "
        "Notifications in PROCESSING, COMPLETED, FAILED, or CANCELLED "
        "return 422."
    ),
    responses={
        200: {"description": "Notification expired."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
        404: {"description": "Notification not found, soft-deleted, or not owned by the caller."},
        422: {"description": "Notification is not in an expirable state."},
    },
)
async def expire_notification(
    notification_id: NotificationIdPath,
    payload: ExpireNotificationRequest,
    current_user: User = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
) -> APIResponse[NotificationResponse]:
    async with translate_service_errors():
        await _owned_notification(notification_id, current_user, service)
        notification = await service.expire_notification(notification_id)
    return APIResponse[NotificationResponse](
        success=True,
        message="Notification expired.",
        data=NotificationResponse.model_validate(notification),
    )


# DELETE /notifications/{notification_id}


@router.delete(
    "/{notification_id}",
    response_model=APIResponse[None],
    status_code=status.HTTP_200_OK,
    summary="Delete a notification",
    description=(
        "Soft-delete the caller's notification. Returns 404 for unknown "
        "ids, soft-deleted notifications, and notifications owned by "
        "another user."
    ),
    responses={
        200: {"description": "Notification deleted."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
        404: {"description": "Notification not found, soft-deleted, or not owned by the caller."},
    },
)
async def delete_notification(
    notification_id: NotificationIdPath,
    current_user: User = Depends(get_current_user),
    service: NotificationService = Depends(get_notification_service),
) -> APIResponse[None]:
    async with translate_service_errors():
        await _owned_notification(notification_id, current_user, service)
        await service.delete_notification(notification_id)
    return success_response(
        data=None, message="Notification deleted successfully."
    )
