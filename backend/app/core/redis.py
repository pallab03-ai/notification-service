"""Redis connection manager and process-wide singleton."""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable
from typing import Any

from redis.asyncio import ConnectionPool, Redis
from redis.exceptions import (
    ConnectionError as RedisPyConnectionError,
)
from redis.exceptions import (
    RedisError,
)

from app.core.redis_config import RedisConfig

class RedisConfigurationException(Exception):  # noqa: N818

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}"
            f"(code={self.code!r}, message={self.message!r})"
        )


class RedisConnectionException(Exception):  # noqa: N818

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}"
            f"(code={self.code!r}, message={self.message!r})"
        )


class RedisSerializationException(Exception):  # noqa: N818

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}"
            f"(code={self.code!r}, message={self.message!r})"
        )


def _default_client_factory(pool: ConnectionPool) -> Redis:
    return Redis(connection_pool=pool, decode_responses=True)


class RedisManager:

    def __init__(
        self,
        config: RedisConfig | None = None,
        *,
        client_factory: ClientFactory | None = None,
    ) -> None:
        self._config = config or RedisConfig()
        self._client_factory: ClientFactory = (
            client_factory if client_factory is not None else _default_client_factory
        )
        self._pool: ConnectionPool | None = None
        self._client: Redis | None = None

    @property
    def config(self) -> RedisConfig:
        return self._config

    @property
    def is_connected(self) -> bool:
        return self._client is not None

    @property
    def pool(self) -> ConnectionPool:
        if self._pool is None:
            raise RedisConnectionException(
                "Redis pool is not initialised; call connect() first",
                code="not_connected",
            )
        return self._pool

    async def connect(self) -> None:
        if self._client is not None:
            return
        self._pool = ConnectionPool.from_url(
            self._config.get_url(),
            max_connections=self._config.max_connections,
            socket_timeout=self._config.socket_timeout,
            socket_connect_timeout=self._config.connect_timeout,
        )
        self._client = self._client_factory(self._pool)
        try:
            await self._client.ping()
        except RedisPyConnectionError as exc:
            await self._teardown()
            raise RedisConnectionException(
                f"Failed to connect to Redis at "
                f"{self._config.host}:{self._config.port}: {exc}",
                code="connection_failed",
            ) from exc
        except RedisError as exc:
            await self._teardown()
            raise RedisConnectionException(
                f"Redis error during connect: {exc}",
                code="connection_error",
            ) from exc

    async def disconnect(self) -> None:
        await self._teardown()

    async def _teardown(self) -> None:
        if self._client is not None:
            with contextlib.suppress(RedisError):
                await self._client.aclose()
            self._client = None
        if self._pool is not None:
            with contextlib.suppress(RedisError):
                await self._pool.aclose()
            self._pool = None

    async def ping(self) -> bool:
        client = self._require_client()
        try:
            return bool(await client.ping())
        except RedisPyConnectionError as exc:
            raise RedisConnectionException(
                f"PING failed: {exc}", code="ping_failed"
            ) from exc
        except RedisError as exc:
            raise RedisConnectionException(
                f"Redis error during PING: {exc}", code="ping_failed"
            ) from exc

    async def health_check(self) -> dict[str, Any]:
        start = time.perf_counter()
        healthy = False
        server_version: str | None = None
        try:
            healthy = await self.ping()
        except RedisConnectionException:
            healthy = False
        if healthy and self._client is not None:
            try:
                info = await self._client.info("server")
                server_version = info.get("redis_version")
            except RedisError:
                server_version = None
        latency_ms = (time.perf_counter() - start) * 1000
        return {
            "healthy": healthy,
            "latency_ms": round(latency_ms, 2),
            "server_version": server_version,
            "database": self._config.db,
        }

    def get_client(self) -> Redis:
        return self._require_client()

    def _require_client(self) -> Redis:
        if self._client is None:
            raise RedisConnectionException(
                "Redis client is not connected; call connect() first",
                code="not_connected",
            )
        return self._client


def get_redis_manager() -> RedisManager:
    global _redis_manager  # noqa: PLW0603
    if _redis_manager is None:
        _redis_manager = RedisManager()
    return _redis_manager


def set_redis_manager(manager: RedisManager | None) -> None:
    global _redis_manager  # noqa: PLW0603
    _redis_manager = manager


__all__ = [
    "ClientFactory",
    "RedisConfigurationException",
    "RedisConnectionException",
    "RedisManager",
    "RedisSerializationException",
    "get_redis_manager",
    "set_redis_manager",
]
