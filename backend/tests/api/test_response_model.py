"""Tests for the APIResponse envelope and response factories."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.schemas.errors import ErrorCode, ErrorDetail, ErrorPayload
from app.schemas.response import APIResponse
from app.utils.responses import created_response, failure_response, success_response


class TestAPIResponseSchema:
    def test_minimal_success(self) -> None:
        envelope = APIResponse(success=True, message="ok")
        assert envelope.success is True
        assert envelope.message == "ok"
        assert envelope.data is None
        assert isinstance(envelope.timestamp, datetime)
        assert envelope.timestamp.tzinfo is not None

    def test_timestamp_is_utc(self) -> None:
        envelope = APIResponse(success=True, message="ok")
        assert envelope.timestamp.tzinfo == timezone.utc

    def test_data_typed(self) -> None:
        envelope = APIResponse[int](success=True, message="ok", data=42)
        assert envelope.data == 42

    def test_data_omitted_is_none(self) -> None:
        envelope = APIResponse(success=True, message="ok")
        assert envelope.data is None

    def test_json_serialization(self) -> None:
        envelope = APIResponse(success=True, message="ok", data={"x": 1})
        dumped = envelope.model_dump(mode="json")
        assert dumped["success"] is True
        assert dumped["message"] == "ok"
        assert dumped["data"] == {"x": 1}
        assert isinstance(dumped["timestamp"], str)
        assert dumped["timestamp"].endswith("+00:00") or dumped["timestamp"].endswith("Z")

    def test_missing_required_fields_raises(self) -> None:
        with pytest.raises(ValidationError):
            APIResponse()  # type: ignore[call-arg]

    def test_invalid_success_type_raises(self) -> None:
        with pytest.raises(ValidationError):
            APIResponse(success=["not", "a", "bool"], message="ok")  # type: ignore[arg-type]

    def test_generic_payload_types(self) -> None:
        envelope_str = APIResponse[str](success=True, message="ok", data="hello")
        envelope_list = APIResponse[list[int]](success=True, message="ok", data=[1, 2, 3])
        assert envelope_str.data == "hello"
        assert envelope_list.data == [1, 2, 3]


class TestErrorDetailSchema:
    def test_minimal(self) -> None:
        detail = ErrorDetail(code="x", message="y")
        assert detail.code == "x"
        assert detail.message == "y"
        assert detail.field is None

    def test_with_field(self) -> None:
        detail = ErrorDetail(code="x", message="y", field="a.b")
        assert detail.field == "a.b"


class TestErrorPayloadSchema:
    def test_default_empty_list(self) -> None:
        payload = ErrorPayload()
        assert payload.errors == []

    def test_round_trip(self) -> None:
        payload = ErrorPayload(
            errors=[ErrorDetail(code=ErrorCode.VALIDATION_ERROR, message="bad", field="x")]
        )
        assert payload.errors[0].code == ErrorCode.VALIDATION_ERROR
        assert payload.model_dump(mode="json")["errors"][0]["code"] == "validation_error"


class TestResponseFactories:
    def test_success_response_defaults(self) -> None:
        envelope = success_response()
        assert envelope.success is True
        assert envelope.message == "Operation completed."
        assert envelope.data is None

    def test_success_response_custom(self) -> None:
        envelope = success_response(data={"id": 1}, message="done")
        assert envelope.success is True
        assert envelope.data == {"id": 1}
        assert envelope.message == "done"

    def test_failure_response(self) -> None:
        envelope = failure_response(message="nope", data={"x": 1})
        assert envelope.success is False
        assert envelope.message == "nope"
        assert envelope.data == {"x": 1}

    def test_created_response(self) -> None:
        envelope = created_response(data={"id": 99})
        assert envelope.success is True
        assert envelope.data == {"id": 99}
        assert "created" in envelope.message.lower()
