"""Async Redis cache utility for DocForensic microservices.

Provides a thin async wrapper around redis.asyncio with:
- Automatic JSON serialisation
- TTL-based expiration
- Graceful degradation (cache miss on failure, never crash)
- Key namespacing per service
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import redis.asyncio as aioredis

_pool: aioredis.Redis | None = None


async def init_redis(redis_url: str) -> None:
    """Initialise the module-level Redis connection pool."""
    global _pool
    if _pool is None:
        _pool = aioredis.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=2,
        )


async def close_redis() -> None:
    """Gracefully close the Redis pool."""
    global _pool
    if _pool:
        await _pool.aclose()
        _pool = None


def _get_pool() -> aioredis.Redis | None:
    return _pool


def make_cache_key(*parts: str) -> str:
    """Build a namespaced cache key.

    >>> make_cache_key("llm", "tool", "abc123")
    'df:llm:tool:abc123'
    """
    return "df:" + ":".join(parts)


def hash_text(*parts: str) -> str:
    """SHA-256 hash of concatenated parts — deterministic cache key component."""
    return hashlib.sha256(":".join(parts).encode()).hexdigest()[:16]


async def cache_get(key: str) -> Any | None:
    """Get a JSON-deserialised value from cache. Returns None on miss or error."""
    pool = _get_pool()
    if pool is None:
        return None
    try:
        raw = await pool.get(key)
        if raw is None:
            return None
        return json.loads(raw)
    except Exception:
        return None


async def cache_set(key: str, value: Any, ttl_seconds: int = 300) -> None:
    """Set a JSON-serialised value in cache with TTL. Silently fails on error."""
    pool = _get_pool()
    if pool is None:
        return
    try:
        await pool.set(key, json.dumps(value, default=str), ex=ttl_seconds)
    except Exception:
        pass


async def cache_delete(key: str) -> None:
    """Delete a cache key. Silently fails on error."""
    pool = _get_pool()
    if pool is None:
        return
    try:
        await pool.delete(key)
    except Exception:
        pass


async def cache_delete_pattern(pattern: str) -> None:
    """Delete all keys matching a glob pattern. Use sparingly."""
    pool = _get_pool()
    if pool is None:
        return
    try:
        cursor = None
        while cursor != 0:
            cursor, keys = await pool.scan(cursor=cursor or 0, match=pattern, count=100)
            if keys:
                await pool.delete(*keys)
    except Exception:
        pass
