"""Generic workflow template/variable resolver.

Supports:

- Full-value references:
    {{node_id.data.field}}

  These preserve the original Python type. For example, a referenced
  list remains a list, a referenced dict remains a dict, and None remains None.

- Embedded references:
    "Invoice {{invoice_1.data.invoice_number}} processed"

  These are converted to strings because they are part of a larger
  string value. Embedded None values resolve to an empty string.

- Variables fallback:
    {{user_id}}

  Resolves from context["variables"]["user_id"] if not present as a top-level node.
"""

from __future__ import annotations

import re
from typing import Any


_TEMPLATE_PATTERN = re.compile(
    r"\{\{\s*([a-zA-Z0-9_.\-\[\]]+)\s*\}\}"
)

_FULL_TEMPLATE_PATTERN = re.compile(
    r"^\{\{\s*([a-zA-Z0-9_.\-\[\]]+)\s*\}\}$"
)


class VariableResolutionError(KeyError):
    """Raised when a referenced workflow template variable cannot be resolved."""


def resolve_path(
    context: dict[str, Any],
    path: str,
    *,
    strict: bool = True,
) -> Any:
    """Resolve a dotted path (supporting [index] array syntax) against workflow execution context.

    If strict is True, raises VariableResolutionError when a node or property
    in the path cannot be found, or when traversing further into a null/None value.
    Existing keys with value None are valid and return None.
    """
    if not path or not path.strip():
        if strict:
            raise VariableResolutionError("Variable path cannot be empty.")
        return None

    value: Any = context
    # Normalize array brackets like messages[0].from -> messages.0.from
    normalized_path = re.sub(r"\[(\d+)\]", r".\1", path.strip())
    parts = [p for p in normalized_path.split(".") if p]
    traversed: list[str] = []

    for part in parts:
        traversed.append(part)
        if isinstance(value, dict):
            if part not in value:
                # 1. Check fallback to context["variables"] if looking up top-level variable
                if (
                    len(traversed) == 1
                    and isinstance(value.get("variables"), dict)
                    and part in value["variables"]
                ):
                    value = value["variables"][part]
                # 2. Check fallback by activity_key or prefix if looking up top-level node
                elif len(traversed) == 1:
                    matched_val = None
                    norm_part = part.lower().replace(" ", "_")
                    for k, v in value.items():
                        if k in ("variables", "workflow", "error", "__output") or not isinstance(v, dict):
                            continue
                        act = (v.get("metadata") or {}).get("activity") or v.get("activity_key")
                        if act and str(act).lower() == norm_part:
                            matched_val = v
                            break
                        if k.lower().startswith(norm_part) or norm_part in k.lower():
                            matched_val = v
                            break
                    if matched_val is not None:
                        value = matched_val
                    elif strict:
                        available = sorted(list(context.keys()))
                        raise VariableResolutionError(
                            f"Variable reference '{{{{{path}}}}}' failed: "
                            f"Node '{part}' not found in execution context. "
                            f"Available nodes: {available}"
                        )
                    else:
                        return None
                elif strict:
                    parent_path = ".".join(traversed[:-1])
                    available_keys = sorted(list(value.keys()))
                    raise VariableResolutionError(
                        f"Variable reference '{{{{{path}}}}}' failed: "
                        f"Key '{part}' not found in '{parent_path}'. "
                        f"Available keys: {available_keys}"
                    )
                else:
                    return None
            else:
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
            if part.startswith("_") or not hasattr(value, part):
                if strict:
                    parent_path = ".".join(traversed[:-1])
                    raise VariableResolutionError(
                        f"Variable reference '{{{{{path}}}}}' failed: "
                        f"Attribute '{part}' not found on '{parent_path}'."
                    )
                return None
            value = getattr(value, part)

        # If an intermediate value is None, traversing further into it is invalid
        if value is None and len(traversed) < len(parts):
            if strict:
                parent_path = ".".join(traversed)
                raise VariableResolutionError(
                    f"Variable reference '{{{{{path}}}}}' failed: '{parent_path}' is null/None."
                )
            return None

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
    object's original type (dict, list, int, float, bool, None, etc.).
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