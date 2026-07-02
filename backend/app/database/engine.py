"""Async SQLAlchemy engine factory."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.database.config import DatabaseSettings


def _connect_args(settings: DatabaseSettings) -> dict[str, Any]:
    return {
        "server_settings": {
            "application_name": settings.application_name,
            "TimeZone": settings.timezone,
            "client_encoding": settings.client_encoding,
            "statement_timeout": str(settings.statement_timeout * 1000),
        },
        "timeout": settings.connect_timeout,
    }


def create_engine(settings: DatabaseSettings | None = None) -> AsyncEngine:
    cfg = settings or DatabaseSettings()
    return create_async_engine(
        cfg.async_url,
        echo=cfg.echo,
        pool_size=cfg.pool_size,
        max_overflow=cfg.max_overflow,
        pool_timeout=cfg.pool_timeout,
        pool_recycle=cfg.pool_recycle,
        pool_pre_ping=cfg.pool_pre_ping,
        connect_args=_connect_args(cfg),
    )


def create_session_factory(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        engine,
        expire_on_commit=False,
        autoflush=False,
        class_=AsyncSession,
    )
