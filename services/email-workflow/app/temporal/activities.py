"""Temporal activities: the generic dispatcher + execution-tracking writers.

Only ONE generic ``execute_activity`` activity exists — it looks up
``payload["activity_key"]`` in the trusted Activity Registry and runs it.
Temporal never hardcodes per-node-type activities (no ``InvoiceActivity``/
``EmailActivity`` Temporal activities — just this single dispatcher).
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from temporalio import activity

from app.config import logger
from app.db.session import SessionLocal
from app.models.execution import ActivityExecution, WorkflowExecution
from app.services.registry import get_activity, is_registered
from app.services.template import resolve_value


@activity.defn(name="mark_execution_started")
async def mark_execution_started(execution_id: int) -> None:
    """Flip a WorkflowExecution row to RUNNING and stamp started_at."""
    async with SessionLocal() as db:
        execution = await db.get(WorkflowExecution, execution_id)
        if execution is not None:
            execution.status = "RUNNING"
            execution.started_at = dt.datetime.now(dt.UTC)
            await db.commit()
    logger.info("[WORKFLOW] execution started", execution_id=execution_id)


@activity.defn(name="mark_execution_finished")
async def mark_execution_finished(payload: dict[str, Any]) -> None:
    """Persist the final status/result/error for a WorkflowExecution row."""
    execution_id = payload["execution_id"]
    async with SessionLocal() as db:
        execution = await db.get(WorkflowExecution, execution_id)
        if execution is not None:
            execution.status = payload["status"]
            execution.output_data = payload.get("output_data")
            execution.error = payload.get("error")
            execution.completed_at = dt.datetime.now(dt.UTC)
            await db.commit()

    if payload["status"] == "COMPLETED":
        logger.info("[WORKFLOW] execution completed", execution_id=execution_id)
    else:
        logger.error("[WORKFLOW] execution failed", execution_id=execution_id, error=payload.get("error"))


@activity.defn(name="execute_activity")
async def execute_activity(payload: dict[str, Any]) -> dict[str, Any]:
    """Resolve ``activity_key`` through the registry and execute the node.

    Persists an ``ActivityExecution`` row so per-node status is queryable
    even while the workflow is still running.
    """
    execution_id = payload["execution_id"]
    node_id = payload["node_id"]
    activity_key = payload["activity_key"]
    input_data = resolve_value(payload.get("input_data") or {}, payload.get("context") or {})
    config = resolve_value(payload.get("config") or {}, payload.get("context") or {})
    context = payload.get("context") or {}

    logger.info("[ACTIVITY] started", activity=activity_key, node_id=node_id)

    async with SessionLocal() as db:
        node_execution = ActivityExecution(
            execution_id=execution_id,
            node_id=node_id,
            activity_key=activity_key,
            status="RUNNING",
            input_data=input_data,
            started_at=dt.datetime.now(dt.UTC),
        )
        db.add(node_execution)
        await db.commit()

        if not is_registered(activity_key):
            result: dict[str, Any] = {
                "success": False,
                "data": None,
                "metadata": {"activity": activity_key},
                "error": f"Unknown activity type '{activity_key}'",
            }
        else:
            try:
                instance = get_activity(activity_key)
                result = await instance.run(input_data, config, context)
            except Exception as exc:  # activity adapters shouldn't raise, but guard anyway
                result = {
                    "success": False,
                    "data": None,
                    "metadata": {"activity": activity_key},
                    "error": str(exc),
                }

        node_execution.status = "COMPLETED" if result.get("success") else "FAILED"
        node_execution.output_data = result.get("data")
        node_execution.error = result.get("error")
        node_execution.completed_at = dt.datetime.now(dt.UTC)
        await db.commit()

    if result.get("success"):
        logger.info("[ACTIVITY] completed", activity=activity_key, node_id=node_id)
    else:
        logger.error("[ACTIVITY] failed", activity=activity_key, node_id=node_id, error=result.get("error"))

    return result
