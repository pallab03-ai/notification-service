"""Health-endpoint tests."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Strip APP_NAME/APP_VERSION so defaults are exercised."""
    monkeypatch.delenv("APP_NAME", raising=False)
    monkeypatch.delenv("APP_VERSION", raising=False)
    yield


class TestHealthEndpoint:
    def test_returns_200(self, client: TestClient) -> None:
        response = client.get("/health")
        assert response.status_code == 200

    def test_response_envelope_shape(self, client: TestClient) -> None:
        body = client.get("/health").json()
        assert body["success"] is True
        assert isinstance(body["message"], str) and body["message"]
        assert isinstance(body["data"], dict)
        assert "timestamp" in body

    def test_payload_values_default(self, client: TestClient, clean_env: None) -> None:
        data = client.get("/health").json()["data"]
        assert data["status"] == "healthy"
        assert data["service"] == "push-notification-backend"
        assert data["version"] == "1.0.0"

    def test_payload_values_honour_env(
        self,
        client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # Re-build a client that picks up the new env values.
        monkeypatch.setenv("APP_NAME", "demo-service")
        monkeypatch.setenv("APP_VERSION", "9.9.9")
        from fastapi import FastAPI
        from app.api.v1 import api_router
        from app.middleware import RequestLoggingMiddleware, register_exception_handlers

        application = FastAPI()
        register_exception_handlers(application)
        application.add_middleware(RequestLoggingMiddleware)
        application.include_router(api_router)
        with TestClient(application) as fresh_client:
            data = fresh_client.get("/health").json()["data"]
        assert data["service"] == "demo-service"
        assert data["version"] == "9.9.9"

    def test_content_type(self, client: TestClient) -> None:
        response = client.get("/health")
        assert response.headers["content-type"].startswith("application/json")


class TestLivenessEndpoint:
    def test_returns_200(self, client: TestClient) -> None:
        assert client.get("/health/live").status_code == 200

    def test_payload(self, client: TestClient) -> None:
        body = client.get("/health/live").json()
        assert body["success"] is True
        assert body["data"] == {"status": "alive"}


class TestReadinessEndpoint:
    def test_returns_200(self, client: TestClient) -> None:
        assert client.get("/health/ready").status_code == 200

    def test_payload(self, client: TestClient) -> None:
        body = client.get("/health/ready").json()
        assert body["success"] is True
        assert body["data"] == {"status": "ready"}


class TestOpenAPIMetadata:
    def test_openapi_documents_health(self, client: TestClient) -> None:
        spec = client.get("/openapi.json").json()
        assert "/health" in spec["paths"]
        assert "/health/live" in spec["paths"]
        assert "/health/ready" in spec["paths"]
        for path in ("/health", "/health/live", "/health/ready"):
            assert "get" in spec["paths"][path]
