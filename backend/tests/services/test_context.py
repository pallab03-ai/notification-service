"""Tests for :mod:`app.services.context` — the request-scoped :class:`ServiceContext`.

The context is the cross-cutting value object that travels with
every service call. These tests verify:

* the model is a Pydantic ``BaseModel``
* the six fields exist with the right types and defaults
* ``metadata`` rejects unknown attributes (``extra='forbid'``)
* the model is JSON-serialisable and round-trips
* ``with_user`` returns a copy, not a mutation
* ``merge_metadata`` mutates ``metadata`` (the one allowed
  mutation target)
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from app.services.context import ServiceContext


# ---------------------------------------------------------------------------
# Type and field shape
# ---------------------------------------------------------------------------


def test_service_context_is_pydantic_basemodel() -> None:
    assert issubclass(ServiceContext, BaseModel)


def test_all_six_fields_present() -> None:
    fields = ServiceContext.model_fields
    assert set(fields.keys()) == {
        "request_id",
        "user_id",
        "correlation_id",
        "trace_id",
        "timestamp",
        "metadata",
    }


def test_default_values() -> None:
    ctx = ServiceContext()
    assert ctx.request_id is None
    assert ctx.user_id is None
    assert ctx.correlation_id is None
    assert ctx.trace_id is None
    assert isinstance(ctx.timestamp, datetime)
    assert ctx.metadata == {}


def test_timestamp_defaults_to_utc() -> None:
    ctx = ServiceContext()
    assert ctx.timestamp.tzinfo is not None
    assert ctx.timestamp.utcoffset() == timedelta(0)


def test_timestamp_default_is_recent() -> None:
    ctx = ServiceContext()
    now = datetime.now(timezone.utc)
    assert now - ctx.timestamp < timedelta(seconds=2)


# ---------------------------------------------------------------------------
# Field assignment
# ---------------------------------------------------------------------------


def test_set_all_fields() -> None:
    rid = uuid.uuid4()
    uid = uuid.uuid4()
    cid = uuid.uuid4()
    tid = uuid.uuid4()
    ts = datetime.now(timezone.utc)
    ctx = ServiceContext(
        request_id=rid,
        user_id=uid,
        correlation_id=cid,
        trace_id=tid,
        timestamp=ts,
        metadata={"x": 1},
    )
    assert ctx.request_id == rid
    assert ctx.user_id == uid
    assert ctx.correlation_id == cid
    assert ctx.trace_id == tid
    assert ctx.timestamp == ts
    assert ctx.metadata == {"x": 1}


def test_uuid_string_is_coerced() -> None:
    """Pydantic v2 coerces ``str`` to ``UUID`` for typed fields."""
    ctx = ServiceContext(request_id="12345678-1234-5678-1234-567812345678")
    assert isinstance(ctx.request_id, uuid.UUID)


def test_extra_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        ServiceContext(unknown_field="x")


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------


def test_model_dump_json_serialisable() -> None:
    ctx = ServiceContext(user_id=uuid.uuid4(), metadata={"k": "v"})
    payload = ctx.model_dump_json()
    assert isinstance(payload, str)
    # Round-trips through ``json.loads``.
    parsed = json.loads(payload)
    assert parsed["metadata"] == {"k": "v"}


def test_model_round_trip() -> None:
    original = ServiceContext(
        request_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        correlation_id=uuid.uuid4(),
        trace_id=uuid.uuid4(),
        metadata={"k": "v", "n": 1},
    )
    restored = ServiceContext.model_validate_json(original.model_dump_json())
    assert restored == original


def test_model_dump_is_plain_dict() -> None:
    ctx = ServiceContext()
    d = ctx.model_dump()
    assert isinstance(d, dict)
    assert "metadata" in d
    assert "timestamp" in d


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def test_with_user_returns_new_instance() -> None:
    original = ServiceContext()
    uid = uuid.uuid4()
    updated = original.with_user(uid)
    assert updated is not original
    assert updated.user_id == uid
    assert original.user_id is None  # original untouched


def test_with_user_preserves_other_fields() -> None:
    rid = uuid.uuid4()
    original = ServiceContext(request_id=rid, metadata={"k": "v"})
    updated = original.with_user(uuid.uuid4())
    assert updated.request_id == rid
    assert updated.metadata == {"k": "v"}


def test_merge_metadata_adds_keys() -> None:
    ctx = ServiceContext()
    ctx.merge_metadata(a=1, b=2)
    assert ctx.metadata == {"a": 1, "b": 2}


def test_merge_metadata_overwrites_existing_keys() -> None:
    ctx = ServiceContext(metadata={"a": 1})
    ctx.merge_metadata(a=2)
    assert ctx.metadata["a"] == 2


def test_merge_metadata_with_no_args_is_noop() -> None:
    ctx = ServiceContext(metadata={"a": 1})
    ctx.merge_metadata()
    assert ctx.metadata == {"a": 1}


def test_merge_metadata_does_not_corrupt_other_fields() -> None:
    rid = uuid.uuid4()
    ctx = ServiceContext(request_id=rid)
    ctx.merge_metadata(k="v")
    assert ctx.request_id == rid
    assert ctx.metadata == {"k": "v"}


# ---------------------------------------------------------------------------
# Identity / equality
# ---------------------------------------------------------------------------


def test_equal_when_all_fields_match() -> None:
    rid = uuid.uuid4()
    ts = datetime.now(timezone.utc)
    a = ServiceContext(request_id=rid, timestamp=ts)
    b = ServiceContext(request_id=rid, timestamp=ts)
    assert a == b


def test_unequal_when_any_field_differs() -> None:
    a = ServiceContext(request_id=uuid.uuid4())
    b = ServiceContext(request_id=uuid.uuid4())
    assert a != b
