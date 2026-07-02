"""Redis connection configuration (REDIS_* env vars)."""

from __future__ import annotations

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REDIS_HOST_MIN_LENGTH: int = 1
REDIS_HOST_MAX_LENGTH: int = 253
REDIS_PORT_MIN: int = 1
REDIS_PORT_MAX: int = 65535
REDIS_DB_MIN: int = 0
REDIS_DB_MAX: int = 15
REDIS_MAX_CONNECTIONS_MIN: int = 1
REDIS_MAX_CONNECTIONS_MAX: int = 10000
REDIS_TIMEOUT_MIN: int = 1
REDIS_TIMEOUT_MAX: int = 600

class RedisConfig(BaseSettings):

    model_config = SettingsConfigDict(
        env_prefix="REDIS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = Field(
        default="localhost",
        min_length=REDIS_HOST_MIN_LENGTH,
        max_length=REDIS_HOST_MAX_LENGTH,
        description="Redis server hostname",
    )

    port: int = Field(
        default=6379,
        ge=REDIS_PORT_MIN,
        le=REDIS_PORT_MAX,
        description="Redis server port (1-65535)",
    )

    password: str | None = Field(
        default=None,
        description="Redis password (AUTH); empty/None disables auth",
    )

    db: int = Field(
        default=0,
        ge=REDIS_DB_MIN,
        le=REDIS_DB_MAX,
        description="Redis logical database index (0-15)",
    )

    max_connections: int = Field(
        default=10,
        ge=REDIS_MAX_CONNECTIONS_MIN,
        le=REDIS_MAX_CONNECTIONS_MAX,
        description="Max connections held by the pool (1-10000)",
    )

    socket_timeout: int = Field(
        default=5,
        ge=REDIS_TIMEOUT_MIN,
        le=REDIS_TIMEOUT_MAX,
        description="Per-operation socket timeout in seconds (1-600)",
    )

    connect_timeout: int = Field(
        default=5,
        ge=REDIS_TIMEOUT_MIN,
        le=REDIS_TIMEOUT_MAX,
        description="Initial connection timeout in seconds (1-600)",
    )

    @field_validator("password", mode="before")
    @classmethod
    def _empty_password_to_none(cls, value: object) -> object:
        if value is None or value == "":
            return None
        return value

    def get_url(self) -> str:
        if self.password:
            return f"redis://:{self.password}@{self.host}:{self.port}/{self.db}"
        return f"redis://{self.host}:{self.port}/{self.db}"


__all__ = [
    "REDIS_DB_MAX",
    "REDIS_DB_MIN",
    "REDIS_HOST_MAX_LENGTH",
    "REDIS_HOST_MIN_LENGTH",
    "REDIS_MAX_CONNECTIONS_MAX",
    "REDIS_MAX_CONNECTIONS_MIN",
    "REDIS_PORT_MAX",
    "REDIS_PORT_MIN",
    "REDIS_TIMEOUT_MAX",
    "REDIS_TIMEOUT_MIN",
    "RedisConfig",
]
