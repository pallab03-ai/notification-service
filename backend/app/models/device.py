"""Device ORM model and the platform enumeration."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum as SAEnum, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.database.mixins import SoftDeleteMixin, TimestampMixin, UUIDMixin


class Platform(enum.StrEnum):
    """The push-notification platform a device is registered for."""

    ANDROID = "android"
    IOS = "ios"
    WEB = "web"


class Device(Base, UUIDMixin, TimestampMixin, SoftDeleteMixin):
    """A registered push-notification device.

    Platform is stored as VARCHAR + CHECK rather than a native
    PostgreSQL ENUM so adding a new platform value only needs
    DROP/ADD CONSTRAINT rather than ALTER TYPE.
    """

    __tablename__ = "devices"

    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    device_token: Mapped[str] = mapped_column(
        String(512),
        unique=True,
        nullable=False,
    )
    platform: Mapped[Platform] = mapped_column(
        SAEnum(
            Platform,
            name="device_platform",
            native_enum=False,
            length=20,
            create_constraint=False,
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
        index=True,
    )
    device_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        default=None,
    )
    device_model: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        default=None,
    )
    os_version: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        default=None,
    )
    app_version: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        default=None,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
        index=True,
    )
    last_seen: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
    )
