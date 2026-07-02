"""Tests for the Device Pydantic schemas.

Exercises every field-by-field rule the spec called out:
device_token length, platform enum, optional fields, and the
"no token exposure" invariant for the public ``DeviceRead``.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.models.device import Device, Platform
from app.schemas.device import (
    DeviceCreate,
    DeviceInDB,
    DeviceRead,
    DeviceTokenUpdate,
    DeviceUpdate,
)


# ---------------------------------------------------------------------------
# Shared factory
# ---------------------------------------------------------------------------


def _make_device(
    *,
    id: uuid.UUID | None = None,  # noqa: A002
    user_id: uuid.UUID | None = None,
    device_token: str = "secret-fcm-token",
    platform: Platform = Platform.ANDROID,
    device_name: str | None = "Alice's Phone",
    device_model: str | None = "Pixel 8",
    os_version: str | None = "Android 14",
    app_version: str | None = "1.0.0",
    is_active: bool = True,
    last_seen: datetime | None = None,
    is_deleted: bool = False,
) -> Device:
    """Build a populated ``Device`` instance for schema tests.

    All defaults are populated so that ``DeviceRead`` (which
    requires every field) can validate the instance without a
    database flush.
    """
    now = datetime.now(timezone.utc)
    return Device(
        id=id or uuid.uuid4(),
        user_id=user_id or uuid.uuid4(),
        device_token=device_token,
        platform=platform,
        device_name=device_name,
        device_model=device_model,
        os_version=os_version,
        app_version=app_version,
        is_active=is_active,
        last_seen=last_seen,
        is_deleted=is_deleted,
        created_at=now,
        updated_at=now,
    )


# ---------------------------------------------------------------------------
# DeviceCreate
# ---------------------------------------------------------------------------


class TestDeviceCreate:
    def test_accepts_valid_input(self) -> None:
        u = DeviceCreate(
            user_id=uuid.uuid4(),
            device_token="token",
            platform=Platform.ANDROID,
        )
        assert u.platform is Platform.ANDROID
        assert u.device_token == "token"

    def test_user_id_is_required(self) -> None:
        with pytest.raises(ValidationError):
            DeviceCreate(device_token="t", platform=Platform.ANDROID)  # type: ignore[call-arg]

    def test_device_token_is_required(self) -> None:
        with pytest.raises(ValidationError):
            DeviceCreate(user_id=uuid.uuid4(), platform=Platform.ANDROID)  # type: ignore[call-arg]

    def test_platform_is_required(self) -> None:
        with pytest.raises(ValidationError):
            DeviceCreate(user_id=uuid.uuid4(), device_token="t")  # type: ignore[call-arg]

    def test_rejects_empty_token(self) -> None:
        with pytest.raises(ValidationError):
            DeviceCreate(user_id=uuid.uuid4(), device_token="", platform=Platform.ANDROID)

    def test_rejects_overlong_token(self) -> None:
        with pytest.raises(ValidationError):
            DeviceCreate(
                user_id=uuid.uuid4(),
                device_token="x" * 513,
                platform=Platform.ANDROID,
            )

    def test_accepts_max_length_token(self) -> None:
        u = DeviceCreate(
            user_id=uuid.uuid4(),
            device_token="x" * 512,
            platform=Platform.ANDROID,
        )
        assert len(u.device_token) == 512

    def test_accepts_platform_enum_member(self) -> None:
        u = DeviceCreate(
            user_id=uuid.uuid4(),
            device_token="t",
            platform=Platform.IOS,
        )
        assert u.platform is Platform.IOS

    def test_accepts_platform_string_value(self) -> None:
        # Pydantic v2 coerces enum strings transparently.
        u = DeviceCreate(
            user_id=uuid.uuid4(),
            device_token="t",
            platform="web",  # type: ignore[arg-type]
        )
        assert u.platform is Platform.WEB

    def test_rejects_invalid_platform(self) -> None:
        with pytest.raises(ValidationError):
            DeviceCreate(
                user_id=uuid.uuid4(),
                device_token="t",
                platform="windows",  # type: ignore[arg-type]
            )

    def test_optional_fields_default_to_none(self) -> None:
        u = DeviceCreate(
            user_id=uuid.uuid4(),
            device_token="t",
            platform=Platform.ANDROID,
        )
        assert u.device_name is None
        assert u.device_model is None
        assert u.os_version is None
        assert u.app_version is None

    def test_accepts_optional_fields(self) -> None:
        u = DeviceCreate(
            user_id=uuid.uuid4(),
            device_token="t",
            platform=Platform.ANDROID,
            device_name="Phone",
            device_model="Pixel 8",
            os_version="Android 14",
            app_version="1.0.0",
        )
        assert u.device_name == "Phone"
        assert u.device_model == "Pixel 8"
        assert u.os_version == "Android 14"
        assert u.app_version == "1.0.0"

    def test_does_not_carry_id(self) -> None:
        with pytest.raises(ValidationError):
            DeviceCreate(
                user_id=uuid.uuid4(),
                device_token="t",
                platform=Platform.ANDROID,
                id=uuid.uuid4(),  # type: ignore[call-arg]
            )

    def test_does_not_carry_last_seen(self) -> None:
        # ``last_seen`` is server-managed.
        with pytest.raises(ValidationError):
            DeviceCreate(
                user_id=uuid.uuid4(),
                device_token="t",
                platform=Platform.ANDROID,
                last_seen=datetime.now(timezone.utc),  # type: ignore[call-arg]
            )

    def test_does_not_carry_is_active(self) -> None:
        # ``is_active`` defaults to True; clients cannot set it
        # at registration time (the device is active by
        # definition until the server deactivates it).
        with pytest.raises(ValidationError):
            DeviceCreate(
                user_id=uuid.uuid4(),
                device_token="t",
                platform=Platform.ANDROID,
                is_active=False,  # type: ignore[call-arg]
            )

    def test_strips_whitespace(self) -> None:
        u = DeviceCreate(
            user_id=uuid.uuid4(),
            device_token="  token  ",
            platform=Platform.ANDROID,
            device_name="  Phone  ",
        )
        assert u.device_token == "token"
        assert u.device_name == "Phone"


# ---------------------------------------------------------------------------
# DeviceRead
# ---------------------------------------------------------------------------


class TestDeviceRead:
    def test_built_from_device(self) -> None:
        user_id = uuid.uuid4()
        d = _make_device(user_id=user_id, platform=Platform.IOS)
        r = DeviceRead.model_validate(d)
        assert r.id == d.id
        assert r.user_id == user_id
        assert r.platform is Platform.IOS
        assert r.is_active is True

    def test_does_not_expose_device_token(self) -> None:
        d = _make_device(device_token="super-secret-token")
        r = DeviceRead.model_validate(d)
        assert not hasattr(r, "device_token")
        assert "device_token" not in r.model_dump()
        assert "device_token" not in r.model_dump_json()

    def test_does_not_expose_soft_delete_columns(self) -> None:
        d = _make_device(is_deleted=True)
        r = DeviceRead.model_validate(d)
        assert not hasattr(r, "is_deleted")
        assert not hasattr(r, "deleted_at")
        assert "is_deleted" not in r.model_dump()
        assert "deleted_at" not in r.model_dump_json()

    def test_serializes_to_dict(self) -> None:
        r = DeviceRead.model_validate(_make_device())
        d = r.model_dump()
        assert d["platform"] == Platform.ANDROID
        assert d["is_active"] is True
        # Public payload must not contain any credential.
        assert "device_token" not in d

    def test_serializes_to_json(self) -> None:
        r = DeviceRead.model_validate(_make_device())
        j = r.model_dump_json()
        assert "device_token" not in j
        assert "is_deleted" not in j
        assert "android" in j

    def test_includes_last_seen_when_set(self) -> None:
        now = datetime.now(timezone.utc)
        d = _make_device(last_seen=now)
        r = DeviceRead.model_validate(d)
        assert r.last_seen == now

    def test_last_seen_can_be_none(self) -> None:
        d = _make_device(last_seen=None)
        r = DeviceRead.model_validate(d)
        assert r.last_seen is None

    def test_constructible_directly(self) -> None:
        r = DeviceRead(
            id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            platform=Platform.WEB,
            device_name=None,
            device_model=None,
            os_version=None,
            app_version=None,
            is_active=True,
            last_seen=None,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        assert r.platform is Platform.WEB
        assert r.is_active is True


# ---------------------------------------------------------------------------
# DeviceUpdate
# ---------------------------------------------------------------------------


class TestDeviceUpdate:
    def test_all_fields_optional(self) -> None:
        u = DeviceUpdate()
        assert u.device_token is None
        assert u.device_name is None
        assert u.device_model is None
        assert u.os_version is None
        assert u.app_version is None
        assert u.is_active is None

    def test_accepts_partial_update(self) -> None:
        u = DeviceUpdate(device_name="New Phone")
        assert u.device_name == "New Phone"
        assert u.is_active is None

    def test_validates_token_length(self) -> None:
        with pytest.raises(ValidationError):
            DeviceUpdate(device_token="")
        with pytest.raises(ValidationError):
            DeviceUpdate(device_token="x" * 513)

    def test_validates_platform(self) -> None:
        # ``platform`` is excluded from the update schema; the
        # ``extra="forbid"`` policy must reject it.
        with pytest.raises(ValidationError):
            DeviceUpdate(platform="ios")  # type: ignore[call-arg]

    def test_does_not_accept_user_id(self) -> None:
        with pytest.raises(ValidationError):
            DeviceUpdate(user_id=uuid.uuid4())  # type: ignore[call-arg]

    def test_does_not_accept_id(self) -> None:
        with pytest.raises(ValidationError):
            DeviceUpdate(id=uuid.uuid4())  # type: ignore[call-arg]

    def test_does_not_accept_last_seen(self) -> None:
        # ``last_seen`` is server-managed.
        with pytest.raises(ValidationError):
            DeviceUpdate(last_seen=datetime.now(timezone.utc))  # type: ignore[call-arg]

    def test_can_deactivate(self) -> None:
        u = DeviceUpdate(is_active=False)
        assert u.is_active is False

    def test_can_update_token(self) -> None:
        # Token rotation via ``DeviceUpdate`` is allowed but
        # discouraged; ``DeviceTokenUpdate`` is the focused
        # alternative.
        u = DeviceUpdate(device_token="new-token")
        assert u.device_token == "new-token"


# ---------------------------------------------------------------------------
# DeviceInDB
# ---------------------------------------------------------------------------


class TestDeviceInDB:
    def test_inherits_device_read(self) -> None:
        assert issubclass(DeviceInDB, DeviceRead)

    def test_includes_device_token(self) -> None:
        u = DeviceInDB.model_validate(_make_device(device_token="secret"))
        assert u.device_token == "secret"
        assert "device_token" in u.model_dump()

    def test_built_from_device(self) -> None:
        d = _make_device(device_token="secret-token", platform=Platform.IOS)
        u = DeviceInDB.model_validate(d)
        assert u.device_token == "secret-token"
        assert u.platform is Platform.IOS

    def test_token_present_in_json_dump(self) -> None:
        # ``DeviceInDB`` is internal; it carries the token. A
        # test pinning this contract documents that the public
        # layer (HTTP responses) must use ``DeviceRead``
        # instead.
        u = DeviceInDB.model_validate(_make_device(device_token="x"))
        assert "device_token" in u.model_dump_json()


# ---------------------------------------------------------------------------
# DeviceTokenUpdate
# ---------------------------------------------------------------------------


class TestDeviceTokenUpdate:
    def test_accepts_valid_token(self) -> None:
        u = DeviceTokenUpdate(device_token="new-fcm-token")
        assert u.device_token == "new-fcm-token"

    def test_device_token_is_required(self) -> None:
        with pytest.raises(ValidationError):
            DeviceTokenUpdate()  # type: ignore[call-arg]

    def test_rejects_empty_token(self) -> None:
        with pytest.raises(ValidationError):
            DeviceTokenUpdate(device_token="")

    def test_rejects_overlong_token(self) -> None:
        with pytest.raises(ValidationError):
            DeviceTokenUpdate(device_token="x" * 513)

    def test_strips_whitespace(self) -> None:
        u = DeviceTokenUpdate(device_token="  new-token  ")
        assert u.device_token == "new-token"

    def test_does_not_accept_other_fields(self) -> None:
        # ``DeviceTokenUpdate`` is single-field; any extra is
        # rejected.
        with pytest.raises(ValidationError):
            DeviceTokenUpdate(device_token="t", device_name="Phone")  # type: ignore[call-arg]
