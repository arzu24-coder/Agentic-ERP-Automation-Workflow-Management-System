"""Temporal activities."""

from __future__ import annotations

import datetime as dt
from typing import Any
import uuid

from sqlalchemy import select
from temporalio import activity

from app.activities.http_request import mask_encrypted_values, mask_http_payload
from app.config import logger
from app.db.session import SessionLocal
from app.models.execution import (
    ActivityExecution,
    WorkflowExecution,
)
from app.models.workflow_schedule import WorkflowSchedule
from app.services.events import publish_execution_event
from app.services.notification_service import send_schedule_notification
from app.services.registry import (
    get_activity,
    is_registered,
)
from app.services.template import (
    VariableResolutionError,
    resolve_value,
)

BROWSER_ACTIVITY_PREFIX = "browser_"
BROWSER_OPEN_ACTIVITY_KEY = "browser_open"


def _mask_activity_input(activity_key: str, data: Any) -> Any:
    """Mask sensitive fields in activity input before persisting or streaming."""
    if activity_key == "http_api_request" and isinstance(data, dict):
        return mask_http_payload(data)
    return mask_encrypted_values(data)


def _is_non_empty_string(
    value: Any,
) -> bool:

    return (
        isinstance(value, str)
        and bool(value.strip())
    )


def _inject_browser_session(
    *,
    activity_key: str,
    input_data: dict[str, Any],
    config: dict[str, Any],
    browser_session_id: str | None,
) -> tuple[
    dict[str, Any],
    dict[str, Any],
]:
    """
    Automatically inject the active browser session.

    Frontend workflow configuration does NOT need to contain
    session_id.

    Example frontend input:

        {
            "url": "https://example.com"
        }

    Runtime input becomes:

        {
            "url": "https://example.com",
            "session_id": "browser_abc123"
        }

    browser_open is excluded because browser_open itself
    creates the session.

    Explicit session_id is still supported.
    """

    # Non-browser activity.
    if not activity_key.startswith(
        BROWSER_ACTIVITY_PREFIX
    ):
        return (
            input_data,
            config,
        )

    # browser_open creates the session.
    if activity_key == BROWSER_OPEN_ACTIVITY_KEY:
        return (
            input_data,
            config,
        )

    resolved_input = dict(
        input_data
    )

    resolved_config = dict(
        config
    )

    # -------------------------------------------------------------
    # 1. Explicit session_id in input
    # -------------------------------------------------------------

    input_session = (
        resolved_input.get(
            "session_id"
        )
    )

    if _is_non_empty_string(
        input_session
    ):
        return (
            resolved_input,
            resolved_config,
        )

    # -------------------------------------------------------------
    # 2. Explicit session_id in config
    # -------------------------------------------------------------

    config_session = (
        resolved_config.get(
            "session_id"
        )
    )

    if _is_non_empty_string(
        config_session
    ):

        resolved_input[
            "session_id"
        ] = config_session.strip()

        return (
            resolved_input,
            resolved_config,
        )

    # -------------------------------------------------------------
    # 3. Automatically inject runtime session
    # -------------------------------------------------------------

    if _is_non_empty_string(
        browser_session_id
    ):

        resolved_input[
            "session_id"
        ] = browser_session_id.strip()

    # If no session exists, don't generate one here.
    #
    # The browser activity will return its normal:
    #
    # "session_id is required"
    #
    # error.
    #
    # This prevents accidentally creating a new browser
    # session for every browser activity.

    return (
        resolved_input,
        resolved_config,
    )


@activity.defn(name="init_scheduled_execution")
async def init_scheduled_execution(
    payload: dict[str, Any],
) -> int:
    """Create a WorkflowExecution row for an automated Temporal scheduled run.

    Enables per-node execution logging, status tracking, and live SSE event
    streaming for scheduled workflows, exactly matching manual runs.
    """
    workflow_id = payload.get("workflow_id")
    workflow_version = payload.get("workflow_version")
    workflow_definition = payload.get("workflow_definition") or {}
    schedule_id = payload.get("schedule_id")
    temporal_wf_id = payload.get("temporal_workflow_id")
    temporal_run_id = payload.get("temporal_run_id")

    execution_key = f"exec_sched_{uuid.uuid4().hex[:12]}"

    async with SessionLocal() as db:
        execution = WorkflowExecution(
            execution_key=execution_key,
            workflow_id=workflow_id,
            workflow_version=workflow_version,
            schedule_id=schedule_id,
            temporal_workflow_id=temporal_wf_id,
            temporal_run_id=temporal_run_id,
            status="PENDING",
            input_data=mask_encrypted_values(payload.get("input_data") or workflow_definition),
        )
        db.add(execution)

        # Update WorkflowSchedule.last_execution_at if schedule_id is provided
        if schedule_id:
            sched_result = await db.execute(
                select(WorkflowSchedule).where(WorkflowSchedule.id == schedule_id)
            )
            sched = sched_result.scalar_one_or_none()
            if sched is not None:
                sched.last_execution_at = dt.datetime.now(dt.timezone.utc)

        await db.commit()
        await db.refresh(execution)

        logger.info(
            "[SCHEDULER] Initialized scheduled workflow execution record",
            execution_id=execution.id,
            execution_key=execution_key,
            workflow_id=workflow_id,
            schedule_id=schedule_id,
        )
        return execution.id


