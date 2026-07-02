

from __future__ import annotations

from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.exceptions import ConfigurationException


class AuthConfig(BaseSettings):

    model_config = SettingsConfigDict(
        env_prefix="AUTH_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

   
    secret_key: str = Field(
        ...,
        min_length=32,
        description="HMAC secret key (>= 32 characters, non-placeholder)",
    )

    algorithm: str = Field(
        default="HS256",
        description="JWT signing algorithm",
    )

    access_token_expire_minutes: int = Field(
        default=15,
        ge=1,
        le=1440,
        description="Access-token lifetime in minutes (1-1440)",
    )

    refresh_token_expire_days: int = Field(
        default=7,
        ge=1,
        le=90,
        description="Refresh-token lifetime in days (1-90)",
    )

    bcrypt_rounds: int = Field(
        default=12,
        ge=4,
        le=16,
        description="Bcrypt work factor (4-16)",
    )

    jwt_issuer: str = Field(
        default="push-notification",
        min_length=1,
        description="JWT 'iss' claim",
    )

    jwt_audience: str = Field(
        default="push-notification-api",
        min_length=1,
        description="JWT 'aud' claim",
    )



    @field_validator("algorithm")
    @classmethod
    def _validate_algorithm(cls, value: str) -> str:

        if value != "HS256":
            raise ConfigurationException(
                f"Unsupported JWT algorithm: {value!r} (only HS256 is allowed)",
                code="unsupported_algorithm",
            )
        return value

    @field_validator("secret_key")
    @classmethod
    def _validate_secret_key(cls, value: str) -> str:

        placeholders = (
            "changeme",
            "change-me",
            "change_me",
            "replace-me",
            "replace_me",
            "replaceme",
            "secret-key",
            "secret_key",
            "your-secret",
            "your_secret",
            "yoursecret",
            "todo",
        )
        lower = value.strip().lower()
        for needle in placeholders:
            if needle in lower and len(lower) < 64:

                raise ConfigurationException(
                    "secret_key looks like a placeholder; use a real high-entropy secret",
                    code="placeholder_secret_key",
                )
        return value


    @property
    def access_token_expire_seconds(self) -> int:
        return self.access_token_expire_minutes * 60

    @property
    def refresh_token_expire_seconds(self) -> int:
        return self.refresh_token_expire_days * 86_400

    @classmethod
    def build(cls, **overrides: Any) -> "AuthConfig":

        try:
            return cls(**overrides)
        except ConfigurationException:

            raise
        except Exception as exc:

            raise ConfigurationException(
                f"Invalid auth configuration: {exc}",
                code="invalid_auth_config",
            ) from exc
