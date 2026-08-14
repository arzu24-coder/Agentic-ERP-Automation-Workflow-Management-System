"""Generic, activity-agnostic workflow graph utilities.

Execution order is always derived from **edges** — never from the ``nodes``
array order (React Flow node order is not execution order). Kept dependency
free (no registry/DB imports) so it is safe to import from inside a Temporal
workflow sandbox.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any


class WorkflowValidationError(ValueError):
    """Raised when a ``workflow_json`` graph fails structural validation."""


def _build_adjacency(
    node_ids: list[str], edges: list[dict[str, Any]]
) -> tuple[dict[str, list[str]], dict[str, int]]:
    id_set = set(node_ids)
    outgoing: dict[str, list[str]] = defaultdict(list)
    incoming: dict[str, int] = {nid: 0 for nid in node_ids}

    for edge in edges:
        source, target = edge.get("source"), edge.get("target")
        if source not in id_set:
            raise WorkflowValidationError(f"Edge references unknown source node '{source}'")
        if target not in id_set:
            raise WorkflowValidationError(f"Edge references unknown target node '{target}'")
        outgoing[source].append(target)
        incoming[target] += 1

    return outgoing, incoming


def compute_execution_order(workflow_json: dict[str, Any]) -> list[str]:
    """Return node ids in execution order, derived strictly from edges.

    For this POC the graph must be a single linear chain (no branching, no
    cycles) — later activity types (if/loop/parallel) can extend this.
    """
    nodes = workflow_json.get("nodes") or []
    edges = workflow_json.get("edges") or []
    node_ids = [n.get("id") for n in nodes]

    if not node_ids:
        raise WorkflowValidationError("Workflow has no nodes")

    outgoing, incoming = _build_adjacency(node_ids, edges)

    start_nodes = [nid for nid in node_ids if incoming[nid] == 0]
    if not start_nodes:
        raise WorkflowValidationError("Workflow graph has no start node (a cycle may exist)")
    if len(start_nodes) > 1:
        raise WorkflowValidationError(
            "Workflow graph has multiple start nodes; only a single linear chain is supported"
        )

    order: list[str] = []
    visited: set[str] = set()
    current: str | None = start_nodes[0]

    while current is not None:
        if current in visited:
            raise WorkflowValidationError(f"Cycle detected at node '{current}'")
        visited.add(current)
        order.append(current)

        next_nodes = outgoing.get(current, [])
        if len(next_nodes) > 1:
            raise WorkflowValidationError(
                f"Node '{current}' has multiple outgoing edges; branching is not supported yet"
            )
        current = next_nodes[0] if next_nodes else None

    if len(order) != len(node_ids):
        unreachable = sorted(set(node_ids) - visited)
        raise WorkflowValidationError(f"Unreachable node(s) in workflow graph: {unreachable}")

    return order


def validate_workflow_definition(workflow_json: dict[str, Any], known_types: set[str]) -> list[str]:
    """Validate structure + node types against the Activity Registry.

    Returns the linear execution order on success; raises
    ``WorkflowValidationError`` otherwise.
    """
    if not isinstance(workflow_json, dict):
        raise WorkflowValidationError("workflow_json must be an object")

    nodes = workflow_json.get("nodes")
    if not nodes or not isinstance(nodes, list):
        raise WorkflowValidationError("Workflow must contain a non-empty 'nodes' array")

    edges = workflow_json.get("edges")
    if edges is None:
        raise WorkflowValidationError(
            "Workflow must contain an 'edges' array (may be empty only for a single node)"
        )
    if not isinstance(edges, list):
        raise WorkflowValidationError("'edges' must be an array")

    seen_ids: set[str] = set()
    for node in nodes:
        node_id = node.get("id")
        if not node_id:
            raise WorkflowValidationError("Every node must have an 'id'")
        if node_id in seen_ids:
            raise WorkflowValidationError(f"Duplicate node id '{node_id}'")
        seen_ids.add(node_id)

        node_type = node.get("type")
        if not node_type:
            raise WorkflowValidationError(f"Node '{node_id}' is missing a 'type'")
        if node_type not in known_types:
            raise WorkflowValidationError(
                f"Node '{node_id}' has unknown activity type '{node_type}'. "
                f"Registered types: {sorted(known_types)}"
            )

    if len(nodes) > 1 and not edges:
        raise WorkflowValidationError("Workflow has multiple nodes but no edges connecting them")

    return compute_execution_order(workflow_json)
