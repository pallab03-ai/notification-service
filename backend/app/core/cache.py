

from __future__ import annotations

import json
from typing import Any

from redis.exceptions import RedisError

from app.core.redis import (
    RedisConnectionException,
    RedisManager,
    RedisSerializationException,
    get_redis_manager,
)


class RedisCache:


    def __init__(self, manager: RedisManager | None = None) -> None:
        self._manager = manager or get_redis_manager()

    @property
    def manager(self) -> RedisManager:
        return self._manager



    async def get(self, key: str) -> Any:
        client = self._manager.get_client()
        try:
            raw = await client.get(key)
        except RedisError as exc:
            raise RedisConnectionException(
                f"GET {key!r} failed: {exc}", code="get_failed"
            ) from exc
        return self._deserialize(raw)

    async def set(
        self,
        key: str,
        value: Any,
        ttl: int | None = None,
    ) -> bool:

        if ttl is not None and ttl <= 0:
            raise ValueError(f"ttl must be positive, got {ttl}")
        serialized = self._serialize(value)
        client = self._manager.get_client()
        try:
            return bool(await client.set(key, serialized, ex=ttl))
        except RedisError as exc:
            raise RedisConnectionException(
                f"SET {key!r} failed: {exc}", code="set_failed"
            ) from exc

    async def delete(self, *keys: str) -> int:

        if not keys:
            return 0
        client = self._manager.get_client()
        try:
            return int(await client.delete(*keys))
        except RedisError as exc:
            raise RedisConnectionException(
                f"DEL {keys!r} failed: {exc}", code="delete_failed"
            ) from exc

    async def exists(self, *keys: str) -> int:
        if not keys:
            return 0
        client = self._manager.get_client()
        try:
            return int(await client.exists(*keys))
        except RedisError as exc:
            raise RedisConnectionException(
                f"EXISTS {keys!r} failed: {exc}", code="exists_failed"
            ) from exc

    async def expire(self, key: str, ttl: int) -> bool:

        if ttl <= 0:
            raise ValueError(f"ttl must be positive, got {ttl}")
        client = self._manager.get_client()
        try:
            return bool(await client.expire(key, ttl))
        except RedisError as exc:
            raise RedisConnectionException(
                f"EXPIRE {key!r} failed: {exc}", code="expire_failed"
            ) from exc

    async def ttl(self, key: str) -> int:

        client = self._manager.get_client()
        try:
            return int(await client.ttl(key))
        except RedisError as exc:
            raise RedisConnectionException(
                f"TTL {key!r} failed: {exc}", code="ttl_failed"
            ) from exc

    async def increment(self, key: str, amount: int = 1) -> int:

        if amount <= 0:
            raise ValueError(f"amount must be positive, got {amount}")
        client = self._manager.get_client()
        try:
            return int(await client.incrby(key, amount))
        except RedisError as exc:
            raise RedisConnectionException(
                f"INCRBY {key!r} failed: {exc}", code="increment_failed"
            ) from exc

    async def decrement(self, key: str, amount: int = 1) -> int:

        if amount <= 0:
            raise ValueError(f"amount must be positive, got {amount}")
        client = self._manager.get_client()
        try:
            return int(await client.decrby(key, amount))
        except RedisError as exc:
            raise RedisConnectionException(
                f"DECRBY {key!r} failed: {exc}", code="decrement_failed"
            ) from exc

    async def clear_prefix(self, prefix: str) -> int:

        if not prefix:
            raise ValueError("prefix must be a non-empty string")
        client = self._manager.get_client()
        deleted = 0
        try:
            async for key in client.scan_iter(match=f"{prefix}*", count=100):
                deleted += int(await client.delete(key))
        except RedisError as exc:
            raise RedisConnectionException(
                f"clear_prefix {prefix!r} failed: {exc}",
                code="clear_prefix_failed",
            ) from exc
        return deleted



    @staticmethod
    def _serialize(value: Any) -> str:

        if isinstance(value, bool):
            raise RedisSerializationException(
                "bool is not a supported cache value",
                code="unsupported_type",
            )
        if isinstance(value, str):
            return value
        if isinstance(value, (dict, list)):
            try:
                return json.dumps(value, ensure_ascii=False)
            except (TypeError, ValueError) as exc:
                raise RedisSerializationException(
                    f"Cannot JSON-encode value of type "
                    f"{type(value).__name__}: {exc}",
                    code="json_encode_failed",
                ) from exc
        raise RedisSerializationException(
            f"Unsupported value type: {type(value).__name__} "
            "(supported: str, dict, list)",
            code="unsupported_type",
        )

    @staticmethod
    def _deserialize(value: str | None) -> Any:

        if value is None:
            return None
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return value
        if isinstance(decoded, (dict, list)):
            return decoded
        return value





def get_redis_cache() -> RedisCache:
    return RedisCache(get_redis_manager())


__all__ = ["RedisCache", "get_redis_cache"]
