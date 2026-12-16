"""Redis Streams client for publishing/reading live workflow execution events.

Redis here is a temporary relay for live SSE delivery, never the source of
truth — Postgres (WorkflowExecution/ActivityExecution) already holds the
durable record before any event is published. A Redis outage degrades live
push only; it must never affect workflow execution or its DB writes.
"""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from functools import lru_cache
from typing import Any

import redis.asyncio as redis

from app.config import logger, settings

_STREAM_MAXLEN = 1000
_STREAM_TTL_SECONDS = 24 * 60 * 60
_BLOCK_MS = 15000


@lru_cache(maxsize=1)
def get_redis_client() -> redis.Redis:
    """Lazily create and cache a single Redis connection pool for this process."""
    return redis.from_url(settings.redis_url, decode_responses=True)


def stream_key(execution_id: int) -> str:
    """Single source of truth for the Redis Stream key naming convention.

    Publisher (temporal/activities.py) and subscriber (execution_stream.py)
    must always derive the same key from the same integer execution PK.
    """
    return f"execution:{execution_id}:events"


async def publish_execution_event(execution_id: int, event: dict[str, Any]) -> None:
    """Append an event to this execution's stream.

    Never raises: a Redis outage must not break workflow execution or DB
    consistency, only degrade live-push delivery (frontend falls back to
    the existing polling endpoint).
    """
    try:
        client = get_redis_client()
        key = stream_key(execution_id)
        payload = {k: json.dumps(v, default=str) for k, v in event.items()}
        await client.xadd(key, payload, maxlen=_STREAM_MAXLEN, approximate=True)
        await client.expire(key, _STREAM_TTL_SECONDS)
    except Exception:
        logger.warning(
            "[EVENTS] failed to publish execution event",
            execution_id=execution_id,
        )


async def read_stream(
    execution_id: int,
    last_id: str = "0",
) -> AsyncGenerator[tuple[str, dict[str, Any]], None]:
    """Yield backlog entries first, then live-tail new ones.

    One continuous cursor: XRANGE from last_id covers "already happened"
    (mid-join backlog), then XREAD BLOCK covers "still to happen" (live
    tail) — there is no gap between the two phases to lose or duplicate
    an event across, since both read forward from the same last_id cursor.
    """
    client = get_redis_client()
    key = stream_key(execution_id)

    # XRANGE's min bound is inclusive, but last_id is "already delivered" —
    # use "(" for exclusive-after-this-id so a resume never re-sends it.
    # "0" is not a real entry id, so it stays inclusive (reads from the start).
    range_min = f"({last_id}" if last_id != "0" else "0"
    backlog = await client.xrange(key, min=range_min, max="+")
    for entry_id, fields in backlog:
        yield entry_id, {k: json.loads(v) for k, v in fields.items()}
        last_id = entry_id

    while True:
        result = await client.xread({key: last_id}, block=_BLOCK_MS, count=10)
        if not result:
            continue
        for _stream_name, entries in result:
            for entry_id, fields in entries:
                yield entry_id, {k: json.loads(v) for k, v in fields.items()}
                last_id = entry_id
