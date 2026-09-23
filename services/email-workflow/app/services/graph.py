"""Generic workflow graph utilities."""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Any


class WorkflowValidationError(ValueError):
    """Raised when workflow_json fails validation."""


EMAIL_CONNECTION_ACTIVITY_KEY = "email_connection"
EMAIL_RECEIVE_ACTIVITY_KEY = "email_receive"

EMAIL_ACTIVITY_KEYS = {
    "email_send",
    "email_receive",
    "outlook_email_send",
    "outlook_email_receive",

    # Add future email activities here.
    "email_search",
    "email_reply",
    "email_forward",
    "email_move",
    "email_delete",
    "email_draft",
    "email_mark_read",
}

S3_CONNECTION_ACTIVITY_KEY = "s3_connection"

S3_ACTIVITY_KEYS = {
    "s3_upload",
    "s3_download",
    "s3_list_objects",
    "s3_delete_object",
    "s3_create_presigned_url",
    "s3_presigned_url",
    "s3_get_object",
    "s3_copy_object",
}


def _build_adjacency(
    node_ids: list[str],
    edges: list[dict[str, Any]],
) -> tuple[
    dict[str, list[str]],
    dict[str, list[str]],
    dict[str, int],
]:
    """Build outgoing, incoming and indegree maps."""

    id_set = set(node_ids)

    outgoing: dict[str, list[str]] = defaultdict(list)
    incoming_nodes: dict[str, list[str]] = defaultdict(list)
    indegree: dict[str, int] = {
        node_id: 0
        for node_id in node_ids
    }

    for edge in edges:
        source = edge.get("source")
        target = edge.get("target")

        if source not in id_set:
            raise WorkflowValidationError(
                f"Edge references unknown source node "
                f"'{source}'"
            )

        if target not in id_set:
            raise WorkflowValidationError(
                f"Edge references unknown target node "
                f"'{target}'"
            )

        outgoing[source].append(target)
        incoming_nodes[target].append(source)
        indegree[target] += 1

    return outgoing, incoming_nodes, indegree


def compute_execution_order(
    workflow_json: dict[str, Any],
) -> list[str]:
    """Return a topological execution order.

    Supports:

        A → B → C

    and branching:

          ┌→ B
        A ├→ C
          └→ D

    All dependencies are executed before dependent nodes.
    """

    nodes = workflow_json.get("nodes") or []
    edges = workflow_json.get("edges") or []

    node_ids = [
        node.get("id")
        for node in nodes
    ]

    if not node_ids:
        raise WorkflowValidationError(
            "Workflow has no nodes"
        )

    if len(set(node_ids)) != len(node_ids):
        raise WorkflowValidationError(
            "Workflow contains duplicate node ids"
        )

    outgoing, _, indegree = _build_adjacency(
        node_ids,
        edges,
    )

    queue = deque(
        node_id
        for node_id in node_ids
        if indegree[node_id] == 0
    )

    if not queue:
        raise WorkflowValidationError(
            "Workflow graph has no start node "
            "(a cycle may exist)"
        )

    order: list[str] = []

    while queue:
        node_id = queue.popleft()

        order.append(node_id)

        for target in outgoing.get(node_id, []):
            indegree[target] -= 1

            if indegree[target] == 0:
                queue.append(target)

    if len(order) != len(node_ids):
        raise WorkflowValidationError(
            "Workflow graph contains a cycle"
        )

    return order


def get_incoming_nodes(
    workflow_json: dict[str, Any],
) -> dict[str, list[str]]:
    """Return direct upstream nodes for every node."""

    nodes = workflow_json.get("nodes") or []
    edges = workflow_json.get("edges") or []

    node_ids = [
        node["id"]
        for node in nodes
    ]

    _, incoming_nodes, _ = _build_adjacency(
        node_ids,
        edges,
    )

    return {
        node_id: incoming_nodes.get(node_id, [])
        for node_id in node_ids
    }


