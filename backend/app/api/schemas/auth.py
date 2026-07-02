

from __future__ import annotations

from pydantic import ConfigDict, EmailStr, Field

from app.schemas.base import SchemaBase
from app.schemas.user import UserRead





class UserResponse(UserRead):
    """Public representation of a user. No ``password_hash``."""





class RegisterRequest(SchemaBase):
    

    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(..., description="Unique login email address.")
    password: str = Field(
        ...,
        min_length=8,
        max_length=72,
        description="Raw password (8-72 chars; hashed by the auth layer).",
    )
    full_name: str | None = Field(default=None, description="Optional display name.")


class LoginRequest(SchemaBase):
    """Payload accepted by ``POST /auth/login``."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(..., description="Account email address.")
    password: str = Field(..., description="Raw password.")


class RefreshTokenRequest(SchemaBase):
    """Payload accepted by ``POST /auth/refresh``."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(..., description="Valid refresh token.")


class LogoutRequest(SchemaBase):
    

    model_config = ConfigDict(extra="forbid")

    token: str = Field(..., description="Access token to invalidate.")


class ChangePasswordRequest(SchemaBase):
    

    model_config = ConfigDict(extra="forbid")

    old_password: str = Field(..., description="Current raw password.")
    new_password: str = Field(
        ...,
        min_length=8,
        max_length=72,
        description="New raw password (8-72 chars; hashed by the auth layer).",
    )




class TokenResponse(SchemaBase):
   

    access_token: str = Field(..., description="Short-lived access token (JWT).")
    refresh_token: str | None = Field(
        default=None,
        description="Long-lived refresh token (JWT); absent on /refresh.",
    )
    token_type: str = Field(default="bearer", description="Token type; always ``bearer``.")


class RegisterResponse(SchemaBase):
    

    user: UserResponse = Field(..., description="The newly-created user.")
    access_token: str = Field(..., description="Short-lived access token (JWT).")
    refresh_token: str = Field(..., description="Long-lived refresh token (JWT).")
    token_type: str = Field(default="bearer", description="Token type; always ``bearer``.")


class LoginResponse(SchemaBase):
   
    user: UserResponse = Field(..., description="The authenticated user.")
    access_token: str = Field(..., description="Short-lived access token (JWT).")
    refresh_token: str = Field(..., description="Long-lived refresh token (JWT).")
    token_type: str = Field(default="bearer", description="Token type; always ``bearer``.")


class LogoutResponse(SchemaBase):
    
    logged_out: bool = Field(
        default=True, description="Always ``true`` on success."
    )


class MeResponse(UserResponse):
    """Response of ``GET /auth/me`` — the authenticated user."""
