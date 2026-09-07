"""Generic workflow template/variable resolver.

Supports:

- Full-value references:
    {{node_id.data.field}}

  These preserve the original Python type. For example, a referenced
  list remains a list and a referenced dict remains a dict.

- Embedded references:
    "Invoice {{invoice_1.data.invoice_number}} processed"

  These are converted to strings because they are part of a larger
  string value.
"""

from __future__ import annotations

import re
from typing import Any


_TEMPLATE_PATTERN = re.compile(
    r"\{\{\s*([a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_-]+)*)\s*\}\}"
)

_FULL_TEMPLATE_PATTERN = re.compile(
    r"^\{\{\s*([a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_-]+)*)\s*\}\}$"
)


def resolve_path(
    context: dict[str, Any],
    path: str,
) -> Any:
    """Resolve a dotted path against workflow execution context."""

    value: Any = context

    for part in path.split("."):
        if isinstance(value, dict):
            value = value.get(part)
        elif isinstance(value, (list, tuple)):
            # Numeric segment indexes into a list, e.g.
            # ``search.data.messages.0.message_id``. Negative
            # indices (``...messages.-1...``) are supported too.
            try:
                index = int(part)
            except ValueError:
                return None
            try:
                value = value[index]
            except IndexError:
                return None
        else:
            value = getattr(value, part, None)

        if value is None:
            return None

    return value


def resolve_template(
    template: str,
    context: dict[str, Any],
) -> str:
    """Resolve templates embedded inside a larger string."""

    def _replace(
        match: re.Match[str],
    ) -> str:
        resolved = resolve_path(
            context,
            match.group(1),
        )

        return (
            ""
            if resolved is None
            else str(resolved)
        )

    return _TEMPLATE_PATTERN.sub(
        _replace,
        template,
    )


def resolve_value(
    value: Any,
    context: dict[str, Any],
) -> Any:
    """Recursively resolve workflow template values.

    A string consisting only of one template preserves the resolved
    object's original type.
    """

    if isinstance(value, str):
        full_match = _FULL_TEMPLATE_PATTERN.match(
            value
        )

        if full_match:
            return resolve_path(
                context,
                full_match.group(1),
            )

        return resolve_template(
            value,
            context,
        )

    if isinstance(value, dict):
        return {
            key: resolve_value(
                item,
                context,
            )
            for key, item in value.items()
        }

    if isinstance(value, list):
        return [
            resolve_value(
                item,
                context,
            )
            for item in value
        ]

    return value