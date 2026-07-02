"""User Pydantic schemas."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import ConfigDict, EmailStr, Field

from app.schemas.base import SchemaBase


class UserCreate(SchemaBase):


    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(..., description="Unique login email address.")
    password: str = Field(..., description="Raw password (hashing deferred to auth layer).")
    full_name: str | None = Field(default=None, description="Optional display name.")


class UserRead(SchemaBase):
    """Public representation of a user. Never carries ``password_hash``."""

    id: UUID = Field(..., description="User identifier.")
    email: EmailStr = Field(..., description="Login email address.")
    full_name: str | None = Field(default=None, description="Display name.")
    is_active: bool = Field(..., description="Whether the account can authenticate.")
    is_verified: bool = Field(..., description="Whether the email has been confirmed.")
    created_at: datetime = Field(..., description="Record creation timestamp (UTC).")
    updated_at: datetime = Field(..., description="Last-update timestamp (UTC).")


class UserUpdate(SchemaBase):


    model_config = ConfigDict(extra="forbid")

    email: EmailStr | None = Field(default=None, description="New email address.")
    full_name: str | None = Field(default=None, description="New display name.")
    is_active: bool | None = Field(default=None, description="New active flag.")
    is_verified: bool | None = Field(default=None, description="New verified flag.")


class UserInDB(UserRead):


    password_hash: str = Field(..., description="Hashed credential (internal only).")
