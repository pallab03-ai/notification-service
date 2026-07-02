"""Database configuration from environment variables (DATABASE_* prefix)."""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseSettings(BaseSettings):

    model_config = SettingsConfigDict(
        env_prefix="DATABASE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    async_url: str = Field(..., description="Async DSN consumed by SQLAlchemy + asyncpg.")
    sync_url: str = Field(..., description="Sync DSN consumed by Alembic.")
    pool_size: int = Field(10, ge=1)
    max_overflow: int = Field(20, ge=0)
    pool_timeout: int = Field(30, ge=1)
    pool_recycle: int = Field(1800, ge=0)
    pool_pre_ping: bool = True
    echo: bool = False
    connect_timeout: int = Field(10, ge=1)
    statement_timeout: int = Field(60, ge=1)
    application_name: str = "push-notification-backend"
    timezone: str = "UTC"
    client_encoding: str = "UTF8"
