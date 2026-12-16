"""Generic workflow graph utilities."""

from __future__ import annotations

from collections import defaultdict, deque
import logging
from typing import Any

logger = logging.getLogger(__name__)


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

DB_CONNECTION_ACTIVITY_KEY = "db_connection"

DB_ACTIVITY_KEYS = {
    "db_query",
    "db_execute",
    "db_insert_rows",
    "db_update_rows",
    "db_delete_rows",
}

# db_* nodes whose ``query`` is raw SQL: {{templates}} are not allowed there
# because they would be pasted into the SQL text (use ``params`` instead).
DB_RAW_SQL_ACTIVITY_KEYS = {
    "db_query",
    "db_execute",
}

CONTROL_FLOW_TYPES: set[str] = {
    "start",
    "end",
    "if",
    "else",
    "else_if",
    "elif",
    "switch",
    "for_each",
    "foreach",
    "for_each_row",
    "while",
    "do_while",
    "repeat",
    "break",
    "continue",
    "sequence",
    "parallel",
    "delay",
    "timeout",
    "try",
    "catch",
    "finally",
    "throw",
    "rethrow",
    "log_message",
    "log",
    "comment",
    "invoke_workflow",
}

LOOP_ACTIVITY_KEYS: set[str] = {
    "for_each",
    "foreach",
    "for_each_row",
    "while",
    "do_while",
    "repeat",
}

BRANCH_ACTIVITY_KEYS: set[str] = {
    "if",
    "else",
    "else_if",
    "elif",
    "switch",
    "parallel",
    "try",
    "catch",
    "finally",
}


def is_control_flow_node(activity_key: str | None) -> bool:
    """Return True if activity_key is an engine-level control flow construct."""
    if not activity_key:
        return False
    return str(activity_key).lower().strip() in CONTROL_FLOW_TYPES


def get_outgoing_edges(
    workflow_json: dict[str, Any],
    source_node_id: str,
    *,
    handle: str | None = None,
) -> list[dict[str, Any]]:
    """Return all outgoing edges from source_node_id, optionally filtered by sourceHandle."""
    edges = workflow_json.get("edges") or []
    results: list[dict[str, Any]] = []
    for edge in edges:
        if edge.get("source") != source_node_id:
            continue
        if handle is not None:
            data = edge.get("data") if isinstance(edge.get("data"), dict) else {}
            handles = [
                edge.get("sourceHandle"),
                edge.get("source_handle"),
                edge.get("handle"),
                edge.get("label"),
                data.get("sourceHandle"),
                data.get("source_handle"),
                data.get("handle"),
                data.get("label"),
            ]
            handle_strs = [str(h).strip().lower() for h in handles if h is not None and str(h).strip()]
            target_h = handle.strip().lower()
            if target_h not in handle_strs:
                continue
        results.append(edge)
    return results


