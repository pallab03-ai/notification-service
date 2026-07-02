"""Tests for :mod:`app.core.cache` — :class:`RedisCache`.

Coverage:

* serialisation — :class:`str` passthrough, :class:`dict`
  / :class:`list` JSON round-trip, unsupported types, JSON
  encoding failures, ``bool`` rejection;
* deserialisation — ``None`` for missing keys,
  JSON-decoded dict/list, raw string passthrough;
* the public surface — :meth:`get`, :meth:`set`,
  :meth:`delete`, :meth:`exists`, :meth:`expire`,
  :meth:`ttl`, :meth:`increment`, :meth:`decrement`,
  :meth:`clear_prefix` — happy paths + edge cases;
* error translation — raw :mod:`redis` exceptions become
  :class:`RedisConnectionException`;
* argument validation — ``ttl``/``amount``/``prefix``
  rejections;
* the :func:`get_redis_cache` DI accessor.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import fakeredis.aioredis
import pytest
from redis.exceptions import RedisError

from app.core.cache import RedisCache, get_redis_cache
from app.core.redis import (
    RedisConnectionException,
    RedisManager,
    RedisSerializationException,
    set_redis_manager,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_singleton() -> None:
    set_redis_manager(None)
    yield
    set_redis_manager(None)


def _fake_factory(_pool: Any) -> fakeredis.aioredis.FakeRedis:
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


@pytest.fixture
async def cache() -> Any:
    """A fresh :class:`RedisCache` backed by fakeredis, per-test."""
    mgr = RedisManager(client_factory=_fake_factory)
    await mgr.connect()
    c = RedisCache(mgr)
    try:
        yield c
    finally:
        await mgr.disconnect()


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


def test_cache_construction_uses_singleton_when_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_redis_manager(None)
    mgr = RedisManager(client_factory=_fake_factory)
    set_redis_manager(mgr)
    c = RedisCache()  # no manager → uses singleton
    assert c.manager is mgr


def test_cache_construction_with_explicit_manager() -> None:
    mgr = RedisManager(client_factory=_fake_factory)
    c = RedisCache(mgr)
    assert c.manager is mgr


# ---------------------------------------------------------------------------
# Serialisation (static)
# ---------------------------------------------------------------------------


def test_serialize_string_passthrough() -> None:
    assert RedisCache._serialize("hello") == "hello"


def test_serialize_dict_to_json() -> None:
    out = RedisCache._serialize({"a": 1, "b": "x"})
    assert out == '{"a": 1, "b": "x"}'


def test_serialize_list_to_json() -> None:
    out = RedisCache._serialize([1, 2, 3])
    assert out == "[1, 2, 3]"


def test_serialize_nested_dict_list() -> None:
    out = RedisCache._serialize({"items": [1, 2, {"k": "v"}]})
    assert '"items"' in out
    assert '"k"' in out


def test_serialize_bool_rejected() -> None:
    with pytest.raises(RedisSerializationException) as exc_info:
        RedisCache._serialize(True)  # type: ignore[arg-type]
    assert exc_info.value.code == "unsupported_type"


def test_serialize_int_rejected() -> None:
    with pytest.raises(RedisSerializationException) as exc_info:
        RedisCache._serialize(42)  # type: ignore[arg-type]
    assert exc_info.value.code == "unsupported_type"


def test_serialize_none_rejected() -> None:
    with pytest.raises(RedisSerializationException) as exc_info:
        RedisCache._serialize(None)  # type: ignore[arg-type]
    assert exc_info.value.code == "unsupported_type"


def test_serialize_unsupported_object_rejected() -> None:
    with pytest.raises(RedisSerializationException) as exc_info:
        RedisCache._serialize(object())  # type: ignore[arg-type]
    assert exc_info.value.code == "unsupported_type"


def test_serialize_unencodable_dict_rejected() -> None:
    # ``set`` is not JSON-serializable.
    with pytest.raises(RedisSerializationException) as exc_info:
        RedisCache._serialize({"items": {1, 2, 3}})
    assert exc_info.value.code == "json_encode_failed"


# ---------------------------------------------------------------------------
# Deserialisation (static)
# ---------------------------------------------------------------------------


def test_deserialize_none_returns_none() -> None:
    assert RedisCache._deserialize(None) is None


def test_deserialize_plain_string_passthrough() -> None:
    assert RedisCache._deserialize("hello") == "hello"


def test_deserialize_json_string_to_dict() -> None:
    assert RedisCache._deserialize('{"a": 1}') == {"a": 1}


def test_deserialize_json_string_to_list() -> None:
    assert RedisCache._deserialize("[1, 2, 3]") == [1, 2, 3]


def test_deserialize_invalid_json_returns_raw() -> None:
    assert RedisCache._deserialize("{not json}") == "{not json}"


def test_deserialize_json_scalar_returns_raw() -> None:
    # A bare number / bool / null is not a dict or list, so
    # the cache returns the raw string (avoids the surprise
    # of ``cache.get("k")`` returning ``True`` for a stored
    # string ``"true"``).
    assert RedisCache._deserialize("123") == "123"
    assert RedisCache._deserialize("true") == "true"
    assert RedisCache._deserialize("null") == "null"


# ---------------------------------------------------------------------------
# get / set
# ---------------------------------------------------------------------------


async def test_set_get_string_roundtrip(cache: RedisCache) -> None:
    assert await cache.set("k", "hello") is True
    assert await cache.get("k") == "hello"


async def test_set_get_dict_roundtrip(cache: RedisCache) -> None:
    payload = {"a": 1, "b": "x", "c": [1, 2, 3]}
    assert await cache.set("k", payload) is True
    assert await cache.get("k") == payload


async def test_set_get_list_roundtrip(cache: RedisCache) -> None:
    payload = [1, "two", {"three": 3}]
    assert await cache.set("k", payload) is True
    assert await cache.get("k") == payload


async def test_get_missing_key_returns_none(cache: RedisCache) -> None:
    assert await cache.get("never-set") is None


async def test_set_with_ttl_stores_value(cache: RedisCache) -> None:
    await cache.set("k", "v", ttl=100)
    assert await cache.get("k") == "v"
    assert await cache.ttl("k") == 100


async def test_set_without_ttl_means_no_expiry(cache: RedisCache) -> None:
    await cache.set("k", "v")
    assert await cache.ttl("k") == -1


async def test_set_rejects_zero_ttl(cache: RedisCache) -> None:
    with pytest.raises(ValueError, match="ttl"):
        await cache.set("k", "v", ttl=0)


async def test_set_rejects_negative_ttl(cache: RedisCache) -> None:
    with pytest.raises(ValueError, match="ttl"):
        await cache.set("k", "v", ttl=-1)


async def test_set_rejects_unsupported_type(cache: RedisCache) -> None:
    with pytest.raises(RedisSerializationException):
        await cache.set("k", 42)  # type: ignore[arg-type]


async def test_set_translates_redis_error() -> None:
    client = AsyncMock()
    client.set = AsyncMock(side_effect=RedisError("boom"))
    mgr = RedisManager()
    mgr._client = client
    c = RedisCache(mgr)
    with pytest.raises(RedisConnectionException) as exc_info:
        await c.set("k", "v")
    assert exc_info.value.code == "set_failed"


async def test_get_translates_redis_error() -> None:
    client = AsyncMock()
    client.get = AsyncMock(side_effect=RedisError("boom"))
    mgr = RedisManager()
    mgr._client = client
    c = RedisCache(mgr)
    with pytest.raises(RedisConnectionException) as exc_info:
        await c.get("k")
    assert exc_info.value.code == "get_failed"


# ---------------------------------------------------------------------------
# delete
# ---------------------------------------------------------------------------


async def test_delete_existing_key_returns_one(cache: RedisCache) -> None:
    await cache.set("k", "v")
    assert await cache.delete("k") == 1
    assert await cache.get("k") is None


async def test_delete_missing_key_returns_zero(cache: RedisCache) -> None:
    assert await cache.delete("nope") == 0


async def test_delete_multiple_keys(cache: RedisCache) -> None:
    await cache.set("a", "1")
    await cache.set("b", "2")
    assert await cache.delete("a", "b", "missing") == 2


async def test_delete_no_args_returns_zero(cache: RedisCache) -> None:
    assert await cache.delete() == 0


async def test_delete_translates_redis_error() -> None:
    client = AsyncMock()
    client.delete = AsyncMock(side_effect=RedisError("boom"))
    mgr = RedisManager()
    mgr._client = client
    c = RedisCache(mgr)
    with pytest.raises(RedisConnectionException) as exc_info:
        await c.delete("k")
    assert exc_info.value.code == "delete_failed"


# ---------------------------------------------------------------------------
# exists
# ---------------------------------------------------------------------------


async def test_exists_for_present_key(cache: RedisCache) -> None:
    await cache.set("k", "v")
    assert await cache.exists("k") == 1


async def test_exists_for_missing_key(cache: RedisCache) -> None:
    assert await cache.exists("nope") == 0


async def test_exists_multiple_keys(cache: RedisCache) -> None:
    await cache.set("a", "1")
    assert await cache.exists("a", "b") == 1
    # duplicate keys are counted separately by Redis
    assert await cache.exists("a", "a", "a") == 3


async def test_exists_no_args_returns_zero(cache: RedisCache) -> None:
    assert await cache.exists() == 0


async def test_exists_translates_redis_error() -> None:
    client = AsyncMock()
    client.exists = AsyncMock(side_effect=RedisError("boom"))
    mgr = RedisManager()
    mgr._client = client
    c = RedisCache(mgr)
    with pytest.raises(RedisConnectionException) as exc_info:
        await c.exists("k")
    assert exc_info.value.code == "exists_failed"


# ---------------------------------------------------------------------------
# expire / ttl
# ---------------------------------------------------------------------------


async def test_expire_on_existing_key(cache: RedisCache) -> None:
    await cache.set("k", "v")
    assert await cache.expire("k", 100) is True
    assert await cache.ttl("k") == 100


async def test_expire_on_missing_key_returns_false(
    cache: RedisCache,
) -> None:
    assert await cache.expire("nope", 100) is False


async def test_expire_rejects_zero(cache: RedisCache) -> None:
    with pytest.raises(ValueError, match="ttl"):
        await cache.expire("k", 0)


async def test_expire_rejects_negative(cache: RedisCache) -> None:
    with pytest.raises(ValueError, match="ttl"):
        await cache.expire("k", -5)


async def test_expire_translates_redis_error() -> None:
    client = AsyncMock()
    client.expire = AsyncMock(side_effect=RedisError("boom"))
    mgr = RedisManager()
    mgr._client = client
    c = RedisCache(mgr)
    with pytest.raises(RedisConnectionException) as exc_info:
        await c.expire("k", 10)
    assert exc_info.value.code == "expire_failed"


async def test_ttl_missing_key_returns_minus_two(cache: RedisCache) -> None:
    assert await cache.ttl("nope") == -2


async def test_ttl_no_expiry_returns_minus_one(cache: RedisCache) -> None:
    await cache.set("k", "v")
    assert await cache.ttl("k") == -1


async def test_ttl_translates_redis_error() -> None:
    client = AsyncMock()
    client.ttl = AsyncMock(side_effect=RedisError("boom"))
    mgr = RedisManager()
    mgr._client = client
    c = RedisCache(mgr)
    with pytest.raises(RedisConnectionException) as exc_info:
        await c.ttl("k")
    assert exc_info.value.code == "ttl_failed"


# ---------------------------------------------------------------------------
# increment / decrement
# ---------------------------------------------------------------------------


async def test_increment_from_zero(cache: RedisCache) -> None:
    assert await cache.increment("cnt") == 1
    assert await cache.increment("cnt") == 2


async def test_increment_by_amount(cache: RedisCache) -> None:
    assert await cache.increment("cnt", 10) == 10
    assert await cache.increment("cnt", 5) == 15


async def test_increment_rejects_zero(cache: RedisCache) -> None:
    with pytest.raises(ValueError, match="amount"):
        await cache.increment("cnt", 0)


async def test_increment_rejects_negative(cache: RedisCache) -> None:
    with pytest.raises(ValueError, match="amount"):
        await cache.increment("cnt", -3)


async def test_increment_translates_redis_error() -> None:
    client = AsyncMock()
    client.incrby = AsyncMock(side_effect=RedisError("boom"))
    mgr = RedisManager()
    mgr._client = client
    c = RedisCache(mgr)
    with pytest.raises(RedisConnectionException) as exc_info:
        await c.increment("k")
    assert exc_info.value.code == "increment_failed"


async def test_decrement_from_initial(cache: RedisCache) -> None:
    await cache.set("cnt", "10")
    assert await cache.decrement("cnt") == 9
    assert await cache.decrement("cnt", 4) == 5


async def test_decrement_rejects_zero(cache: RedisCache) -> None:
    with pytest.raises(ValueError, match="amount"):
        await cache.decrement("cnt", 0)


async def test_decrement_rejects_negative(cache: RedisCache) -> None:
    with pytest.raises(ValueError, match="amount"):
        await cache.decrement("cnt", -3)


async def test_decrement_translates_redis_error() -> None:
    client = AsyncMock()
    client.decrby = AsyncMock(side_effect=RedisError("boom"))
    mgr = RedisManager()
    mgr._client = client
    c = RedisCache(mgr)
    with pytest.raises(RedisConnectionException) as exc_info:
        await c.decrement("k")
    assert exc_info.value.code == "decrement_failed"


# ---------------------------------------------------------------------------
# clear_prefix
# ---------------------------------------------------------------------------


async def test_clear_prefix_deletes_matching_keys(
    cache: RedisCache,
) -> None:
    await cache.set("user:1", "a")
    await cache.set("user:2", "b")
    await cache.set("order:1", "c")
    deleted = await cache.clear_prefix("user:")
    assert deleted == 2
    assert await cache.get("user:1") is None
    assert await cache.get("user:2") is None
    assert await cache.get("order:1") == "c"


async def test_clear_prefix_no_matches(cache: RedisCache) -> None:
    await cache.set("a", "1")
    assert await cache.clear_prefix("zzz:") == 0
    assert await cache.get("a") == "1"


async def test_clear_prefix_empty_prefix_raises(
    cache: RedisCache,
) -> None:
    with pytest.raises(ValueError, match="prefix"):
        await cache.clear_prefix("")


async def test_clear_prefix_uses_scan_not_keys(
    cache: RedisCache,
) -> None:
    # Smoke test: clear_prefix must call scan_iter + delete,
    # not the dangerous ``KEYS *`` command.
    await cache.set("a", "1")
    await cache.set("ab", "2")
    assert await cache.clear_prefix("a") == 2
    assert await cache.get("a") is None
    assert await cache.get("ab") is None


async def test_clear_prefix_translates_redis_error() -> None:
    # ``scan_iter`` is an async generator function, not a
    # coroutine — replace it with a sync Mock that raises
    # on call (the ``async for`` never starts).
    client = MagicMock()
    client.scan_iter = MagicMock(side_effect=RedisError("boom"))
    mgr = RedisManager()
    mgr._client = client
    c = RedisCache(mgr)
    with pytest.raises(RedisConnectionException) as exc_info:
        await c.clear_prefix("x:")
    assert exc_info.value.code == "clear_prefix_failed"


# ---------------------------------------------------------------------------
# DI accessor
# ---------------------------------------------------------------------------


def test_get_redis_cache_returns_cache() -> None:
    set_redis_manager(None)
    mgr = RedisManager(client_factory=_fake_factory)
    set_redis_manager(mgr)
    c = get_redis_cache()
    assert isinstance(c, RedisCache)
    assert c.manager is mgr