def find_email_connection_node(
    workflow_json: dict[str, Any],
    target_node_id: str,
) -> str | None:
    """Find the nearest upstream email_connection node.

    Example:

        email_connection
                |
             search
                |
             delete

    Both search and delete resolve to the same
    email_connection node.

    If multiple nearest email connections are found at the
    same distance, validation fails because the connection
    would be ambiguous.
    """

    nodes = workflow_json.get("nodes") or []

    node_map = {
        node["id"]: node
        for node in nodes
    }

    if target_node_id not in node_map:
        raise WorkflowValidationError(
            f"Unknown node '{target_node_id}'"
        )

    incoming = get_incoming_nodes(workflow_json)

    queue = deque(
        (parent_id, 1)
        for parent_id in incoming.get(
            target_node_id,
            [],
        )
    )

    visited: set[str] = set()

    current_distance: int | None = None
    matches: list[str] = []

    while queue:
        node_id, distance = queue.popleft()

        if node_id in visited:
            continue

        visited.add(node_id)

        if (
            current_distance is not None
            and distance > current_distance
            and matches
        ):
            break

        node = node_map[node_id]

        if (
            node.get("type")
            == EMAIL_CONNECTION_ACTIVITY_KEY
        ):
            current_distance = distance
            matches.append(node_id)
            continue

        for parent_id in incoming.get(node_id, []):
            queue.append(
                (parent_id, distance + 1)
            )

    if len(matches) > 1:
        raise WorkflowValidationError(
            f"Email activity '{target_node_id}' has "
            f"multiple possible email_connection nodes: "
            f"{sorted(matches)}"
        )

    return matches[0] if matches else None


def find_email_receive_node(
    workflow_json: dict[str, Any],
    target_node_id: str,
) -> str | None:
    """Find the nearest upstream email_receive node.

    Mirrors ``find_email_connection_node``: used to auto-inject the
    messages an ``email_receive`` node found into a downstream
    ``email_reply`` node, without the frontend needing to bind them
    explicitly.

    If multiple nearest email_receive nodes are found at the same
    distance, validation fails because the source would be ambiguous.
    """

    nodes = workflow_json.get("nodes") or []

    node_map = {
        node["id"]: node
        for node in nodes
    }

    if target_node_id not in node_map:
        raise WorkflowValidationError(
            f"Unknown node '{target_node_id}'"
        )

    incoming = get_incoming_nodes(workflow_json)

    queue = deque(
        (parent_id, 1)
        for parent_id in incoming.get(
            target_node_id,
            [],
        )
    )

    visited: set[str] = set()

    current_distance: int | None = None
    matches: list[str] = []

    while queue:
        node_id, distance = queue.popleft()

        if node_id in visited:
            continue

        visited.add(node_id)

        if (
            current_distance is not None
            and distance > current_distance
            and matches
        ):
            break

        node = node_map[node_id]

        if (
            node.get("type")
            == EMAIL_RECEIVE_ACTIVITY_KEY
        ):
            current_distance = distance
            matches.append(node_id)
            continue

        for parent_id in incoming.get(node_id, []):
            queue.append(
                (parent_id, distance + 1)
            )

    if len(matches) > 1:
        raise WorkflowValidationError(
            f"Email activity '{target_node_id}' has "
            f"multiple possible email_receive nodes: "
            f"{sorted(matches)}"
        )

    return matches[0] if matches else None


def validate_email_connection_dependencies(
    workflow_json: dict[str, Any],
) -> None:
    """Ensure every email activity has an upstream email connection when connections are used."""

    nodes = workflow_json.get("nodes") or []

    has_email_connection = any(
        node.get("type") == EMAIL_CONNECTION_ACTIVITY_KEY
        for node in nodes
    )
    if not has_email_connection:
        return

    for node in nodes:
        node_id = node["id"]
        node_type = node.get("type")

        if node_type not in EMAIL_ACTIVITY_KEYS:
            continue

        connection_node_id = (
            find_email_connection_node(
                workflow_json,
                node_id,
            )
        )

        if connection_node_id is None:
            raise WorkflowValidationError(
                f"Email activity '{node_id}' "
                f"({node_type}) requires an upstream "
                f"'email_connection' node"
            )


