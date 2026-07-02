"""Central API router (v1)."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.delivery_logs import router as delivery_logs_router
from app.api.v1.devices import router as devices_router
from app.api.v1.health import router as health_router
from app.api.v1.notifications import router as notifications_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(auth_router)
api_router.include_router(devices_router)
api_router.include_router(notifications_router)
api_router.include_router(delivery_logs_router)

__all__ = ["api_router"]
