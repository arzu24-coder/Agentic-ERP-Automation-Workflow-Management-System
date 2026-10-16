"""In-process dynamic graph executor."""

from __future__ import annotations

from typing import Any

from app.config import logger
from app.services.graph import (
    DB_ACTIVITY_KEYS,
    EMAIL_ACTIVITY_KEYS,
    S3_ACTIVITY_KEYS,
    compute_execution_order,
    find_db_connection_node,
    find_email_connection_node,
    find_email_receive_node,
    find_s3_connection_node,
)
from app.services.registry import (
    get_activity,
    is_registered,
)
from app.services.template import VariableResolutionError, resolve_value


def _inject_email_connection(
    *,
    node_id: str,
    activity_key: str,
    workflow_json: dict[str, Any],
    config: dict[str, Any],
    context: dict[str, Any],
) -> dict[str, Any]:
    """Inject upstream email connection into an email activity."""

    if activity_key not in EMAIL_ACTIVITY_KEYS:
        return config

    connection_node_id = find_email_connection_node(
        workflow_json,
        node_id,
    )

    if connection_node_id is None:
        return config

    connection_result = context.get(
        connection_node_id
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

    # Backend-owned value.
    # The frontend does not need to send connection_id
    # to email_send/email_receive/etc.
    merged_config["connection_id"] = connection_id

    # Provider is also useful for receive/search activities.
    provider = connection_data.get("provider")

    if provider is not None:
        merged_config["provider"] = provider

    return merged_config


def _inject_email_receive_messages(
    *,
    node_id: str,
    activity_key: str,
    workflow_json: dict[str, Any],
    config: dict[str, Any],
    context: dict[str, Any],
) -> dict[str, Any]:
    """Inject the nearest upstream email_receive node's messages into
    email_reply/email_forward/email_move/email_delete, so the frontend
    never has to bind them explicitly."""

    if activity_key not in (
        "email_reply",
        "email_forward",
        "email_move",
        "email_delete",
    ):
        return config

    if config.get("messages") is not None:
        # Explicitly provided (e.g. legacy workflows) — don't override.
        return config

    receive_node_id = find_email_receive_node(
        workflow_json,
        node_id,
    )

    if receive_node_id is None:
        return config

    receive_result = context.get(
        receive_node_id
    ) or {}

    receive_data = (
        receive_result.get("data") or {}
    )

    messages = receive_data.get("messages")

    if messages is None:
        return config

    merged_config = dict(config)

    # Backend-owned value.
    # The frontend does not need to bind email_receive's output
    # to email_reply's messages field.
    merged_config["messages"] = messages

    return merged_config


def _inject_s3_connection(
    *,
    node_id: str,
    activity_key: str,
    workflow_json: dict[str, Any],
    config: dict[str, Any],
    context: dict[str, Any],
) -> dict[str, Any]:
    """Inject upstream S3 connection into an S3 activity."""

    if activity_key not in S3_ACTIVITY_KEYS:
        return config

    if config.get("connection_id") is not None:
        return config

    connection_node_id = find_s3_connection_node(
        workflow_json,
        node_id,
    )

    if connection_node_id is None:
        return config

    connection_result = context.get(
        connection_node_id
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


def _inject_db_connection(
    *,
    node_id: str,
    activity_key: str,
    workflow_json: dict[str, Any],
    config: dict[str, Any],
    context: dict[str, Any],
) -> dict[str, Any]:
    """Inject upstream db_connection into a database activity."""

    if activity_key not in DB_ACTIVITY_KEYS:
        return config

    if config.get("connection_id") is not None:
        return config

    connection_node_id = find_db_connection_node(
        workflow_json,
        node_id,
    )

    if connection_node_id is None:
        return config

    connection_data = (
        (context.get(connection_node_id) or {}).get("data") or {}
    )

    connection_id = connection_data.get("connection_id")

    if connection_id is None:
        return config

    merged_config = dict(config)
    merged_config["connection_id"] = connection_id

    return merged_config


async def execute_node(
    node: dict[str, Any],
    context: dict[str, Any],
    workflow_json: dict[str, Any],
) -> dict[str, Any]:
    """Execute one workflow node."""

    node_id = node["id"]
    activity_key = node.get("activity_key") or node.get("type")

    data = node.get("data", {}) or {}

    raw_input = dict(data.get("input") or {})
    if isinstance(node.get("input"), dict):
        raw_input.update(node["input"])

    raw_config = dict(data.get("config") or {})
    if isinstance(node.get("config"), dict):
        raw_config.update(node["config"])

    fields = data.get("fields") or []
    if fields:
        field_values: dict[str, Any] = {}
        for field in fields:
            if not isinstance(field, dict):
                continue
            val = field.get("value")
            primary_key = (
                field.get("id")
                or field.get("name")
                or field.get("key")
                or field.get("label")
            )
            if primary_key:
                pk_str = str(primary_key)
                if pk_str in field_values and val not in (None, ""):
                    prev_val = field_values[pk_str]
                    if isinstance(prev_val, list):
                        prev_val.append(val)
                    else:
                        field_values[pk_str] = [prev_val, val]
                else:
                    field_values[pk_str] = val
        raw_input = {**field_values, **raw_input}
        raw_config = {**field_values, **raw_config}

    try:
        input_data = resolve_value(
            raw_input,
            context,
            strict=True,
        )

        config = resolve_value(
            raw_config,
            context,
            strict=True,
        )
    except VariableResolutionError as exc:
        return {
            "success": False,
            "data": None,
            "metadata": {
                "activity": activity_key,
            },
            "error": str(exc),
        }

    config = _inject_email_connection(
        node_id=node_id,
        activity_key=activity_key,
        workflow_json=workflow_json,
        config=config,
        context=context,
    )

    config = _inject_email_receive_messages(
        node_id=node_id,
        activity_key=activity_key,
        workflow_json=workflow_json,
        config=config,
        context=context,
    )

    config = _inject_s3_connection(
        node_id=node_id,
        activity_key=activity_key,
        workflow_json=workflow_json,
        config=config,
        context=context,
    )

    config = _inject_db_connection(
        node_id=node_id,
        activity_key=activity_key,
        workflow_json=workflow_json,
        config=config,
        context=context,
    )

    if not is_registered(activity_key):
        return {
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

    activity = get_activity(activity_key)

    try:
        return await activity.run(
            input_data,
            config,
            context,
        )

    except Exception as exc:
        return {
            "success": False,
            "data": None,
            "metadata": {
                "activity": activity_key,
            },
            "error": str(exc),
        }


async def execute_workflow(
    workflow_json: dict[str, Any],
) -> dict[str, Any]:
    """Run every node in graph execution order."""

    nodes = {
        node["id"]: node
        for node in workflow_json["nodes"]
    }

    order = compute_execution_order(
        workflow_json
    )

    logger.info(
        "workflow execution starting",
        nodes=order,
    )

    from app.services.expression import ExpressionContext
    context = ExpressionContext()
    for n in workflow_json.get("nodes") or []:
        nid = n.get("id")
        if nid:
            nname = (
                n.get("node_name")
                or n.get("name")
                or (n.get("data") or {}).get("node_name")
                or (n.get("data") or {}).get("name")
                or (n.get("data") or {}).get("label")
                or n.get("label")
                or n.get("activity_key")
                or n.get("type")
                or nid
            )
            act_k = str(n.get("activity_key") or n.get("type") or "")
            context.register_node_metadata(str(nid), str(nname), act_k)

    for node_id in order:
        logger.info(
            "executing node",
            node_id=node_id,
        )

        result = await execute_node(
            nodes[node_id],
            context,
            workflow_json,
        )

        node_obj = nodes[node_id]
        act_key = str(node_obj.get("activity_key") or node_obj.get("type") or "")
        node_name = (
            node_obj.get("node_name")
            or node_obj.get("name")
            or (node_obj.get("data") or {}).get("node_name")
            or (node_obj.get("data") or {}).get("name")
            or (node_obj.get("data") or {}).get("label")
            or node_obj.get("label")
            or act_key
            or node_id
        )
        context.register_node(
            node_name=str(node_name),
            activity_type=act_key,
            node_id=node_id,
            data=result,
        )
        context[node_id] = result

        if not result.get("success"):
            logger.error(
                "node failed, halting workflow",
                node_id=node_id,
                error=result.get("error"),
            )
            break

    logger.info(
        "workflow execution finished"
    )

    return context