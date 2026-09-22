"""In-process dynamic graph executor."""

from __future__ import annotations

from typing import Any

from app.config import logger
from app.services.graph import (
    EMAIL_ACTIVITY_KEYS,
    S3_ACTIVITY_KEYS,
    compute_execution_order,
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


async def execute_node(
    node: dict[str, Any],
    context: dict[str, Any],
    workflow_json: dict[str, Any],
) -> dict[str, Any]:
    """Execute one workflow node."""

    node_id = node["id"]
    activity_key = node.get("activity_key") or node.get("type")

    data = node.get("data", {}) or {}

    SYSTEM_KEYS = {
        "id", "type", "activity_key", "label", "name", "description",
        "category", "executor_type", "version", "icon", "color",
        "fields", "input", "config", "parameters", "params", "values",
        "form", "properties", "custom_node_fields", "is_configured",
        "position", "positionAbsolute", "width", "height", "selected",
        "dragging", "sourcePosition", "targetPosition",
    }

    extracted_data: dict[str, Any] = {}

    # 1. Direct properties on data (e.g. data["files"], data["output_filename"])
    if isinstance(data, dict):
        for k, v in data.items():
            if k not in SYSTEM_KEYS and v is not None:
                extracted_data[k] = v

    # 2. Intermediate parameter containers
    for container in (
        node.get("parameters"),
        node.get("params"),
        data.get("parameters"),
        data.get("params"),
        data.get("values"),
        data.get("form"),
        data.get("properties"),
    ):
        if isinstance(container, dict):
            for k, v in container.items():
                if v is not None:
                    extracted_data[k] = v

    # 3. Frontend fields (supports both list of field objects and dict)
    fields = data.get("fields") or []
    if isinstance(fields, dict):
        for k, v in fields.items():
            if v is not None:
                extracted_data[str(k)] = v
    elif isinstance(fields, list):
        field_values: dict[str, Any] = {}
        for field in fields:
            if not isinstance(field, dict):
                continue
            val = field.get("value")
            if val is None and "default" in field:
                val = field.get("default")

            keys_to_set = set()
            for attr in ("id", "name", "key", "label"):
                k = field.get(attr)
                if k:
                    k_str = str(k).strip()
                    keys_to_set.add(k_str)
                    norm_k = k_str.lower().replace(" ", "_").replace("-", "_")
                    keys_to_set.add(norm_k)
                    if norm_k in ("input_files", "input_file"):
                        keys_to_set.add("files" if "files" in norm_k else "file")
            for k_to_set in keys_to_set:
                field_values[k_to_set] = val

        extracted_data.update(field_values)

    raw_input = dict(data.get("input") or {})
    if isinstance(node.get("input"), dict):
        raw_input.update(node["input"])

    raw_config = dict(data.get("config") or {})
    if isinstance(node.get("config"), dict):
        raw_config.update(node["config"])

    raw_input = {**extracted_data, **raw_input}
    raw_config = {**extracted_data, **raw_config}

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

    context: dict[str, Any] = {}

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