"""Temporal activities."""

from __future__ import annotations

import datetime as dt
from typing import Any

from temporalio import activity

from app.config import logger
from app.db.session import SessionLocal
from app.models.execution import (
    ActivityExecution,
    WorkflowExecution,
)
from app.services.registry import (
    get_activity,
    is_registered,
)
from app.services.template import VariableResolutionError, resolve_value


@activity.defn(name="mark_execution_started")
async def mark_execution_started(
    execution_id: int,
) -> None:

    async with SessionLocal() as db:

        execution = await db.get(
            WorkflowExecution,
            execution_id,
        )

        if execution is not None:
            execution.status = "RUNNING"

            execution.started_at = (
                dt.datetime.now(dt.UTC)
            )

            await db.commit()

    logger.info(
        "[WORKFLOW] execution started",
        execution_id=execution_id,
    )


@activity.defn(name="mark_execution_finished")
async def mark_execution_finished(
    payload: dict[str, Any],
) -> None:

    execution_id = payload["execution_id"]

    async with SessionLocal() as db:

        execution = await db.get(
            WorkflowExecution,
            execution_id,
        )

        if execution is not None:

            execution.status = payload["status"]

            execution.output_data = (
                payload.get("output_data")
            )

            execution.error = payload.get(
                "error"
            )

            execution.completed_at = (
                dt.datetime.now(dt.UTC)
            )

            await db.commit()

    if payload["status"] == "COMPLETED":

        logger.info(
            "[WORKFLOW] execution completed",
            execution_id=execution_id,
        )

    else:

        logger.error(
            "[WORKFLOW] execution failed",
            execution_id=execution_id,
            error=payload.get("error"),
        )


def _inject_email_connection(
    config: dict[str, Any],
    context: dict[str, Any],
    email_connection_node_id: str | None,
) -> dict[str, Any]:
    """Inject connection data from email_connection output."""

    if email_connection_node_id is None:
        return config

    connection_result = context.get(
        email_connection_node_id
    ) or {}

    connection_data = (
        connection_result.get("data") or {}
    )

    connection_id = connection_data.get(
        "connection_id"
    )

    if connection_id is None:
        return config

    merged_config = dict(config)

    merged_config["connection_id"] = (
        connection_id
    )

    provider = connection_data.get(
        "provider"
    )

    if provider is not None:
        merged_config["provider"] = provider

    return merged_config


def _inject_email_receive_messages(
    config: dict[str, Any],
    context: dict[str, Any],
    email_receive_node_id: str | None,
) -> dict[str, Any]:
    """Inject the nearest upstream email_receive node's messages into
    email_reply, so the frontend never has to bind them explicitly."""

    if email_receive_node_id is None:
        return config

    if config.get("messages") is not None:
        # Explicitly provided (e.g. legacy workflows) — don't override.
        return config

    receive_result = context.get(
        email_receive_node_id
    ) or {}

    receive_data = (
        receive_result.get("data") or {}
    )

    messages = receive_data.get("messages")

    if messages is None:
        return config

    merged_config = dict(config)
    merged_config["messages"] = messages

    return merged_config


def _inject_s3_connection(
    config: dict[str, Any],
    context: dict[str, Any],
    s3_connection_node_id: str | None,
) -> dict[str, Any]:
    """Inject connection data from s3_connection output."""

    if s3_connection_node_id is None:
        return config

    if config.get("connection_id") is not None:
        return config

    connection_result = context.get(
        s3_connection_node_id
    ) or {}

    connection_data = (
        connection_result.get("data") or {}
    )

    connection_id = connection_data.get(
        "connection_id"
    )

    if connection_id is None:
        return config

    merged_config = dict(config)
    merged_config["connection_id"] = connection_id

    bucket_name = connection_data.get("bucket_name")
    if bucket_name is not None and "bucket_name" not in merged_config:
        merged_config["bucket_name"] = bucket_name

    region = connection_data.get("region")
    if region is not None and "region" not in merged_config:
        merged_config["region"] = region

    return merged_config


@activity.defn(name="execute_activity")
async def execute_activity(
    payload: dict[str, Any],
) -> dict[str, Any]:

    execution_id = payload["execution_id"]

    node_id = payload["node_id"]

    activity_key = payload["activity_key"]

    context = dict(
    payload.get("context") or {}
    )

    # Internal execution metadata is not part of
    # workflow-node output.
    # BrowserSessionManager uses it to bind a
    # live session to one execution.
    context["__execution_id"] = execution_id

    try:
        input_data = resolve_value(
            payload.get("input_data") or {},
            context,
            strict=True,
        )

        config = resolve_value(
            payload.get("config") or {},
            context,
            strict=True,
        )
    except VariableResolutionError as exc:
        err_msg = str(exc)
        logger.error(
            "[ACTIVITY] variable resolution failed",
            activity=activity_key,
            node_id=node_id,
            error=err_msg,
        )
        async with SessionLocal() as db:
            node_execution = ActivityExecution(
                execution_id=execution_id,
                node_id=node_id,
                activity_key=activity_key,
                status="FAILED",
                input_data=payload.get("input_data") or {},
                error=err_msg,
                started_at=dt.datetime.now(dt.UTC),
                completed_at=dt.datetime.now(dt.UTC),
            )
            db.add(node_execution)
            await db.commit()

        return {
            "success": False,
            "data": None,
            "metadata": {
                "activity": activity_key,
            },
            "error": err_msg,
        }

    config = _inject_email_connection(
        config=config,
        context=context,
        email_connection_node_id=payload.get(
            "email_connection_node_id"
        ),
    )

    # -------------------------------------------------------------
    # Email receive message injection
    # -------------------------------------------------------------

    config = _inject_email_receive_messages(
        config=config,
        context=context,
        email_receive_node_id=payload.get(
            "email_receive_node_id"
        ),
    )

    # -------------------------------------------------------------
    # S3 connection injection
    # -------------------------------------------------------------

    config = _inject_s3_connection(
        config=config,
        context=context,
        s3_connection_node_id=payload.get(
            "s3_connection_node_id"
        ),
    )

    logger.info(
        "[ACTIVITY] started",
        activity=activity_key,
        node_id=node_id,
    )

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
                "metadata": {
                    "activity": activity_key,
                },
                "error": (
                    f"Unknown activity type "
                    f"'{activity_key}'"
                ),
            }

        else:

            try:

                instance = get_activity(
                    activity_key
                )

                result = await instance.run(
                    input_data,
                    config,
                    context,
                )

            except Exception as exc:

                result = {
                    "success": False,
                    "data": None,
                    "metadata": {
                        "activity": activity_key,
                    },
                    "error": str(exc),
                }

        node_execution.status = (
            "COMPLETED"
            if result.get("success")
            else "FAILED"
        )

        node_execution.output_data = (
            result.get("data")
        )

        node_execution.error = (
            result.get("error")
        )

        node_execution.completed_at = (
            dt.datetime.now(dt.UTC)
        )

        await db.commit()

    if result.get("success"):

        logger.info(
            "[ACTIVITY] completed",
            activity=activity_key,
            node_id=node_id,
        )

    else:

        logger.error(
            "[ACTIVITY] failed",
            activity=activity_key,
            node_id=node_id,
            error=result.get("error"),
        )

    return result