@activity.defn(
    name="mark_execution_started"
)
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

            await publish_execution_event(
                execution_id,
                {
                    "type": "workflow",
                    "node_id": None,
                    "activity_key": None,
                    "status": "RUNNING",
                    "input_data": None,
                    "output_data": None,
                    "error": None,
                    "started_at": execution.started_at,
                    "completed_at": None,
                },
            )

    logger.info(
        "[WORKFLOW] execution started",
        execution_id=execution_id,
    )


@activity.defn(
    name="record_control_flow_node"
)
async def record_control_flow_node(
    payload: dict[str, Any],
) -> int | None:
    """Persist + publish a control-flow node (if/loop/etc.) lifecycle event.

    Control-flow nodes are interpreted inside the Temporal workflow and never
    pass through `execute_activity`, so without this they produce no
    ActivityExecution row and no live event for the frontend.

    Pass `row_id=None` with status RUNNING to create the row; pass the
    returned id with COMPLETED/FAILED to finalize it.
    """
    execution_id = payload["execution_id"]
    status = payload["status"]
    row_id = payload.get("row_id")
    now = dt.datetime.now(dt.UTC)

    masked_input = mask_encrypted_values(payload.get("input_data") or {})
    masked_output = mask_encrypted_values(payload.get("output_data"))

    async with SessionLocal() as db:
        node_execution = (
            await db.get(ActivityExecution, row_id) if row_id else None
        )
        if node_execution is None:
            node_execution = ActivityExecution(
                execution_id=execution_id,
                node_id=payload["node_id"],
                activity_key=payload["activity_key"],
                status=status,
                input_data=masked_input,
                started_at=now,
            )
            db.add(node_execution)
        else:
            node_execution.status = status

        if status != "RUNNING":
            node_execution.output_data = masked_output
            node_execution.error = payload.get("error")
            node_execution.completed_at = now

        await db.commit()

        await publish_execution_event(
            execution_id,
            {
                "type": "activity",
                "node_id": node_execution.node_id,
                "activity_key": node_execution.activity_key,
                "status": status,
                "input_data": node_execution.input_data,
                "output_data": node_execution.output_data,
                "error": node_execution.error,
                "started_at": node_execution.started_at,
                "completed_at": node_execution.completed_at,
            },
        )
        return node_execution.id


@activity.defn(
    name="mark_execution_finished"
)
async def mark_execution_finished(
    payload: dict[str, Any],
) -> None:

    execution_id = payload[
        "execution_id"
    ]

    async with SessionLocal() as db:

        execution = await db.get(
            WorkflowExecution,
            execution_id,
        )

        if execution is not None:

            execution.status = (
                payload["status"]
            )

            execution.output_data = mask_encrypted_values(
                payload.get(
                    "output_data"
                )
            )

            execution.error = (
                payload.get(
                    "error"
                )
            )

            execution.completed_at = (
                dt.datetime.now(dt.UTC)
            )

            await db.commit()

            await publish_execution_event(
                execution_id,
                {
                    "type": "workflow",
                    "node_id": None,
                    "activity_key": None,
                    "status": execution.status,
                    "input_data": None,
                    "output_data": execution.output_data,
                    "error": execution.error,
                    "started_at": execution.started_at,
                    "completed_at": execution.completed_at,
                },
            )

            # Optional notification dispatch if triggered from a schedule
            if execution.schedule_id:
                try:
                    sched_res = await db.execute(
                        select(WorkflowSchedule).where(WorkflowSchedule.id == execution.schedule_id)
                    )
                    sched = sched_res.scalar_one_or_none()
                    if sched is not None:
                        await send_schedule_notification(
                            schedule=sched,
                            execution_status=execution.status,
                            execution_key=execution.execution_key,
                            error_message=execution.error,
                            output_data=execution.output_data,
                        )
                except Exception as notif_err:
                    logger.error("[NOTIFICATION] Error dispatching schedule notification: %s", notif_err)

    if payload["status"] == "COMPLETED":

        logger.info(
            "[WORKFLOW] execution completed",
            execution_id=execution_id,
        )

    else:

        logger.error(
            "[WORKFLOW] execution failed",
            execution_id=execution_id,
            error=payload.get(
                "error"
            ),
        )


