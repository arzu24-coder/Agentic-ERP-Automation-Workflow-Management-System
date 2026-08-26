"""In-process dynamic graph executor."""

from __future__ import annotations

from typing import Any

from app.config import logger
from app.services.graph import (
    EMAIL_ACTIVITY_KEYS,
    compute_execution_order,
    find_email_connection_node,
)
from app.services.registry import (
    get_activity,
    is_registered,
)
from app.services.template import resolve_value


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


async def execute_node(
    node: dict[str, Any],
    context: dict[str, Any],
    workflow_json: dict[str, Any],
) -> dict[str, Any]:
    """Execute one workflow node."""

    node_id = node["id"]
    activity_key = node.get("type")

    data = node.get("data", {}) or {}

    input_data = resolve_value(
        data.get("input", {}) or {},
        context,
    )

    config = resolve_value(
        data.get("config", {}) or {},
        context,
    )

    config = _inject_email_connection(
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