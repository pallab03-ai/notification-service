"""Tests for the request-logging middleware."""

from __future__ import annotations

import logging
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import api_router
from app.middleware import RequestLoggingMiddleware, register_exception_handlers


def _build_app() -> FastAPI:
    application = FastAPI()
    register_exception_handlers(application)
    application.add_middleware(RequestLoggingMiddleware)
    application.include_router(api_router)
    return application


class TestRequestIDHandling:
    def test_generates_request_id_when_absent(self) -> None:
        with TestClient(_build_app()) as client:
            response = client.get("/health/live")
        request_id = response.headers.get("X-Request-ID")
        assert request_id is not None
        assert re.match(
            r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$",
            request_id,
        ), "Generated request ID must be a UUID4 string"

    def test_echoes_incoming_request_id(self) -> None:
        with TestClient(_build_app()) as client:
            response = client.get(
                "/health/live",
                headers={"X-Request-ID": "client-correlation-42"},
            )
        assert response.headers.get("X-Request-ID") == "client-correlation-42"

    def test_discards_oversized_incoming_id(self) -> None:
        oversized = "a" * 200
        with TestClient(_build_app()) as client:
            response = client.get(
                "/health/live",
                headers={"X-Request-ID": oversized},
            )
        echoed = response.headers.get("X-Request-ID")
        assert echoed is not None
        assert echoed != oversized
        assert len(echoed) <= 128


class TestLogEmission:
    def test_emits_completion_log(
        self,
        client: TestClient,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        caplog.set_level(logging.INFO, logger="app.middleware.request_logging")
        client.get(
            "/health",
            headers={"X-Request-ID": "rid-log-1"},
        )
        records = [r for r in caplog.records if r.name == "app.middleware.request_logging"]
        completion = [r for r in records if r.message == "Request completed"]
        assert completion, "Expected a 'Request completed' log record"
        record = completion[-1]
        assert record.levelno == logging.INFO
        assert record.method == "GET"
        assert record.path == "/health"
        assert record.status_code == 200
        assert record.request_id == "rid-log-1"
        assert isinstance(record.duration_ms, (int, float))
        assert record.duration_ms >= 0
        assert record.client_ip

    def test_health_endpoint_logged(
        self,
        client: TestClient,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        caplog.set_level(logging.INFO, logger="app.middleware.request_logging")
        client.get("/health/live")
        paths = [getattr(r, "path", None) for r in caplog.records]
        assert "/health/live" in paths

    def test_uncaught_exception_logged(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        from fastapi import APIRouter

        application = FastAPI()
        register_exception_handlers(application)
        application.add_middleware(RequestLoggingMiddleware)
        router = APIRouter()

        @router.get("/raise")
        async def _raise() -> None:
            raise RuntimeError("intentional")

        application.include_router(router)

        caplog.set_level(logging.ERROR, logger="app.middleware.request_logging")
        with TestClient(application, raise_server_exceptions=False) as c:
            c.get("/raise")

        unhandled = [
            r
            for r in caplog.records
            if r.name == "app.middleware.request_logging"
            and r.message == "Unhandled error processing request"
        ]
        assert unhandled, "Expected an 'Unhandled error' log record"
        assert unhandled[-1].exc_info is not None


class TestSensitiveDataNotLogged:
    SECRET_TOKEN = "super-secret-bearer-token"
    SECRET_COOKIE = "session=super-secret-cookie"

    def test_authorization_header_not_logged(
        self,
        client: TestClient,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        caplog.set_level(logging.INFO, logger="app.middleware.request_logging")
        client.get(
            "/health/live",
            headers={"Authorization": f"Bearer {self.SECRET_TOKEN}"},
        )
        joined = "\n".join(r.getMessage() for r in caplog.records)
        assert self.SECRET_TOKEN not in joined
        assert "Bearer" not in joined or self.SECRET_TOKEN not in joined

    def test_cookie_header_not_logged(
        self,
        client: TestClient,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        caplog.set_level(logging.INFO, logger="app.middleware.request_logging")
        client.get("/health/live", headers={"Cookie": self.SECRET_COOKIE})
        joined = "\n".join(r.getMessage() for r in caplog.records)
        assert self.SECRET_COOKIE not in joined

    def test_request_body_not_logged(
        self,
        client: TestClient,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        caplog.set_level(logging.INFO, logger="app.middleware.request_logging")
        secret_body = {"password": "hunter2"}
        client.post(
            "/health/live",  # 405 expected; the middleware must still not log the body
            json=secret_body,
        )
        joined = "\n".join(r.getMessage() for r in caplog.records)
        assert "hunter2" not in joined
        assert "password" not in joined


class TestProcessingTime:
    def test_processing_time_increases_with_slow_endpoint(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        from fastapi import APIRouter
        import time as _time

        application = FastAPI()
        register_exception_handlers(application)
        application.add_middleware(RequestLoggingMiddleware)
        router = APIRouter()

        @router.get("/slow")
        async def _slow() -> dict[str, str]:
            _time.sleep(0.02)
            return {"ok": "yes"}

        application.include_router(router)

        caplog.set_level(logging.INFO, logger="app.middleware.request_logging")
        with TestClient(application) as c:
            c.get("/slow")

        completion = [
            r
            for r in caplog.records
            if r.name == "app.middleware.request_logging"
            and r.message == "Request completed"
        ]
        assert completion
        duration = completion[-1].duration_ms
        assert duration >= 10, f"Expected duration_ms >= 10, got {duration}"


class TestClientIPExtraction:
    def test_uses_direct_client_host(
        self,
        client: TestClient,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        caplog.set_level(logging.INFO, logger="app.middleware.request_logging")
        client.get("/health/live")
        completion = [
            r
            for r in caplog.records
            if r.name == "app.middleware.request_logging"
            and r.message == "Request completed"
        ]
        assert completion
        assert getattr(completion[-1], "client_ip", None)

    def test_uses_x_forwarded_for_when_present(
        self,
        client: TestClient,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        caplog.set_level(logging.INFO, logger="app.middleware.request_logging")
        client.get(
            "/health/live",
            headers={"X-Forwarded-For": "203.0.113.7, 10.0.0.1"},
        )
        completion = [
            r
            for r in caplog.records
            if r.name == "app.middleware.request_logging"
            and r.message == "Request completed"
        ]
        assert completion
        assert completion[-1].client_ip == "203.0.113.7"