def _inject_email_connection(
    config: dict[str, Any],
    context: dict[str, Any],
    email_connection_node_id: str | None,
) -> dict[str, Any]:

    if email_connection_node_id is None:
        return config

    connection_result = (
        context.get(
            email_connection_node_id
        )
        or {}
    )

    connection_data = (
        connection_result.get(
            "data"
        )
        or {}
    )

    connection_id = (
        connection_data.get(
            "connection_id"
        )
    )

    if connection_id is None:
        return config

    merged_config = dict(
        config
    )

    merged_config[
        "connection_id"
    ] = connection_id

    provider = connection_data.get(
        "provider"
    )

    if provider is not None:

        merged_config[
            "provider"
        ] = provider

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

    if config.get(
        "messages"
    ) is not None:
        # Explicitly provided (e.g. legacy workflows) — don't override.
        return config

    receive_result = (
        context.get(
            email_receive_node_id
        )
        or {}
    )

    receive_data = (
        receive_result.get(
            "data"
        )
        or {}
    )

    messages = receive_data.get(
        "messages"
    )

    if messages is None:
        return config

    merged_config = dict(
        config
    )

    merged_config[
        "messages"
    ] = messages

    return merged_config


def _inject_s3_connection(
    config: dict[str, Any],
    context: dict[str, Any],
    s3_connection_node_id: str | None,
) -> dict[str, Any]:

    if s3_connection_node_id is None:
        return config

    if config.get(
        "connection_id"
    ) is not None:
        return config

    connection_result = (
        context.get(
            s3_connection_node_id
        )
        or {}
    )

    connection_data = (
        connection_result.get(
            "data"
        )
        or {}
    )

    connection_id = (
        connection_data.get(
            "connection_id"
        )
    )

    if connection_id is None:
        return config

    merged_config = dict(
        config
    )

    merged_config[
        "connection_id"
    ] = connection_id

    bucket_name = (
        connection_data.get(
            "bucket_name"
        )
    )

    if (
        bucket_name is not None
        and "bucket_name"
        not in merged_config
    ):

        merged_config[
            "bucket_name"
        ] = bucket_name

    region = (
        connection_data.get(
            "region"
        )
    )

    if (
        region is not None
        and "region"
        not in merged_config
    ):

        merged_config[
            "region"
        ] = region

    return merged_config


def _inject_db_connection(
    config: dict[str, Any],
    context: dict[str, Any],
    db_connection_node_id: str | None,
) -> dict[str, Any]:

    if db_connection_node_id is None:
        return config

    if config.get("connection_id") is not None:
        return config

    connection_data = (
        (context.get(db_connection_node_id) or {}).get("data") or {}
    )

    connection_id = connection_data.get("connection_id")

    if connection_id is None:
        return config

    merged_config = dict(config)
    merged_config["connection_id"] = connection_id

    return merged_config


