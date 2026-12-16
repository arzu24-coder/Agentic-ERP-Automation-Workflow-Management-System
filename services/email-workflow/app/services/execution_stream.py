"""Orchestrates live SSE delivery of workflow execution events."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Any

from docforensic_common.exceptions.http import (
    InternalServerErrorException,
    NotFoundException,
)
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.activities.http_request import mask_encrypted_values
from app.config import logger
from app.models.execution import WorkflowExecution
from app.services.events import read_stream
from app.services.execution import get_execution

_TERMINAL_STATUSES = ("COMPLETED", "FAILED")


async def resolve_execution_pk(db: AsyncSession, execution_key: str) -> int:
    """Resolve the public execution_key to the internal integer PK.

    This is the one conversion point everything downstream (Redis stream
    key, ActivityExecution rows) depends on — Temporal/activities.py only
    ever has the integer PK in scope, never the public execution_key.
    """
    try:
        result = await db.execute(
            select(WorkflowExecution.id).where(
                WorkflowExecution.execution_key == execution_key
            )
        )
        pk = result.scalar_one_or_none()

    except SQLAlchemyError:
        logger.exception(
            "Database error while resolving execution: %s",
            execution_key,
        )
        raise InternalServerErrorException(
            message="Unable to resolve execution",
            detail="An error occurred while resolving the execution.",
        ) from None

    if pk is None:
        raise NotFoundException(
            message="Execution not found",
            detail=f"Execution with key '{execution_key}' was not found.",
        )

    return pk


async def stream_execution_events(
    db: AsyncSession,
    execution_key: str,
    execution_id: int,
    request: Request,
    last_id: str = "0",
) -> AsyncGenerator[dict[str, Any], None]:
    """Yield SSE-formatted events for this execution.

    Backlog first (from Redis, or from Postgres if the Redis stream has
    expired/is empty but the run already finished), then live-tail until a
    terminal workflow status is seen or the client disconnects.
    """
    sent_any = False

    async for entry_id, fields in read_stream(execution_id, last_id):
        sent_any = True

        if await request.is_disconnected():
            return

        if isinstance(fields, dict):
            if "input_data" in fields:
                fields["input_data"] = mask_encrypted_values(fields["input_data"])
            if "output_data" in fields:
                fields["output_data"] = mask_encrypted_values(fields["output_data"])

        yield {"id": entry_id, "data": fields}

        if fields.get("type") == "workflow" and fields.get("status") in _TERMINAL_STATUSES:
            return

    if sent_any:
        return

    # Redis stream is empty (expired/flushed, or events predate this feature).
    # Fall back to Postgres for a one-shot backlog; only makes sense to send
    # anything if the run is already terminal — otherwise there is nothing
    # live to tail from here (no stream entries, so no future XADD to catch).
    execution = await get_execution(db, execution_key)

    if execution.status not in _TERMINAL_STATUSES:
        return

    for activity in execution.activities:
        if await request.is_disconnected():
            return
        yield {
            "id": "0",
            "data": {
                "type": "activity",
                "node_id": activity.node_id,
                "activity_key": activity.activity_key,
                "status": activity.status,
                "input_data": activity.input_data,
                "output_data": activity.output_data,
                "error": activity.error,
                "started_at": activity.started_at,
                "completed_at": activity.completed_at,
            },
        }

    yield {
        "id": "0",
        "data": {
            "type": "workflow",
            "node_id": None,
            "activity_key": None,
            "status": execution.status,
            "input_data": None,
            "output_data": execution.result,
            "error": execution.error,
            "started_at": execution.started_at,
            "completed_at": execution.completed_at,
        },
    }
