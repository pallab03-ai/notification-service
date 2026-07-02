"""Tests for the global exception handlers."""

# NOTE: deliberately do NOT use ``from __future__ import annotations`` here.
# Stringified annotations hide Pydantic models from FastAPI's dependency
# analyser, which then treats body parameters as query parameters.

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from app.api.v1 import api_router
from app.middleware import RequestLoggingMiddleware, register_exception_handlers


def _build_test_app(extra_routes: bool = True) -> FastAPI:
    application = FastAPI()
    register_exception_handlers(application)
    application.add_middleware(RequestLoggingMiddleware)
    application.include_router(api_router)

    if extra_routes:

        class Payload(BaseModel):
            email: str = Field(min_length=3)

        @application.get("/boom-http")
        async def boom_http() -> None:
            raise HTTPException(status_code=418, detail="I am a teapot")

        @application.get("/boom-http-no-detail")
        async def boom_http_no_detail() -> None:
            raise HTTPException(status_code=404)

        @application.post("/boom-validation")
        async def boom_validation(payload: Payload) -> dict[str, str]:
            return {"email": payload.email}

        @application.get("/boom-unhandled")
        async def boom_unhandled() -> None:
            raise RuntimeError("database kaboom")

        @application.get("/boom-pydantic")
        async def boom_pydantic() -> dict[str, str]:
            # Force a Pydantic ValidationError at runtime.
            Payload(email="x")  # type: ignore[call-arg]
            return {}

    return application


class TestHTTPExceptionHandler:
    def test_known_status_returns_envelope(self) -> None:
        with TestClient(_build_test_app()) as client:
            response = client.get("/boom-http")
        assert response.status_code == 418
        body = response.json()
        assert body["success"] is False
        assert body["message"] == "I am a teapot"
        assert body["data"]["errors"][0]["code"] == "http_error"

    def test_404_uses_not_found_code(self) -> None:
        with TestClient(_build_test_app()) as client:
            response = client.get("/boom-http-no-detail")
        assert response.status_code == 404
        body = response.json()
        assert body["success"] is False
        assert body["data"]["errors"][0]["code"] == "not_found"

    def test_request_id_propagated(self) -> None:
        with TestClient(_build_test_app()) as client:
            response = client.get(
                "/boom-http",
                headers={"X-Request-ID": "abc-123"},
            )
        assert response.headers.get("X-Request-ID") == "abc-123"

    def test_default_404_for_unknown_route(self) -> None:
        with TestClient(_build_test_app(extra_routes=False)) as client:
            response = client.get("/this-does-not-exist")
        assert response.status_code == 404
        body = response.json()
        assert body["success"] is False
        assert body["data"]["errors"][0]["code"] == "not_found"


class TestRequestValidationErrorHandler:
    def test_invalid_body_returns_422(self) -> None:
        with TestClient(_build_test_app()) as client:
            response = client.post("/boom-validation", json={"email": "x"})
        assert response.status_code == 422
        body = response.json()
        assert body["success"] is False
        assert "validation" in body["message"].lower()
        errors = body["data"]["errors"]
        assert len(errors) >= 1
        assert errors[0]["code"] == "validation_error"
        assert errors[0]["field"] is not None

    def test_missing_field_includes_field_path(self) -> None:
        with TestClient(_build_test_app()) as client:
            response = client.post("/boom-validation", json={})
        assert response.status_code == 422
        errors = response.json()["data"]["errors"]
        assert any("email" in (e.get("field") or "") for e in errors)


class TestUnhandledExceptionHandler:
    def test_runtime_error_returns_500(self) -> None:
        with TestClient(_build_test_app(), raise_server_exceptions=False) as client:
            response = client.get("/boom-unhandled")
        assert response.status_code == 500
        body = response.json()
        assert body["success"] is False
        assert body["data"]["errors"][0]["code"] == "internal_error"

    def test_does_not_leak_stack_trace(self) -> None:
        with TestClient(_build_test_app(), raise_server_exceptions=False) as client:
            response = client.get("/boom-unhandled")
        body_text = response.text
        for forbidden in ("Traceback", "RuntimeError", "database kaboom", 'File "'):
            assert forbidden not in body_text, (
                f"Client response must not contain '{forbidden}'"
            )

    def test_returns_request_id_header(self) -> None:
        with TestClient(_build_test_app(), raise_server_exceptions=False) as client:
            response = client.get("/boom-unhandled")
        assert "X-Request-ID" in response.headers
        assert response.headers["X-Request-ID"]


class TestEnvelopeConsistency:
    def test_all_handlers_emit_envelope_keys(self) -> None:
        with TestClient(_build_test_app(), raise_server_exceptions=False) as client:
            responses = [
                client.get("/health"),
                client.get("/boom-http"),
                client.post("/boom-validation", json={"email": "x"}),
                client.get("/boom-unhandled"),
            ]
        for response in responses:
            body = response.json()
            assert set(body.keys()) >= {"success", "message", "data", "timestamp"}
            assert isinstance(body["success"], bool)
            assert isinstance(body["message"], str)