@activity.defn(
    name="execute_activity"
)
async def execute_activity(
    payload: dict[str, Any],
) -> dict[str, Any]:

    execution_id = payload[
        "execution_id"
    ]

    node_id = payload[
        "node_id"
    ]

    activity_key = payload[
        "activity_key"
    ]

    context = dict(
        payload.get(
            "context"
        )
        or {}
    )

    # -------------------------------------------------------------
    # Internal execution metadata
    # -------------------------------------------------------------
    #
    # This is not workflow-node data.
    #
    # BrowserSessionManager uses this to make sure that
    # a browser session belongs to this workflow execution.
    #

    context[
        "__execution_id"
    ] = execution_id

    browser_session_id = (
        payload.get(
            "browser_session_id"
        )
    )

    if (
        browser_session_id is not None
        and not _is_non_empty_string(
            browser_session_id
        )
    ):

        browser_session_id = None

    # -------------------------------------------------------------
    # Resolve frontend variables
    # -------------------------------------------------------------

    try:

        input_data = resolve_value(
            payload.get(
                "input_data"
            )
            or {},
            context,
            strict=True,
        )

        config = resolve_value(
            payload.get(
                "config"
            )
            or {},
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
                input_data=_mask_activity_input(
                    activity_key,
                    payload.get(
                        "input_data"
                    )
                    or {},
                ),
                error=err_msg,
                started_at=dt.datetime.now(
                    dt.UTC
                ),
                completed_at=dt.datetime.now(
                    dt.UTC
                ),
            )

            db.add(
                node_execution
            )

            await db.commit()

            await publish_execution_event(
                execution_id,
                {
                    "type": "activity",
                    "node_id": node_id,
                    "activity_key": activity_key,
                    "status": "FAILED",
                    "input_data": node_execution.input_data,
                    "output_data": None,
                    "error": err_msg,
                    "started_at": node_execution.started_at,
                    "completed_at": node_execution.completed_at,
                },
            )

        return {
            "success": False,
            "data": None,
            "metadata": {
                "activity": activity_key,
            },
            "error": err_msg,
        }

    # -------------------------------------------------------------
    # Email connection injection
    # -------------------------------------------------------------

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

    # -------------------------------------------------------------
    # Database connection injection
    # -------------------------------------------------------------

    config = _inject_db_connection(
        config=config,
        context=context,
        db_connection_node_id=payload.get(
            "db_connection_node_id"
        ),
    )

    # -------------------------------------------------------------
    # Browser session injection
    # -------------------------------------------------------------
    #
    # This is the important part.
    #
    # Example:
    #
    # frontend:
    #
    # {
    #     "url": "https://example.com"
    # }
    #
    # browser_session_id:
    #
    # browser_abc123
    #
    # becomes:
    #
    # {
    #     "url": "https://example.com",
    #     "session_id": "browser_abc123"
    # }
    #

    input_data, config = _inject_browser_session(
        activity_key=activity_key,
        input_data=input_data,
        config=config,
        browser_session_id=browser_session_id,
    )

    # -------------------------------------------------------------
    # Persist uploaded files locally to DOWNLOADS_DIR
    # -------------------------------------------------------------
    try:
        from app.services.uploaded_file_processor import (
            has_uploaded_files,
            transform_uploaded_files_locally,
        )

        if has_uploaded_files(input_data):
            input_data = transform_uploaded_files_locally(input_data)
        if has_uploaded_files(config):
            config = transform_uploaded_files_locally(config)
    except Exception as proc_exc:
        logger.warning(
            "[ACTIVITY] error persisting uploaded files locally: %s",
            proc_exc,
        )

    # -------------------------------------------------------------
    # Log activity
    # -------------------------------------------------------------

    logger.info(
        "[ACTIVITY] started",
        activity=activity_key,
        node_id=node_id,
        execution_id=execution_id,
    )

    # -------------------------------------------------------------
    # Save ActivityExecution
    # -------------------------------------------------------------

    logged_input_data = _mask_activity_input(activity_key, input_data)

    async with SessionLocal() as db:

        node_execution = ActivityExecution(
            execution_id=execution_id,
            node_id=node_id,
            activity_key=activity_key,
            status="RUNNING",

            # IMPORTANT:
            # Save the actual runtime input (with secrets masked for http_api_request).
            #
            # Therefore GET execution API will show:
            #
            # {
            #     "url": "...",
            #     "session_id": "browser_abc123"
            # }
            #
            input_data=logged_input_data,

            started_at=dt.datetime.now(
                dt.UTC
            ),
        )

        db.add(
            node_execution
        )

        await db.commit()

        await publish_execution_event(
            execution_id,
            {
                "type": "activity",
                "node_id": node_id,
                "activity_key": activity_key,
                "status": "RUNNING",
                "input_data": logged_input_data,
                "output_data": None,
                "error": None,
                "started_at": node_execution.started_at,
                "completed_at": None,
            },
        )

        # ---------------------------------------------------------
        # Check activity registry
        # ---------------------------------------------------------

        if not is_registered(
            activity_key
        ):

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

        # ---------------------------------------------------------
        # Update ActivityExecution
        # ---------------------------------------------------------

        node_execution.status = (
            "COMPLETED"
            if result.get(
                "success"
            )
            else "FAILED"
        )

        node_execution.output_data = mask_encrypted_values(
            result.get(
                "data"
            )
        )

        node_execution.error = (
            result.get(
                "error"
            )
        )

        node_execution.completed_at = (
            dt.datetime.now(
                dt.UTC
            )
        )

        await db.commit()

        await publish_execution_event(
            execution_id,
            {
                "type": "activity",
                "node_id": node_id,
                "activity_key": activity_key,
                "status": node_execution.status,
                "input_data": logged_input_data,
                "output_data": node_execution.output_data,
                "error": node_execution.error,
                "started_at": node_execution.started_at,
                "completed_at": node_execution.completed_at,
            },
        )

    # -------------------------------------------------------------
    # Activity logs
    # -------------------------------------------------------------

    if result.get(
        "success"
    ):

        logger.info(
            "[ACTIVITY] completed",
            activity=activity_key,
            node_id=node_id,
            execution_id=execution_id,
        )

    else:

        logger.error(
            "[ACTIVITY] failed",
            activity=activity_key,
            node_id=node_id,
            execution_id=execution_id,
            error=result.get(
                "error"
            ),
        )

    return result
