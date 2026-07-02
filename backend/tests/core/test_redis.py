"""Tests for :mod:`app.core.redis` and :mod:`app.core.redis_config`.

Coverage:

* :class:`RedisConfig` — defaults, custom values, env-var
  loading, bounds validation, URL builder, empty-password
  coercion;
* :class:`RedisManager` — construction, lazy connect,
  idempotent connect, disconnect, ping, get_client,
  health_check (healthy + degraded), error translation;
* module-level singleton + DI override;
* the three typed exceptions.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import fakeredis
import fakeredis.aioredis
import pytest
from pydantic import ValidationError
from redis.asyncio import ConnectionPool, Redis
from redis.exceptions import (
    ConnectionError as RedisPyConnectionError,
)
from redis.exceptions import (
    RedisError,
)

from app.core.redis import (
    RedisConfigurationException,
    RedisConnectionException,
    RedisManager,
    RedisSerializationException,
    _default_client_factory,
    get_redis_manager,
    set_redis_manager,
)
from app.core.redis_config import (
    REDIS_DB_MAX,
    REDIS_DB_MIN,
    REDIS_HOST_MAX_LENGTH,
    REDIS_HOST_MIN_LENGTH,
    REDIS_MAX_CONNECTIONS_MAX,
    REDIS_MAX_CONNECTIONS_MIN,
    REDIS_PORT_MAX,
    REDIS_PORT_MIN,
    REDIS_TIMEOUT_MAX,
    REDIS_TIMEOUT_MIN,
    RedisConfig,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_singleton() -> None:
    """Reset the process-wide :class:`RedisManager` singleton between tests."""
    set_redis_manager(None)
    yield
    set_redis_manager(None)


def _fake_client_factory(_pool: Any) -> fakeredis.aioredis.FakeRedis:
    """Return a fakeredis-backed client (ignores the real :class:`ConnectionPool`).

    The pool is still built by the manager (so the pool
    config is testable), but the actual data lives in
    fakeredis's in-memory store.
    """
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


@pytest.fixture
def fake_client_factory() -> Any:
    return _fake_client_factory


@pytest.fixture
async def connected_manager(
    fake_client_factory: Any,
) -> Any:
    """A connected :class:`RedisManager` backed by fakeredis."""
    config = RedisConfig(
        host="localhost", port=6379, db=0, max_connections=5
    )
    mgr = RedisManager(config=config, client_factory=fake_client_factory)
    await mgr.connect()
    try:
        yield mgr
    finally:
        await mgr.disconnect()


# ---------------------------------------------------------------------------
# Config — defaults and custom values
# ---------------------------------------------------------------------------


def test_config_defaults() -> None:
    cfg = RedisConfig()
    assert cfg.host == "localhost"
    assert cfg.port == 6379
    assert cfg.password is None
    assert cfg.db == 0
    assert cfg.max_connections == 10
    assert cfg.socket_timeout == 5
    assert cfg.connect_timeout == 5


def test_config_custom_values() -> None:
    cfg = RedisConfig(
        host="redis.example.com",
        port=6380,
        password="secret",
        db=2,
        max_connections=50,
        socket_timeout=10,
        connect_timeout=3,
    )
    assert cfg.host == "redis.example.com"
    assert cfg.port == 6380
    assert cfg.password == "secret"
    assert cfg.db == 2
    assert cfg.max_connections == 50
    assert cfg.socket_timeout == 10
    assert cfg.connect_timeout == 3


def test_config_host_min_max_bounds() -> None:
    assert REDIS_HOST_MIN_LENGTH == 1
    assert REDIS_HOST_MAX_LENGTH == 253


def test_config_port_bounds() -> None:
    assert REDIS_PORT_MIN == 1
    assert REDIS_PORT_MAX == 65_535


# ---------------------------------------------------------------------------
# Config — env-var loading
# ---------------------------------------------------------------------------


def test_config_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDIS_HOST", "env-host")
    monkeypatch.setenv("REDIS_PORT", "7000")
    monkeypatch.setenv("REDIS_PASSWORD", "env-secret")
    monkeypatch.setenv("REDIS_DB", "3")
    monkeypatch.setenv("REDIS_MAX_CONNECTIONS", "42")
    monkeypatch.setenv("REDIS_SOCKET_TIMEOUT", "11")
    monkeypatch.setenv("REDIS_CONNECT_TIMEOUT", "7")
    cfg = RedisConfig()
    assert cfg.host == "env-host"
    assert cfg.port == 7000
    assert cfg.password == "env-secret"
    assert cfg.db == 3
    assert cfg.max_connections == 42
    assert cfg.socket_timeout == 11
    assert cfg.connect_timeout == 7


def test_config_empty_password_env_to_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REDIS_PASSWORD", "")
    cfg = RedisConfig()
    assert cfg.password is None


def test_config_db_bounds_constants() -> None:
    assert REDIS_DB_MIN == 0
    assert REDIS_DB_MAX == 15


def test_config_max_connections_bounds_constants() -> None:
    assert REDIS_MAX_CONNECTIONS_MIN == 1
    assert REDIS_MAX_CONNECTIONS_MAX == 10_000


def test_config_timeout_bounds_constants() -> None:
    assert REDIS_TIMEOUT_MIN == 1
    assert REDIS_TIMEOUT_MAX == 600


# ---------------------------------------------------------------------------
# Config — validation
# ---------------------------------------------------------------------------


def test_config_invalid_port_raises() -> None:
    with pytest.raises(ValidationError):
        RedisConfig(port=0)
    with pytest.raises(ValidationError):
        RedisConfig(port=65_536)


def test_config_invalid_db_raises() -> None:
    with pytest.raises(ValidationError):
        RedisConfig(db=-1)
    with pytest.raises(ValidationError):
        RedisConfig(db=16)


def test_config_invalid_max_connections_raises() -> None:
    with pytest.raises(ValidationError):
        RedisConfig(max_connections=0)
    with pytest.raises(ValidationError):
        RedisConfig(max_connections=10_001)


def test_config_invalid_timeouts_raise() -> None:
    with pytest.raises(ValidationError):
        RedisConfig(socket_timeout=0)
    with pytest.raises(ValidationError):
        RedisConfig(socket_timeout=601)
    with pytest.raises(ValidationError):
        RedisConfig(connect_timeout=0)
    with pytest.raises(ValidationError):
        RedisConfig(connect_timeout=601)


def test_config_empty_host_raises() -> None:
    with pytest.raises(ValidationError):
        RedisConfig(host="")


# ---------------------------------------------------------------------------
# Config — URL builder
# ---------------------------------------------------------------------------


def test_config_url_no_password() -> None:
    cfg = RedisConfig(host="r", port=6379, db=0)
    assert cfg.get_url() == "redis://r:6379/0"


def test_config_url_with_password() -> None:
    cfg = RedisConfig(host="r", port=6379, password="pw", db=2)
    assert cfg.get_url() == "redis://:pw@r:6379/2"


def test_config_url_default_matches_dev() -> None:
    assert RedisConfig().get_url() == "redis://localhost:6379/0"


# ---------------------------------------------------------------------------
# Manager — construction
# ---------------------------------------------------------------------------


def test_manager_uses_default_config() -> None:
    mgr = RedisManager()
    assert isinstance(mgr.config, RedisConfig)
    assert mgr.is_connected is False


def test_manager_accepts_explicit_config() -> None:
    cfg = RedisConfig(host="x", port=1234)
    mgr = RedisManager(config=cfg)
    assert mgr.config is cfg
    assert mgr.is_connected is False


def test_manager_pool_property_unconnected_raises() -> None:
    mgr = RedisManager()
    with pytest.raises(RedisConnectionException) as exc_info:
        _ = mgr.pool
    assert exc_info.value.code == "not_connected"


# ---------------------------------------------------------------------------
# Manager — connect / disconnect
# ---------------------------------------------------------------------------


async def test_connect_creates_pool_and_client(
    fake_client_factory: Any,
) -> None:
    cfg = RedisConfig(
        host="localhost", port=6379, db=0, max_connections=7
    )
    mgr = RedisManager(config=cfg, client_factory=fake_client_factory)
    await mgr.connect()
    try:
        assert mgr.is_connected is True
        assert mgr.pool.max_connections == 7
        assert mgr.get_client() is not None
    finally:
        await mgr.disconnect()


async def test_connect_is_idempotent(fake_client_factory: Any) -> None:
    mgr = RedisManager(client_factory=fake_client_factory)
    await mgr.connect()
    client1 = mgr.get_client()
    await mgr.connect()
    client2 = mgr.get_client()
    assert client1 is client2
    await mgr.disconnect()


async def test_connect_translates_connection_error() -> None:
    def _failing_factory(_pool: Any) -> AsyncMock:
        mock = AsyncMock()
        mock.ping = AsyncMock(
            side_effect=RedisPyConnectionError("refused")
        )
        mock.aclose = AsyncMock()
        return mock

    mgr = RedisManager(client_factory=_failing_factory)
    with pytest.raises(RedisConnectionException) as exc_info:
        await mgr.connect()
    assert exc_info.value.code == "connection_failed"
    assert mgr.is_connected is False
    assert mgr._pool is None  # ponytail: teardown on failure


async def test_connect_translates_other_redis_error() -> None:
    def _failing_factory(_pool: Any) -> AsyncMock:
        mock = AsyncMock()
        mock.ping = AsyncMock(side_effect=RedisError("boom"))
        mock.aclose = AsyncMock()
        return mock

    mgr = RedisManager(client_factory=_failing_factory)
    with pytest.raises(RedisConnectionException) as exc_info:
        await mgr.connect()
    assert exc_info.value.code == "connection_error"
    assert mgr.is_connected is False


async def test_disconnect_clears_state(fake_client_factory: Any) -> None:
    mgr = RedisManager(client_factory=fake_client_factory)
    await mgr.connect()
    assert mgr.is_connected is True
    await mgr.disconnect()
    assert mgr.is_connected is False
    assert mgr._pool is None


async def test_disconnect_when_not_connected_is_safe() -> None:
    mgr = RedisManager()
    await mgr.disconnect()  # no-op, no raise
    assert mgr.is_connected is False


# ---------------------------------------------------------------------------
# Manager — ping / get_client
# ---------------------------------------------------------------------------


async def test_ping_returns_true_when_alive(
    connected_manager: RedisManager,
) -> None:
    assert await connected_manager.ping() is True


async def test_ping_translates_connection_error() -> None:
    client = AsyncMock()
    client.ping = AsyncMock(
        side_effect=RedisPyConnectionError("lost")
    )
    mgr = RedisManager()
    mgr._client = client  # ponytail: bypass connect() for error path
    with pytest.raises(RedisConnectionException) as exc_info:
        await mgr.ping()
    assert exc_info.value.code == "ping_failed"


async def test_ping_translates_other_redis_error() -> None:
    client = AsyncMock()
    client.ping = AsyncMock(side_effect=RedisError("boom"))
    mgr = RedisManager()
    mgr._client = client
    with pytest.raises(RedisConnectionException) as exc_info:
        await mgr.ping()
    assert exc_info.value.code == "ping_failed"


async def test_get_client_raises_when_not_connected() -> None:
    mgr = RedisManager()
    with pytest.raises(RedisConnectionException) as exc_info:
        mgr.get_client()
    assert exc_info.value.code == "not_connected"


# ---------------------------------------------------------------------------
# Manager — health_check
# ---------------------------------------------------------------------------


async def test_health_check_healthy_shape(
    connected_manager: RedisManager,
) -> None:
    health = await connected_manager.health_check()
    assert set(health.keys()) == {
        "healthy",
        "latency_ms",
        "server_version",
        "database",
    }
    assert health["healthy"] is True
    assert isinstance(health["latency_ms"], (int, float))
    assert health["latency_ms"] >= 0
    assert health["database"] == 0


async def test_health_check_server_version_field_present(
    connected_manager: RedisManager,
) -> None:
    health = await connected_manager.health_check()
    # fakeredis does not implement ``INFO server``; the
    # field is always present but may be ``None``.
    assert "server_version" in health
    assert health["server_version"] is None or isinstance(
        health["server_version"], str
    )


async def test_health_check_unhealthy_when_ping_fails() -> None:
    client = AsyncMock()
    client.ping = AsyncMock(
        side_effect=RedisPyConnectionError("refused")
    )
    mgr = RedisManager()
    mgr._client = client
    health = await mgr.health_check()
    assert health["healthy"] is False
    assert health["server_version"] is None
    assert health["database"] == 0


async def test_health_check_unhealthy_when_not_connected() -> None:
    mgr = RedisManager(RedisConfig(host="x", port=1111, db=3))
    health = await mgr.health_check()
    assert health["healthy"] is False
    assert health["server_version"] is None
    assert health["database"] == 3


async def test_health_check_latency_is_positive(
    connected_manager: RedisManager,
) -> None:
    health = await connected_manager.health_check()
    # Even an in-process fakeredis round-trip takes > 0 ms.
    assert health["latency_ms"] > 0


# ---------------------------------------------------------------------------
# Manager — lazy singleton + DI seam
# ---------------------------------------------------------------------------


def test_get_redis_manager_is_lazy() -> None:
    # First access builds, second returns the same instance.
    a = get_redis_manager()
    b = get_redis_manager()
    assert a is b


def test_set_redis_manager_overrides_then_resets() -> None:
    original = get_redis_manager()
    assert original.is_connected is False

    custom = RedisManager(RedisConfig(host="custom", port=1111))
    set_redis_manager(custom)
    assert get_redis_manager() is custom

    set_redis_manager(None)
    new = get_redis_manager()
    assert new is not original
    assert new.config.host == "localhost"


# ---------------------------------------------------------------------------
# Typed exceptions
# ---------------------------------------------------------------------------


def test_redis_connection_exception_default_code() -> None:
    exc = RedisConnectionException("boom")
    assert exc.message == "boom"
    assert exc.code == "RedisConnectionException"
    assert str(exc) == "boom"


def test_redis_connection_exception_explicit_code() -> None:
    exc = RedisConnectionException("boom", code="custom_code")
    assert exc.code == "custom_code"


def test_redis_connection_exception_repr() -> None:
    exc = RedisConnectionException("oops", code="bad")
    r = repr(exc)
    assert "bad" in r
    assert "oops" in r
    assert "RedisConnectionException" in r


def test_redis_serialization_exception_is_exception() -> None:
    exc = RedisSerializationException("nope")
    assert isinstance(exc, Exception)
    assert exc.code == "RedisSerializationException"


def test_redis_serialization_exception_str_and_repr() -> None:
    exc = RedisSerializationException("nope", code="bad_type")
    assert exc.__str__() == "nope"
    assert "nope" in str(exc)
    r = repr(exc)
    assert "RedisSerializationException" in r
    assert "bad_type" in r


def test_redis_connection_exception_str_direct() -> None:
    exc = RedisConnectionException("x", code="c")
    assert exc.__str__() == "x"


def test_redis_configuration_exception_message() -> None:
    exc = RedisConfigurationException("bad cfg", code="bad_x")
    assert exc.message == "bad cfg"
    assert exc.code == "bad_x"
    assert str(exc) == "bad cfg"


def test_redis_configuration_exception_str_and_repr() -> None:
    exc = RedisConfigurationException("bad cfg", code="bad_x")
    # Direct call to the dunder so coverage can see it.
    assert exc.__str__() == "bad cfg"
    assert "bad cfg" in str(exc)
    r = repr(exc)
    assert "RedisConfigurationException" in r
    assert "bad_x" in r


def test_default_client_factory_builds_redis_client() -> None:
    """Calling the default factory returns a :class:`Redis` client."""
    pool = _build_pool()
    client = _default_client_factory(pool)
    assert isinstance(client, Redis)
    assert client.connection_pool is pool


def _build_pool() -> ConnectionPool:
    return ConnectionPool.from_url("redis://localhost:6379/0")


async def test_teardown_swallows_close_errors(
    fake_client_factory: Any,
) -> None:
    """A failing ``aclose`` on the client or pool must not raise."""
    pool = _build_pool()
    client = _default_client_factory(pool)
    # Replace close methods with raisers
    client.aclose = AsyncMock(side_effect=RedisError("bad close"))
    pool.aclose = AsyncMock(side_effect=RedisError("bad close"))

    mgr = RedisManager(client_factory=lambda _: client)
    mgr._client = client
    mgr._pool = pool
    await mgr.disconnect()  # must NOT raise
    assert mgr._client is None
    assert mgr._pool is None


async def test_health_check_with_server_version_info() -> None:
    """When ``INFO server`` succeeds, ``server_version`` is populated."""
    client = AsyncMock()
    client.ping = AsyncMock(return_value=True)
    client.info = AsyncMock(return_value={"redis_version": "7.2.4"})
    mgr = RedisManager()
    mgr._client = client
    health = await mgr.health_check()
    assert health["healthy"] is True
    assert health["server_version"] == "7.2.4"


async def test_health_check_info_failure_keeps_version_none() -> None:
    """When ``INFO server`` raises, ``server_version`` stays ``None``."""
    client = AsyncMock()
    client.ping = AsyncMock(return_value=True)
    client.info = AsyncMock(side_effect=RedisError("info failed"))
    mgr = RedisManager()
    mgr._client = client
    health = await mgr.health_check()
    assert health["healthy"] is True
    assert health["server_version"] is None


# ---------------------------------------------------------------------------
# fakeredis smoke test (proves the test wiring is real)
# ---------------------------------------------------------------------------


def test_fakeredis_is_available() -> None:
    assert fakeredis.__version__  # non-empty