def find_s3_connection_node(
    workflow_json: dict[str, Any],
    target_node_id: str,
) -> str | None:
    """Find the nearest upstream s3_connection node."""
    nodes = workflow_json.get("nodes") or []
    node_map = {node["id"]: node for node in nodes}

    if target_node_id not in node_map:
        raise WorkflowValidationError(f"Unknown node '{target_node_id}'")

    incoming = get_incoming_nodes(workflow_json)
    queue = deque((parent_id, 1) for parent_id in incoming.get(target_node_id, []))
    visited: set[str] = set()
    current_distance: int | None = None
    matches: list[str] = []

    while queue:
        node_id, distance = queue.popleft()
        if node_id in visited:
            continue
        visited.add(node_id)

        if current_distance is not None and distance > current_distance and matches:
            break

        node = node_map[node_id]
        if node.get("type") == S3_CONNECTION_ACTIVITY_KEY:
            current_distance = distance
            matches.append(node_id)
            continue

        for parent_id in incoming.get(node_id, []):
            queue.append((parent_id, distance + 1))

    if len(matches) > 1:
        raise WorkflowValidationError(
            f"S3 activity '{target_node_id}' has multiple possible s3_connection nodes: {sorted(matches)}"
        )

    return matches[0] if matches else None


def validate_s3_connection_dependencies(
    workflow_json: dict[str, Any],
) -> None:
    """Ensure every S3 activity has an upstream s3_connection node or an explicit connection_id."""
    nodes = workflow_json.get("nodes") or []

    for node in nodes:
        node_id = node["id"]
        node_type = node.get("type")

        if node_type not in S3_ACTIVITY_KEYS:
            continue

        data = node.get("data") or {}
        has_explicit_conn = (
            (data.get("config") or {}).get("connection_id") is not None
            or (data.get("input") or {}).get("connection_id") is not None
        )
        if has_explicit_conn:
            continue

        connection_node_id = find_s3_connection_node(
            workflow_json,
            node_id,
        )

        if connection_node_id is None:
            raise WorkflowValidationError(
                f"S3 activity '{node_id}' ({node_type}) requires an upstream 's3_connection' node"
            )


def validate_workflow_definition(
    workflow_json: dict[str, Any],
    known_types: set[str],
) -> list[str]:
    """Validate workflow structure and activity types."""

    if not isinstance(workflow_json, dict):
        raise WorkflowValidationError(
            "workflow_json must be an object"
        )

    nodes = workflow_json.get("nodes")

    if not nodes or not isinstance(nodes, list):
        raise WorkflowValidationError(
            "Workflow must contain a non-empty "
            "'nodes' array"
        )

    edges = workflow_json.get("edges")

    if edges is None:
        raise WorkflowValidationError(
            "Workflow must contain an 'edges' array"
        )

    if not isinstance(edges, list):
        raise WorkflowValidationError(
            "'edges' must be an array"
        )

    seen_ids: set[str] = set()

    for node in nodes:
        node_id = node.get("id")

        if not node_id:
            raise WorkflowValidationError(
                "Every node must have an 'id'"
            )

        if node_id in seen_ids:
            raise WorkflowValidationError(
                f"Duplicate node id '{node_id}'"
            )

        seen_ids.add(node_id)

        node_type = node.get("type")

        if not node_type:
            raise WorkflowValidationError(
                f"Node '{node_id}' is missing a 'type'"
            )

        if node_type not in known_types:
            raise WorkflowValidationError(
                f"Node '{node_id}' has unknown "
                f"activity type '{node_type}'. "
                f"Registered types: "
                f"{sorted(known_types)}"
            )

    if len(nodes) > 1 and not edges:
        raise WorkflowValidationError(
            "Workflow has multiple nodes but no edges"
        )

    order = compute_execution_order(
        workflow_json
    )

    validate_email_connection_dependencies(
        workflow_json
    )

    validate_s3_connection_dependencies(
        workflow_json
    )

    return order