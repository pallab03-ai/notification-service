"""Health-check endpoints (process-level only)."""

from __future__ import annotations

import os

from fastapi import APIRouter, status

from app.schemas.response import APIResponse
from app.utils.responses import success_response

router = APIRouter(prefix="/health", tags=["health"])


def _service_name() -> str:
    return os.environ.get("APP_NAME", "push-notification-backend")


def _service_version() -> str:
    return os.environ.get("APP_VERSION", "1.0.0")


@router.get(
    "",
    response_model=APIResponse[dict[str, str]],
    status_code=status.HTTP_200_OK,
    summary="Service metadata",
    description=(
        "Returns the service name, version, and overall health status. "
        "Suitable for human-facing dashboards and uptime checks."
    ),
)
async def health() -> APIResponse[dict[str, str]]:
    return success_response(
        data={
            "status": "healthy",
            "service": _service_name(),
            "version": _service_version(),
        },
        message="Service is healthy.",
    )


@router.get(
    "/live",
    response_model=APIResponse[dict[str, str]],
    status_code=status.HTTP_200_OK,
    summary="Liveness probe",
    description=(
        "Returns 200 OK as long as the application process is able to "
        "serve HTTP traffic. Used by orchestrators (Kubernetes, Docker) "
        "as the liveness probe target."
    ),
)
async def liveness() -> APIResponse[dict[str, str]]:
    return success_response(
        data={"status": "alive"},
        message="Process is alive.",
    )


@router.get(
    "/ready",
    response_model=APIResponse[dict[str, str]],
    status_code=status.HTTP_200_OK,
    summary="Readiness probe",
    description=(
        "Returns 200 OK as long as the application has finished startup. "
        "Used by orchestrators as the readiness probe target. Downstream "
        "dependency checks will be added in a later module."
    ),
)
async def readiness() -> APIResponse[dict[str, str]]:
    return success_response(
        data={"status": "ready"},
        message="Service is ready to serve traffic.",
    )
