"""Versioned (v1) API package.

Exposes the central :data:`api_router` consumed by the application
entrypoint. The router is currently composed of the health endpoints only;
future modules (authentication, devices, notifications) will be
registered here without affecting existing routes.
"""

from app.api.v1.router import api_router

__all__ = ["api_router"]
