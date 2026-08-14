"""Generic ``{{node_id.data.field}}`` template/variable resolver.

Reusable across every activity type (not just invoice/email) — it simply
walks dotted paths through the workflow execution context.
"""

from __future__ import annotations

import re
from typing import Any

_TEMPLATE_PATTERN = re.compile(r"\{\{\s*([a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)*)\s*\}\}")


def resolve_path(context: dict[str, Any], path: str) -> Any:
    """Resolve a dotted path (e.g. ``invoice_1.data.total_amount``) against *context*."""
    value: Any = context
    for part in path.split("."):
        value = value.get(part) if isinstance(value, dict) else getattr(value, part, None)
        if value is None:
            return None
    return value


def resolve_template(template: str, context: dict[str, Any]) -> str:
    """Replace every ``{{path}}`` placeholder in *template* with its resolved value."""

    def _replace(match: re.Match[str]) -> str:
        resolved = resolve_path(context, match.group(1))
        return "" if resolved is None else str(resolved)

    return _TEMPLATE_PATTERN.sub(_replace, template)


def resolve_value(value: Any, context: dict[str, Any]) -> Any:
    """Recursively resolve templates inside strings/dicts/lists.

    Works for any activity's ``input``/``config`` payload — not invoice- or
    email-specific.
    """
    if isinstance(value, str):
        return resolve_template(value, context)
    if isinstance(value, dict):
        return {key: resolve_value(item, context) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_value(item, context) for item in value]
    return value
