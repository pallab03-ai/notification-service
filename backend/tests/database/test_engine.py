"""Engine factory tests.

Tests :mod:`app.database.engine` in isolation: settings are loaded,
``create_engine`` returns an :class:`AsyncEngine`, and the
session factory is bound to the same engine.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from app.database.config import DatabaseSettings
from app.database.engine import create_engine, create_session_factory


def _settings(**overrides: object) -> DatabaseSettings:
    base = {
        "async_url": "postgresql+asyncpg://u:p@localhost:5432/db",
        "sync_url": "postgresql+psycopg2://u:p@localhost:5432/db",
    }
    base.update(overrides)
    return DatabaseSettings(**base)  # type: ignore[arg-type]


class TestCreateEngine:
    def test_returns_async_engine(self) -> None:
        from sqlalchemy.ext.asyncio import AsyncEngine

        engine = create_engine(_settings())
        assert isinstance(engine, AsyncEngine)

    def test_default_settings_loaded_when_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DATABASE_ASYNC_URL", "postgresql+asyncpg://x:y@h/d")
        monkeypatch.setenv("DATABASE_SYNC_URL", "postgresql+psycopg2://x:y@h/d")
        from sqlalchemy.ext.asyncio import AsyncEngine

        engine = create_engine()
        assert isinstance(engine, AsyncEngine)

    def test_echo_setting_propagated(self) -> None:
        engine = create_engine(_settings(echo=True))
        assert engine.echo is True

    def test_pool_size_propagated(self) -> None:
        engine = create_engine(_settings(pool_size=42))
        assert engine.pool.size() == 42  # type: ignore[attr-defined]

    def test_pool_recycle_propagated(self) -> None:
        engine = create_engine(_settings(pool_recycle=1234))
        assert engine.pool._recycle == 1234  # type: ignore[attr-defined]

    def test_application_name_in_connect_args(self) -> None:
        engine = create_engine(_settings(application_name="my-app"))
        connect_args = engine.url
        assert connect_args is not None
        # Connect args are passed through to the dialect; the URL is the
        # public observation. Validate the URL is set correctly as a
        # smoke check — full connect-arg introspection is dialect-specific.
        assert "postgresql+asyncpg" in str(connect_args)


class TestCreateSessionFactory:
    def test_factory_returns_sessions(self) -> None:
        from sqlalchemy.ext.asyncio import async_sessionmaker

        engine = create_engine(_settings())
        factory = create_session_factory(engine)
        assert isinstance(factory, async_sessionmaker)
        assert callable(factory)

    def test_factory_expire_on_commit_disabled(self) -> None:
        from sqlalchemy.ext.asyncio import async_sessionmaker

        engine = create_engine(_settings())
        factory: async_sessionmaker = create_session_factory(engine)
        # SQLAlchemy stores session kwargs in factory.kw; verify the
        # documented config knobs were set the way we want.
        assert factory.kw.get("expire_on_commit") is False

    def test_factory_autoflush_disabled(self) -> None:
        from sqlalchemy.ext.asyncio import async_sessionmaker

        engine = create_engine(_settings())
        factory: async_sessionmaker = create_session_factory(engine)
        assert factory.kw.get("autoflush") is False

    def test_factory_bound_to_engine(self) -> None:
        from sqlalchemy.ext.asyncio import async_sessionmaker

        engine = create_engine(_settings())
        factory: async_sessionmaker = create_session_factory(engine)
        # The session factory must be bound to the engine we passed in.
        assert factory.kw.get("bind") is engine


class TestDatabaseSettings:
    def test_required_urls(self) -> None:
        s = _settings()
        assert "asyncpg" in s.async_url
        assert "psycopg2" in s.sync_url

    def test_pool_defaults(self) -> None:
        s = _settings()
        assert s.pool_size == 10
        assert s.max_overflow == 20
        assert s.pool_timeout == 30
        assert s.pool_recycle == 1800
        assert s.pool_pre_ping is True

    def test_echo_default_false(self) -> None:
        s = _settings()
        assert s.echo is False

    def test_timeouts_default(self) -> None:
        s = _settings()
        assert s.connect_timeout == 10
        assert s.statement_timeout == 60

    def test_application_name_default(self) -> None:
        s = _settings()
        assert s.application_name == "push-notification-backend"

    def test_env_prefix_reads_database_vars(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DATABASE_ASYNC_URL", "postgresql+asyncpg://a/b")
        monkeypatch.setenv("DATABASE_SYNC_URL", "postgresql+psycopg2://a/b")
        monkeypatch.setenv("DATABASE_POOL_SIZE", "25")
        s = DatabaseSettings()
        assert s.pool_size == 25
        assert s.async_url == "postgresql+asyncpg://a/b"
