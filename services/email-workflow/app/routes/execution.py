"""Execution status routes for workflow-service."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.config import settings
from app.db.session import get_db
from app.schemas.execution import WorkflowExecutionOut
from app.services import execution as execution_service
from app.services.execution_stream import resolve_execution_pk, stream_execution_events

router = APIRouter(tags=["Executions"])


@router.get("/{execution_id}", response_model=WorkflowExecutionOut)
async def get_execution(
    execution_id: str,
    db: AsyncSession = Depends(get_db),
) -> WorkflowExecutionOut:
    """GET the status/result of a workflow execution, including per-node activity status."""
    return await execution_service.get_execution(db, execution_id)


@router.get("/{execution_id}/stream")
async def stream_execution(
    execution_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> EventSourceResponse:
    """Live-stream per-node execution status via SSE.

    Sends backlog first (so a client joining mid-run isn't missing
    anything), then live-tails new node/workflow events, resuming from
    Last-Event-ID on reconnect. Closes itself once the run reaches a
    terminal status.
    """
    pk = await resolve_execution_pk(db, execution_id)
    last_id = request.headers.get("last-event-id", "0")

    async def event_generator() -> AsyncGenerator[dict[str, Any], None]:
        try:
            async with asyncio.timeout(settings.sse_max_duration_seconds):
                async for event in stream_execution_events(
                    db, execution_id, pk, request, last_id
                ):
                    yield event
        except TimeoutError:
            yield {"event": "stream_timeout", "data": "{}"}

    return EventSourceResponse(
        event_generator(),
        ping=settings.sse_heartbeat_seconds,
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
