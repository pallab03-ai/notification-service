"""Firebase configuration loaded from environment variables (FIREBASE_* prefix; see ``.env.example``)."""

from __future__ import annotations

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

FIREBASE_NAME_MIN_LENGTH: int = 1
FIREBASE_NAME_MAX_LENGTH: int = 200
FIREBASE_CREDENTIALS_MIN_LENGTH: int = 1
FIREBASE_CREDENTIALS_MAX_LENGTH: int = 1000


class FirebaseConfig(BaseSettings):

    model_config = SettingsConfigDict(
        env_prefix="FIREBASE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    enabled: bool = Field(default=True, description="When False, FirebaseClient.initialize() is a no-op")
    project_id: str = Field(
        min_length=FIREBASE_NAME_MIN_LENGTH,
        max_length=FIREBASE_NAME_MAX_LENGTH,
        description="Firebase project ID (matches service-account JSON)",
    )
    credentials: str = Field(
        min_length=FIREBASE_CREDENTIALS_MIN_LENGTH,
        max_length=FIREBASE_CREDENTIALS_MAX_LENGTH,
        description="Path to the Firebase service-account JSON file",
    )
    app_name: str = Field(
        default="[DEFAULT]",
        min_length=FIREBASE_NAME_MIN_LENGTH,
        max_length=FIREBASE_NAME_MAX_LENGTH,
        description="Firebase app name (firebase_admin's process-wide identifier)",
    )

    @field_validator("project_id", "app_name", "credentials", mode="before")
    @classmethod
    def _strip_whitespace(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("credentials")
    @classmethod
    def _credentials_must_be_json(cls, value: str) -> str:
        if not value.lower().endswith(".json"):
            raise ValueError("FIREBASE_CREDENTIALS must point to a .json file")
        return value

    @property
    def is_disabled(self) -> bool:
        """Return ``True`` if the Firebase layer is disabled (no init)."""
        return not self.enabled


__all__ = [
    "FIREBASE_CREDENTIALS_MAX_LENGTH",
    "FIREBASE_CREDENTIALS_MIN_LENGTH",
    "FIREBASE_NAME_MAX_LENGTH",
    "FIREBASE_NAME_MIN_LENGTH",
    "FirebaseConfig",
]
