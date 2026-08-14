"""In-process dynamic graph executor.

Mirrors the Temporal ``DynamicWorkflow``'s traversal logic so the same
node-by-node execution can be exercised directly — useful for tests and as
a non-Temporal execution path. Node order always comes from
``compute_execution_order`` (edges), never from array order.
"""

from __future__ import annotations

from typing import Any

from app.config import logger
from app.services.graph import compute_execution_order
from app.services.registry import get_activity, is_registered
from app.services.template import resolve_value


async def execute_node(
    node: dict[str, Any],
    context: dict[str, Any],
) -> dict[str, Any]:
    """Execute a single workflow node, resolving templated input/config from *context*."""
    activity_key = node.get("type")
    data = node.get("data", {}) or {}
    input_data = resolve_value(data.get("input", {}) or {}, context)
    config = resolve_value(data.get("config", {}) or {}, context)

    if not is_registered(activity_key):
        return {
            "success": False,
            "data": None,
            "metadata": {"activity": activity_key},
            "error": f"Unknown activity type '{activity_key}'",
        }

    activity = get_activity(activity_key)
    try:
        return await activity.run(input_data, config, context)
    except Exception as exc:  # activity adapters should not raise, but guard anyway
        return {
            "success": False,
            "data": None,
            "metadata": {"activity": activity_key},
            "error": str(exc),
        }


async def execute_workflow(workflow_json: dict[str, Any]) -> dict[str, Any]:
    """Run every node in *workflow_json* in edge-derived order; stop on first failure."""
    nodes = {n["id"]: n for n in workflow_json["nodes"]}
    order = compute_execution_order(workflow_json)

    logger.info("workflow execution starting", nodes=order)
    context: dict[str, Any] = {}

    for node_id in order:
        logger.info("executing node", node_id=node_id)
        result = context[node_id] = await execute_node(nodes[node_id], context)
        if not result.get("success"):
            logger.error("node failed, halting workflow", node_id=node_id, error=result.get("error"))
            break

    logger.info("workflow execution finished")
    return context
