"""Device Management HTTP API (v1)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from app.api.dependencies import get_current_user, translate_service_errors
from app.api.schemas.device import (
    DeviceListResponse,
    DeviceResponse,
    RegisterDeviceRequest,
    RegisterDeviceResponse,
    UpdateDeviceRequest,
    UpdateDeviceTokenRequest,
)
from app.models.user import User
from app.schemas.response import APIResponse
from app.services.dependencies import get_device_service
from app.services.device_service import DeviceService
from app.services.exceptions import NotFoundException
from app.utils.responses import success_response


router = APIRouter(
    prefix="/devices",
    tags=["devices"],
)



# FastAPI's Path(..., description=...) runs UUID validation
# before the handler; an invalid UUID returns 422, not 404.
# A 404-then-422 mix would leak "this UUID format is wrong"
# before the handler has a chance to mask ownership.
DeviceIdPath = Annotated[
    uuid.UUID,
    Path(..., description="Device identifier (UUID)."),
]


async def _owned_device(
    device_id: uuid.UUID,
    current_user: User,
    service: DeviceService,
):
    """Load the device and assert the caller owns it.

    Cross-tenant access returns 404 (not 403) so a probing
    client cannot distinguish "device does not exist" from
    "device exists but belongs to someone else".
    """
    device = await service.get_device_by_id(device_id)
    if device is None or device.user_id != current_user.id:
        raise NotFoundException(
            f"Device {device_id} not found", code="device_not_found"
        )
    return device


# POST /devices


@router.post(
    "",
    response_model=APIResponse[RegisterDeviceResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Register a device for the authenticated user",
    description=(
        "Register a push-notification device under the caller's user id. "
        "Idempotent: re-registering a token the same user already owns "
        "returns the existing device. A token already held by another "
        "user's live device returns 409."
    ),
    responses={
        201: {"description": "Device registered (or already known)."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
        409: {"description": "Token is already registered to another user's device."},
        422: {"description": "Validation error (invalid platform, empty token, ...)."},
    },
)
async def register_device(
    payload: RegisterDeviceRequest,
    current_user: User = Depends(get_current_user),
    service: DeviceService = Depends(get_device_service),
) -> APIResponse[RegisterDeviceResponse]:
    async with translate_service_errors():
        device = await service.register_device(
            user_id=current_user.id,
            device_token=payload.device_token,
            platform=payload.platform,
            device_name=payload.device_name,
            device_model=payload.device_model,
            os_version=payload.os_version,
            app_version=payload.app_version,
        )
    return APIResponse[RegisterDeviceResponse](
        success=True,
        message="Device registered.",
        data=RegisterDeviceResponse.model_validate(device),
    )


# GET /devices


@router.get(
    "",
    response_model=APIResponse[DeviceListResponse],
    status_code=status.HTTP_200_OK,
    summary="List the authenticated user's devices",
    description=(
        "Return every non-soft-deleted device owned by the caller. "
        "Both active and inactive devices are included."
    ),
    responses={
        200: {"description": "Devices retrieved."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
    },
)
async def list_devices(
    current_user: User = Depends(get_current_user),
    service: DeviceService = Depends(get_device_service),
) -> APIResponse[DeviceListResponse]:
    async with translate_service_errors():
        devices = await service.list_user_devices(current_user.id)
    return APIResponse[DeviceListResponse](
        success=True,
        message="Devices retrieved.",
        data=DeviceListResponse(
            devices=[DeviceResponse.model_validate(d) for d in devices],
            count=len(devices),
        ),
    )


# GET /devices/{device_id}


@router.get(
    "/{device_id}",
    response_model=APIResponse[DeviceResponse],
    status_code=status.HTTP_200_OK,
    summary="Get a device by id",
    description=(
        "Return a device the caller owns. Returns 404 for unknown ids, "
        "soft-deleted devices, and devices owned by another user."
    ),
    responses={
        200: {"description": "Device retrieved."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
        404: {"description": "Device not found, soft-deleted, or not owned by the caller."},
    },
)
async def get_device(
    device_id: DeviceIdPath,
    current_user: User = Depends(get_current_user),
    service: DeviceService = Depends(get_device_service),
) -> APIResponse[DeviceResponse]:
    async with translate_service_errors():
        device = await _owned_device(device_id, current_user, service)
    return APIResponse[DeviceResponse](
        success=True,
        message="Device retrieved.",
        data=DeviceResponse.model_validate(device),
    )


# PUT /devices/{device_id}


@router.put(
    "/{device_id}",
    response_model=APIResponse[DeviceResponse],
    status_code=status.HTTP_200_OK,
    summary="Update device metadata",
    description=(
        "Partially update the caller's device. Only ``device_name``, "
        "``device_model``, ``os_version``, and ``app_version`` are mutable "
        "through this endpoint. Token rotation and active state have their "
        "own endpoints."
    ),
    responses={
        200: {"description": "Device updated."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
        404: {"description": "Device not found, soft-deleted, or not owned by the caller."},
        422: {"description": "Validation error."},
    },
)
async def update_device(
    device_id: DeviceIdPath,
    payload: UpdateDeviceRequest,
    current_user: User = Depends(get_current_user),
    service: DeviceService = Depends(get_device_service),
) -> APIResponse[DeviceResponse]:
    async with translate_service_errors():
        await _owned_device(device_id, current_user, service)
        device = await service.update_device(
            device_id,
            device_name=payload.device_name,
            device_model=payload.device_model,
            os_version=payload.os_version,
            app_version=payload.app_version,
        )
    return APIResponse[DeviceResponse](
        success=True,
        message="Device updated.",
        data=DeviceResponse.model_validate(device),
    )


# PATCH /devices/{device_id}/token


@router.patch(
    "/{device_id}/token",
    response_model=APIResponse[DeviceResponse],
    status_code=status.HTTP_200_OK,
    summary="Rotate a device's push token",
    description=(
        "Replace the device's push-provider credential. The new token must "
        "not be empty; if it is already held by another live device the call "
        "is rejected with 409. ``last_seen`` is bumped on every successful "
        "rotation (and on a no-op same-token call)."
    ),
    responses={
        200: {"description": "Token rotated."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
        404: {"description": "Device not found, soft-deleted, or not owned by the caller."},
        409: {"description": "Token is already registered to another device."},
        422: {"description": "Validation error (empty token, ...)."},
    },
)
async def update_device_token(
    device_id: DeviceIdPath,
    payload: UpdateDeviceTokenRequest,
    current_user: User = Depends(get_current_user),
    service: DeviceService = Depends(get_device_service),
) -> APIResponse[DeviceResponse]:
    async with translate_service_errors():
        await _owned_device(device_id, current_user, service)
        device = await service.update_device_token(
            device_id, payload.device_token
        )
    return APIResponse[DeviceResponse](
        success=True,
        message="Token rotated.",
        data=DeviceResponse.model_validate(device),
    )


# PATCH /devices/{device_id}/activate


@router.patch(
    "/{device_id}/activate",
    response_model=APIResponse[DeviceResponse],
    status_code=status.HTTP_200_OK,
    summary="Activate a device",
    description=(
        "Mark the caller's device as active (eligible to receive pushes). "
        "Idempotent: an already-active device returns 200 unchanged."
    ),
    responses={
        200: {"description": "Device activated."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
        404: {"description": "Device not found, soft-deleted, or not owned by the caller."},
    },
)
async def activate_device(
    device_id: DeviceIdPath,
    current_user: User = Depends(get_current_user),
    service: DeviceService = Depends(get_device_service),
) -> APIResponse[DeviceResponse]:
    async with translate_service_errors():
        await _owned_device(device_id, current_user, service)
        device = await service.activate_device(device_id)
    return APIResponse[DeviceResponse](
        success=True,
        message="Device activated.",
        data=DeviceResponse.model_validate(device),
    )


# PATCH /devices/{device_id}/deactivate


@router.patch(
    "/{device_id}/deactivate",
    response_model=APIResponse[DeviceResponse],
    status_code=status.HTTP_200_OK,
    summary="Deactivate a device",
    description=(
        "Mark the caller's device as inactive (not eligible to receive "
        "pushes). Idempotent: an already-inactive device returns 200 unchanged."
    ),
    responses={
        200: {"description": "Device deactivated."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
        404: {"description": "Device not found, soft-deleted, or not owned by the caller."},
    },
)
async def deactivate_device(
    device_id: DeviceIdPath,
    current_user: User = Depends(get_current_user),
    service: DeviceService = Depends(get_device_service),
) -> APIResponse[DeviceResponse]:
    async with translate_service_errors():
        await _owned_device(device_id, current_user, service)
        device = await service.deactivate_device(device_id)
    return APIResponse[DeviceResponse](
        success=True,
        message="Device deactivated.",
        data=DeviceResponse.model_validate(device),
    )


# DELETE /devices/{device_id}


@router.delete(
    "/{device_id}",
    response_model=APIResponse[None],
    status_code=status.HTTP_200_OK,
    summary="Delete a device",
    description=(
        "Soft-delete the caller's device. Idempotent at the response level: "
        "a device that is already soft-deleted returns 404 (the resource is "
        "no longer accessible). A device that is not owned by the caller "
        "also returns 404 to avoid leaking existence."
    ),
    responses={
        200: {"description": "Device deleted."},
        401: {"description": "Missing or invalid Bearer token."},
        403: {"description": "User is inactive."},
        404: {"description": "Device not found, soft-deleted, or not owned by the caller."},
    },
)
async def delete_device(
    device_id: DeviceIdPath,
    current_user: User = Depends(get_current_user),
    service: DeviceService = Depends(get_device_service),
) -> APIResponse[None]:
    async with translate_service_errors():
        await _owned_device(device_id, current_user, service)
        await service.delete_device(device_id)
    return success_response(data=None, message="Device deleted successfully.")
