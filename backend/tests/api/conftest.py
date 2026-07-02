"""Shared fixtures for the API test suite.

Builds a fully-wired FastAPI application instance — router, exception
handlers, request-logging middleware — that mirrors the production
composition, so tests exercise the real request/response pipeline
without depending on a separate ``app.main`` module.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import api_router
from app.api.v1.auth import router as auth_router
from app.middleware import RequestLoggingMiddleware, register_exception_handlers


@pytest.fixture
def app() -> FastAPI:
    """Construct a FastAPI app identical to the production composition."""
    application = FastAPI(
        title="Push Notification System",
        version="1.0.0",
        description="Test instance of the push-notification API.",
    )
    register_exception_handlers(application)
    application.add_middleware(RequestLoggingMiddleware)
    application.include_router(api_router)
    return application


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    """Starlette TestClient bound to the test app."""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth_client() -> Iterator[TestClient]:
    """TestClient wired ONLY to the auth router.

    Auth-API tests need a clean ``app.dependency_overrides`` slate
    so the auth-specific DI providers can be swapped without
    touching the health / future endpoints. A dedicated fixture
    is the smallest possible change to the shared conftest.
    """
    application = FastAPI(
        title="Push Notification System (auth)",
        version="1.0.0",
    )
    register_exception_handlers(application)
    application.add_middleware(RequestLoggingMiddleware)
    application.include_router(auth_router)
    with TestClient(application) as test_client:
        yield test_client
