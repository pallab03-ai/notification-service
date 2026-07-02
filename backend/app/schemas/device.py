"""Device Pydantic schemas."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import ConfigDict, Field

from app.models.device import Platform
from app.schemas.base import SchemaBase


class DeviceCreate(SchemaBase):


    model_config = ConfigDict(extra="forbid")

    user_id: UUID = Field(..., description="Identifier of the owning user.")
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


class DeviceRead(SchemaBase):
    """Public representation of a device. Never carries ``device_token``."""

    id: UUID = Field(..., description="Device identifier.")
    user_id: UUID = Field(..., description="Owning user identifier.")
    platform: Platform = Field(..., description="Push-provider platform.")
    device_name: str | None = Field(default=None, description="Optional human-readable label.")
    device_model: str | None = Field(default=None, description="Hardware model.")
    os_version: str | None = Field(default=None, description="OS version string.")
    app_version: str | None = Field(default=None, description="Client app version.")
    is_active: bool = Field(..., description="Whether the device is eligible to receive pushes.")
    last_seen: datetime | None = Field(
        default=None,
        description="Last time the device acknowledged a push (server-managed).",
    )
    created_at: datetime = Field(..., description="Record creation timestamp (UTC).")
    updated_at: datetime = Field(..., description="Last-update timestamp (UTC).")


class DeviceUpdate(SchemaBase):


    model_config = ConfigDict(extra="forbid")

    device_token: str | None = Field(
        default=None,
        min_length=1,
        max_length=512,
        description="New push-provider credential (rare; prefer DeviceTokenUpdate).",
    )
    device_name: str | None = Field(default=None, description="New human-readable label.")
    device_model: str | None = Field(default=None, description="New hardware model.")
    os_version: str | None = Field(default=None, description="New OS version string.")
    app_version: str | None = Field(default=None, description="New client app version.")
    is_active: bool | None = Field(default=None, description="New active flag.")


class DeviceInDB(DeviceRead):

    device_token: str = Field(..., description="Push-provider credential (internal only).")


# Token rotation


class DeviceTokenUpdate(SchemaBase):


    model_config = ConfigDict(extra="forbid")

    device_token: str = Field(
        ...,
        min_length=1,
        max_length=512,
        description="Replacement push-provider credential.",
    )