def find_start_node_id(workflow_json: dict[str, Any]) -> str | None:
    """Find the start node ID (explicit Start node, or first node with in-degree 0)."""
    nodes = workflow_json.get("nodes") or []
    if not nodes:
        return None

    # Check for explicit start node
    for node in nodes:
        if resolve_node_activity_key(node) == "start":
            return node.get("id")

    # Fallback to node with in-degree 0
    edges = workflow_json.get("edges") or []
    node_ids = [n.get("id") for n in nodes if n.get("id")]
    if not node_ids:
        return None
    try:
        _, _, indegree = _build_adjacency(node_ids, edges)
        zero_in = [nid for nid in node_ids if indegree.get(nid, 0) == 0]
        if zero_in:
            return zero_in[0]
    except Exception:
        pass

    return node_ids[0]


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

        # Gracefully skip orphaned edges left by deleted nodes on frontend UI canvas
        if source not in id_set or target not in id_set:
            logger.warning(
                "Skipping orphaned edge referencing unknown node: source=%s, target=%s",
                source,
                target,
            )
            continue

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
            resolve_node_activity_key(node)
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
            resolve_node_activity_key(node)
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
        resolve_node_activity_key(node) == EMAIL_CONNECTION_ACTIVITY_KEY
        for node in nodes
    )
    if not has_email_connection:
        return

    for node in nodes:
        node_id = node["id"]
        node_type = resolve_node_activity_key(node)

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
        node_act = resolve_node_activity_key(node)

        if node_act == S3_CONNECTION_ACTIVITY_KEY or node_act == "s3connection":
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
        node_type = resolve_node_activity_key(node)

        if node_type not in S3_ACTIVITY_KEYS:
            continue

        has_explicit_conn = any(
            value not in (None, "")
            for value in _node_param_values(node, "connection_id")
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


GENERIC_NODE_TYPES: set[str] = {"activity"}


def resolve_node_activity_key(node: dict[str, Any] | None) -> str:
    """Resolve the canonical activity_key / control-flow type for a workflow node.

    Preserves direct ``node["type"]`` values for existing workflows, and falls
    back to ``activity_key`` / ``activityKey`` / ``data.activity_key`` /
    ``data.activityKey`` / ``data.type`` when React Flow sends a generic
    wrapper type such as ``"activity"``.
    """
    if not isinstance(node, dict):
        return ""

    data = node.get("data") if isinstance(node.get("data"), dict) else {}
    top_type = str(node.get("type") or "").strip()
    top_type_norm = top_type.lower()

    if top_type_norm and top_type_norm not in GENERIC_NODE_TYPES:
        return top_type_norm

    for candidate in (
        node.get("activity_key"),
        node.get("activityKey"),
        data.get("activity_key"),
        data.get("activityKey"),
        data.get("type"),
        top_type,
    ):
        if candidate is not None and str(candidate).strip():
            return str(candidate).strip().lower()

    return ""


def _node_activity_key(node: dict[str, Any]) -> str:
    return resolve_node_activity_key(node)


def _node_param_values(node: dict[str, Any], name: str) -> list[Any]:
    """Collect every value the node supplies for *name* (input/config/fields)."""
    data = node.get("data") or {}
    values: list[Any] = []
    for source in (
        data.get("input"),
        data.get("config"),
        node.get("input"),
        node.get("config"),
    ):
        if isinstance(source, dict) and name in source:
            values.append(source[name])
    if name in data:
        values.append(data[name])
    for field in data.get("fields") or []:
        if not isinstance(field, dict):
            continue
        key = field.get("id") or field.get("name") or field.get("key") or field.get("label")
        if key == name:
            values.append(field.get("value"))
    return values


def find_db_connection_node(
    workflow_json: dict[str, Any],
    target_node_id: str,
) -> str | None:
    """Find the nearest upstream db_connection node."""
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

        if _node_activity_key(node_map[node_id]) == DB_CONNECTION_ACTIVITY_KEY:
            current_distance = distance
            matches.append(node_id)
            continue

        for parent_id in incoming.get(node_id, []):
            queue.append((parent_id, distance + 1))

    if len(matches) > 1:
        raise WorkflowValidationError(
            f"Database activity '{target_node_id}' has multiple possible "
            f"db_connection nodes: {sorted(matches)}"
        )

    return matches[0] if matches else None


def validate_db_connection_dependencies(
    workflow_json: dict[str, Any],
) -> None:
    """Validate db_* nodes: a connection must be available and raw SQL
    must not contain {{templates}} (values belong in ``params``)."""
    nodes = workflow_json.get("nodes") or []

    for node in nodes:
        node_id = node["id"]
        node_type = _node_activity_key(node)

        if node_type not in DB_ACTIVITY_KEYS:
            continue

        if node_type in DB_RAW_SQL_ACTIVITY_KEYS:
            for query in _node_param_values(node, "query"):
                if isinstance(query, str) and "{{" in query:
                    raise WorkflowValidationError(
                        f"Database activity '{node_id}' ({node_type}): '{{{{...}}}}' "
                        "is not allowed inside 'query'. Use ':name' in the query "
                        "and pass the value in 'params', e.g. "
                        "params: {\"name\": \"{{node.data.value}}\"}"
                    )

        has_explicit_conn = any(
            value not in (None, "")
            for value in _node_param_values(node, "connection_id")
        )
        if has_explicit_conn:
            continue

        if find_db_connection_node(workflow_json, node_id) is None:
            raise WorkflowValidationError(
                f"Database activity '{node_id}' ({node_type}) requires an "
                "upstream 'db_connection' node"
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

    # Automatically clean up any dangling edges left by deleted nodes in frontend canvas
    valid_node_ids = {n.get("id") for n in nodes if isinstance(n, dict) and n.get("id")}
    workflow_json["edges"] = [
        e for e in edges
        if isinstance(e, dict) and e.get("source") in valid_node_ids and e.get("target") in valid_node_ids
    ]
    edges = workflow_json["edges"]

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

        node_type = resolve_node_activity_key(node)

        if not node_type:
            raise WorkflowValidationError(
                f"Node '{node_id}' is missing a 'type'"
            )

        if node_type not in known_types and node_type not in CONTROL_FLOW_TYPES:
            raise WorkflowValidationError(
                f"Node '{node_id}' has unknown "
                f"activity type '{node_type}'. "
                f"Registered types: "
                f"{sorted(known_types | CONTROL_FLOW_TYPES)}"
            )

    if len(nodes) > 1 and not edges:
        raise WorkflowValidationError(
            "Workflow has multiple nodes but no edges"
        )

    has_loop_nodes = any(
        resolve_node_activity_key(node) in LOOP_ACTIVITY_KEYS
        for node in nodes
    )

    try:
        order = compute_execution_order(workflow_json)
    except WorkflowValidationError as exc:
        if has_loop_nodes and "cycle" in str(exc).lower():
            node_ids = [n["id"] for n in nodes]
            _build_adjacency(node_ids, edges)
            order = [n["id"] for n in nodes]
        else:
            raise

    validate_email_connection_dependencies(
        workflow_json
    )

    validate_s3_connection_dependencies(
        workflow_json
    )

    validate_db_connection_dependencies(
        workflow_json
    )

    return order