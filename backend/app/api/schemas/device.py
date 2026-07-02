

from __future__ import annotations

from pydantic import ConfigDict, Field

from app.models.device import Platform
from app.schemas.base import SchemaBase
from app.schemas.device import DeviceRead


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class RegisterDeviceRequest(SchemaBase):
    """Payload accepted by ``POST /devices``.

    ``user_id`` is intentionally absent — the authenticated
    principal (resolved by :func:`get_current_user`) is the
    owner. Clients cannot register a device on behalf of
    another user.
    """

    model_config = ConfigDict(extra="forbid")

    device_token: str = Field(
        ...,
        min_length=1,
        max_length=512,
        description="Push-provider credential (FCM / APNs / Web-Push).",
    )
    platform: Platform = Field(..., description="Push-provider platform.")
    device_name: str | None = Field(default=None, description="Optional human-readable label.")
    device_model: str | None = Field(default=None, description="Hardware model, e.g. 'Pixel 8'.")
    os_version: str | None = Field(default=None, description="OS version string, e.g. 'Android 14'.")
    app_version: str | None = Field(default=None, description="Client app version, e.g. '1.2.3'.")


class UpdateDeviceRequest(SchemaBase):
    """Payload accepted by ``PUT /devices/{device_id}``.

    Mutable metadata only. ``is_active`` has its own endpoints
    (``PATCH /devices/{id}/activate`` / ``.../deactivate``)
    and ``device_token`` has ``PATCH /devices/{id}/token``;
    they are excluded here so a metadata update cannot
    accidentally change them.
    """

    model_config = ConfigDict(extra="forbid")

    device_name: str | None = Field(default=None, description="New human-readable label.")
    device_model: str | None = Field(default=None, description="New hardware model.")
    os_version: str | None = Field(default=None, description="New OS version string.")
    app_version: str | None = Field(default=None, description="New client app version.")


class UpdateDeviceTokenRequest(SchemaBase):
    """Payload accepted by ``PATCH /devices/{device_id}/token``."""

    model_config = ConfigDict(extra="forbid")

    device_token: str = Field(
        ...,
        min_length=1,
        max_length=512,
        description="Replacement push-provider credential.",
    )


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class DeviceResponse(DeviceRead):
    """Public representation of a device. Never carries ``device_token``."""


class RegisterDeviceResponse(DeviceResponse):
    """Response of ``POST /devices`` — the registered device.

    Same shape as :class:`DeviceResponse`; kept as a separate
    class so OpenAPI documents a stable ``RegisterDeviceResponse``
    title for the create endpoint.
    """


class DeviceListResponse(SchemaBase):
    """Response of ``GET /devices``.

    Wraps the page of devices plus a ``count`` so the client
    doesn't have to count on the wire. ``count`` is the
    number of devices in the returned ``devices`` list; the
    service does not paginate in this module (pagination /
    filtering / search are explicitly out of scope per the
    spec).
    """

    devices: list[DeviceResponse] = Field(..., description="Owned devices (current page).")
    count: int = Field(..., description="Number of devices in the current page.")
