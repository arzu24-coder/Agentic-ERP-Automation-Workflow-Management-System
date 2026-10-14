"""Tests for live SSE delivery of workflow execution events."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from docforensic_common.exceptions.http import NotFoundException

from app.services import events as events_module
from app.services.execution_stream import resolve_execution_pk, stream_execution_events


def _fake_request(disconnected: bool = False) -> MagicMock:
    request = MagicMock()
    request.is_disconnected = AsyncMock(return_value=disconnected)
    request.headers = {}
    return request


def _activity_event(node_id: str, status: str, **overrides) -> dict:
    base = {
        "type": "activity",
        "node_id": node_id,
        "activity_key": f"{node_id}_key",
        "status": status,
        "input_data": {},
        "output_data": None,
        "error": None,
        "started_at": datetime.now(UTC),
        "completed_at": None,
    }
    base.update(overrides)
    return base


def _workflow_event(status: str, **overrides) -> dict:
    base = {
        "type": "workflow",
        "node_id": None,
        "activity_key": None,
        "status": status,
        "input_data": None,
        "output_data": None,
        "error": None,
        "started_at": datetime.now(UTC),
        "completed_at": None,
    }
    base.update(overrides)
    return base


async def _entries(*events: dict):
    """Build an async generator mimicking events.read_stream's yield shape."""
    for i, event in enumerate(events, start=1):
        yield f"{i}-0", event


@pytest.mark.asyncio
async def test_resolve_execution_pk_found():
    db = AsyncMock()
    scalar_result = MagicMock()
    scalar_result.scalar_one_or_none.return_value = 42
    db.execute = AsyncMock(return_value=scalar_result)

    pk = await resolve_execution_pk(db, "exec_abc123")

    assert pk == 42


@pytest.mark.asyncio
async def test_resolve_execution_pk_not_found():
    db = AsyncMock()
    scalar_result = MagicMock()
    scalar_result.scalar_one_or_none.return_value = None
    db.execute = AsyncMock(return_value=scalar_result)

    with pytest.raises(NotFoundException):
        await resolve_execution_pk(db, "exec_missing")


@pytest.mark.asyncio
async def test_stream_yields_backlog_then_closes_on_terminal(monkeypatch):
    """Already-completed run: everything comes from Redis backlog, no live-tail."""
    events = [
        _activity_event("email_conn", "RUNNING"),
        _activity_event("email_conn", "COMPLETED"),
        _workflow_event("COMPLETED"),
    ]

    async def fake_read_stream(execution_id, last_id="0"):
        async for item in _entries(*events):
            yield item

    monkeypatch.setattr(
        "app.services.execution_stream.read_stream", fake_read_stream
    )

    request = _fake_request(disconnected=False)
    db = AsyncMock()

    received = []
    async for sse_event in stream_execution_events(db, "exec_abc123", 42, request):
        received.append(sse_event)

    assert len(received) == 3
    assert received[-1]["data"]["type"] == "workflow"
    assert received[-1]["data"]["status"] == "COMPLETED"


@pytest.mark.asyncio
async def test_mid_join_backlog_then_live_no_gap_no_duplicate(monkeypatch):
    """Events already in the stream (before this reader existed) plus events
    appended afterward must all be delivered exactly once, in order."""
    backlog = [
        _activity_event("email_conn", "RUNNING"),
        _activity_event("email_conn", "COMPLETED"),
    ]
    live = [
        _activity_event("email_receive", "RUNNING"),
        _workflow_event("COMPLETED"),
    ]

    async def fake_read_stream(execution_id, last_id="0"):
        async for item in _entries(*backlog, *live):
            yield item

    monkeypatch.setattr(
        "app.services.execution_stream.read_stream", fake_read_stream
    )

    request = _fake_request(disconnected=False)
    db = AsyncMock()

    received = [
        e async for e in stream_execution_events(db, "exec_abc123", 42, request)
    ]

    node_ids = [e["data"].get("node_id") for e in received]
    assert node_ids == ["email_conn", "email_conn", "email_receive", None]
    assert len(received) == len(set(e["id"] for e in received))  # no duplicate ids


@pytest.mark.asyncio
async def test_disconnect_stops_stream(monkeypatch):
    events = [
        _activity_event("email_conn", "RUNNING"),
        _activity_event("email_conn", "COMPLETED"),
        _activity_event("email_receive", "RUNNING"),
    ]

    async def fake_read_stream(execution_id, last_id="0"):
        async for item in _entries(*events):
            yield item

    monkeypatch.setattr(
        "app.services.execution_stream.read_stream", fake_read_stream
    )

    call_count = 0

    async def is_disconnected():
        nonlocal call_count
        call_count += 1
        return call_count > 1  # disconnect after the first event

    request = MagicMock()
    request.is_disconnected = is_disconnected
    db = AsyncMock()

    received = [
        e async for e in stream_execution_events(db, "exec_abc123", 42, request)
    ]

    assert len(received) == 1


@pytest.mark.asyncio
async def test_publish_execution_event_swallows_redis_errors(monkeypatch):
    """A Redis outage must never propagate — workflow execution stays unaffected."""
    broken_client = MagicMock()
    broken_client.xadd = AsyncMock(side_effect=ConnectionError("redis is down"))

    monkeypatch.setattr(events_module, "get_redis_client", lambda: broken_client)

    # Should not raise.
    await events_module.publish_execution_event(42, {"type": "workflow", "status": "RUNNING"})
