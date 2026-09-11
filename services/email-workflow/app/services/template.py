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


class VariableResolutionError(KeyError):
    """Raised when a referenced workflow template variable cannot be resolved."""


def resolve_path(
    context: dict[str, Any],
    path: str,
    *,
    strict: bool = True,
) -> Any:
    """Resolve a dotted path against workflow execution context.

    If strict is True, raises VariableResolutionError when a node or property
    in the path cannot be found.
    """

    value: Any = context
    parts = path.split(".")
    traversed: list[str] = []

    for part in parts:
        traversed.append(part)
        if isinstance(value, dict):
            if part not in value:
                if strict:
                    if len(traversed) == 1:
                        available = sorted(list(context.keys()))
                        raise VariableResolutionError(
                            f"Variable reference '{{{{{path}}}}}' failed: "
                            f"Node '{part}' not found in execution context. "
                            f"Available nodes: {available}"
                        )
                    parent_path = ".".join(traversed[:-1])
                    available_keys = sorted(list(value.keys()))
                    raise VariableResolutionError(
                        f"Variable reference '{{{{{path}}}}}' failed: "
                        f"Key '{part}' not found in '{parent_path}'. "
                        f"Available keys: {available_keys}"
                    )
                return None
            value = value[part]
        elif isinstance(value, (list, tuple)):
            try:
                index = int(part)
                value = value[index]
            except (ValueError, IndexError):
                if strict:
                    parent_path = ".".join(traversed[:-1])
                    raise VariableResolutionError(
                        f"Variable reference '{{{{{path}}}}}' failed: "
                        f"Index '{part}' invalid or out of range for '{parent_path}'."
                    )
                return None
        else:
            if not hasattr(value, part):
                if strict:
                    parent_path = ".".join(traversed[:-1])
                    raise VariableResolutionError(
                        f"Variable reference '{{{{{path}}}}}' failed: "
                        f"Attribute '{part}' not found on '{parent_path}'."
                    )
                return None
            value = getattr(value, part)

        if value is None and len(traversed) < len(parts):
            if strict:
                parent_path = ".".join(traversed)
                raise VariableResolutionError(
                    f"Variable reference '{{{{{path}}}}}' failed: '{parent_path}' is null/None."
                )
            return None

    if value is None and strict:
        raise VariableResolutionError(
            f"Variable reference '{{{{{path}}}}}' resolved to null/None."
        )

    return value


def resolve_template(
    template: str,
    context: dict[str, Any],
    *,
    strict: bool = True,
) -> str:
    """Resolve templates embedded inside a larger string."""

    def _replace(
        match: re.Match[str],
    ) -> str:
        resolved = resolve_path(
            context,
            match.group(1),
            strict=strict,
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
    *,
    strict: bool = True,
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
                strict=strict,
            )

        return resolve_template(
            value,
            context,
            strict=strict,
        )

    if isinstance(value, dict):
        return {
            key: resolve_value(
                item,
                context,
                strict=strict,
            )
            for key, item in value.items()
        }

    if isinstance(value, list):
        return [
            resolve_value(
                item,
                context,
                strict=strict,
            )
            for item in value
        ]

    return value