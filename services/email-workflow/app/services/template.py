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

import json
import re
from typing import Any


_TEMPLATE_PATTERN = re.compile(
    r"\{\{\s*([a-zA-Z0-9_.\-\[\] '\"]+?)\s*\}\}"
)

_FULL_TEMPLATE_PATTERN = re.compile(
    r"^\{\{\s*([a-zA-Z0-9_.\-\[\] '\"]+?)\s*\}\}$"
)


class VariableResolutionError(KeyError):
    """Raised when a referenced workflow template variable cannot be resolved."""


def resolve_path(
    context: dict[str, Any],
    path: str,
    *,
    strict: bool = True,
) -> Any:
    """Resolve a dotted path (supporting [index] array syntax and 'or' fallbacks) against workflow execution context."""
    if not path or not path.strip():
        if strict:
            raise VariableResolutionError("Variable path cannot be empty.")
        return None

    clean_path = path.strip()

    # Support 'or' fallback expressions like {{node.field or 'default'}} or {{node.a or node.b}}
    if " or " in clean_path:
        sub_paths = [sp.strip() for sp in clean_path.split(" or ") if sp.strip()]
        for sp in sub_paths:
            if (sp.startswith("'") and sp.endswith("'")) or (sp.startswith('"') and sp.endswith('"')):
                return sp[1:-1]
            try:
                val = resolve_path(context, sp, strict=False)
                if val not in (None, "", [], {}):
                    return val
            except Exception:
                pass
        if strict and sub_paths:
            return resolve_path(context, sub_paths[0], strict=True)
        return None

    value: Any = context
    # Normalize array brackets like messages[0].from -> messages.0.from
    normalized_path = re.sub(r"\[(\d+)\]", r".\1", clean_path)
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
                # 2. Check fallback by resolve_node, activity_key or prefix if looking up top-level node
                elif len(traversed) == 1:
                    matched_val = None
                    if hasattr(value, "resolve_node"):
                        try:
                            matched_val = value.resolve_node(part)
                        except Exception:
                            matched_val = None

                    if matched_val is None:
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

                    # 3. Direct top-level shortcuts for email fields (e.g. {{subject}}, {{from}}, {{body}}, {{email}}, {{count}})
                    if matched_val is None:
                        for k, v in reversed(list(value.items())):
                            if k in ("variables", "workflow", "error", "__output") or not isinstance(v, dict):
                                continue
                            v_data = v.get("data")
                            if isinstance(v_data, dict):
                                msgs = v_data.get("messages")
                                act_name = str((v.get("metadata") or {}).get("activity") or v.get("activity_key") or "").lower()
                                if norm_part in ("email", "mail"):
                                    if "email" in act_name or (isinstance(msgs, list) and msgs):
                                        first_msg = msgs[0] if (isinstance(msgs, list) and msgs and isinstance(msgs[0], dict)) else {}
                                        wrapper = {**v_data, **first_msg}
                                        if "body" not in wrapper and "body_text" in wrapper:
                                            wrapper["body"] = wrapper["body_text"]
                                        if "sender" not in wrapper and "from" in wrapper:
                                            wrapper["sender"] = wrapper["from"]
                                        matched_val = wrapper
                                        break
                                if norm_part == "count" and "count" in v_data:
                                    matched_val = v_data["count"]
                                    break
                                if isinstance(msgs, list) and msgs and isinstance(msgs[0], dict):
                                    first_msg = msgs[0]
                                    if norm_part in first_msg:
                                        matched_val = first_msg[norm_part]
                                        break
                                    if norm_part == "sender" and "from" in first_msg:
                                        matched_val = first_msg["from"]
                                        break
                                    if norm_part in ("body", "text"):
                                        matched_val = first_msg.get("body") or first_msg.get("body_text")
                                        break
                                    if norm_part in ("attachment_path", "storage_path", "attachment", "file_path"):
                                        attachments = first_msg.get("attachments") or []
                                        if attachments and isinstance(attachments[0], dict):
                                            matched_val = (
                                                attachments[0].get("storage_path")
                                                or attachments[0].get("dest_path")
                                                or attachments[0].get("file_path")
                                                or attachments[0].get("s3_uri")
                                                or attachments[0].get("object_key")
                                            )
                                        else:
                                            matched_val = ""
                                        break
                                if norm_part in v_data:
                                    matched_val = v_data[norm_part]
                                    break

                    if matched_val is not None:
                        value = matched_val
                    elif strict:
                        available = sorted(list(context.keys()))
                        raise VariableResolutionError(
                            f"Variable reference '{{{{{path}}}}}' failed: "
                            f"Node or field '{part}' not found in execution context. "
                            f"Available nodes: {available}"
                        )
                    else:
                        return None
                else:
                    # Traversal step > 1 (e.g. email_receive.subject or node_3.subject or email.body)
                    found = False
                    norm_part = part.lower().replace(" ", "_")
                    v_data = value.get("data") if isinstance(value.get("data"), dict) else None

                    # Check inside messages of data (e.g. node_3.subject -> messages[0].subject)
                    if v_data and isinstance(v_data.get("messages"), list) and v_data["messages"]:
                        first_msg = v_data["messages"][0]
                        if isinstance(first_msg, dict):
                            if norm_part in first_msg:
                                value = first_msg[norm_part]
                                found = True
                            elif norm_part in ("sender", "sender_email"):
                                raw_from = first_msg.get("sender_email") or first_msg.get("from") or ""
                                _, clean_from = email.utils.parseaddr(raw_from) if "@" in str(raw_from) else ("", raw_from)
                                value = clean_from or raw_from
                                found = True
                            elif norm_part in ("body", "text"):
                                value = first_msg.get("body") or first_msg.get("body_text")
                                found = True
                            elif norm_part in ("attachment_path", "storage_path", "attachment", "file_path"):
                                attachments = first_msg.get("attachments") or []
                                if attachments and isinstance(attachments[0], dict):
                                    value = (
                                        attachments[0].get("storage_path")
                                        or attachments[0].get("dest_path")
                                        or attachments[0].get("file_path")
                                        or attachments[0].get("s3_uri")
                                        or attachments[0].get("object_key")
                                    )
                                else:
                                    value = ""
                                found = True
                            else:
                                full_txt = f"{first_msg.get('subject', '')}\n{first_msg.get('body_text', '') or first_msg.get('body', '')}"
                                pat = rf"(?:{norm_part}|{norm_part.replace('_', ' ')}|{norm_part.replace('_', '')})\s*[:=-]\s*([^\r\n,;]+)"
                                m = re.search(pat, full_txt, re.IGNORECASE)
                                if m:
                                    value = m.group(1).strip()
                                    found = True

                    # Check directly in target dict (v_data or value itself)
                    target_dict = v_data if (v_data and isinstance(v_data, dict)) else (value if isinstance(value, dict) else None)
                    if not found and target_dict:
                        if norm_part in target_dict:
                            value = target_dict[norm_part]
                            found = True
                        else:
                            clean_lookup = norm_part.replace("-", "_")
                            # 1. Case-insensitive and space/dash normalization
                            for k, v in target_dict.items():
                                if str(k).lower().replace(" ", "_").replace("-", "_") == clean_lookup:
                                    value = v
                                    found = True
                                    break
                            # 2. Check inside any nested dictionary (e.g. customer_mapping -> customer_id)
                            if not found:
                                for k, v in target_dict.items():
                                    if isinstance(v, dict):
                                        for sub_k, sub_v in v.items():
                                            if str(sub_k).lower().replace(" ", "_").replace("-", "_") == clean_lookup:
                                                value = sub_v
                                                found = True
                                                break
                                        if found:
                                            break
                            # 3. _code <-> _id equivalence & common business aliases
                            if not found:
                                alt_lookups: list[str] = []
                                if clean_lookup.endswith("_code"):
                                    alt_lookups.extend([clean_lookup[:-5] + "_id", clean_lookup[:-5]])
                                elif clean_lookup.endswith("_id"):
                                    alt_lookups.extend([clean_lookup[:-3] + "_code", clean_lookup[:-3]])
                                else:
                                    alt_lookups.extend([clean_lookup + "_code", clean_lookup + "_id"])

                                if clean_lookup in ("customer_code", "customer_id", "sold_to_party", "sold_to"):
                                    alt_lookups.extend(["sold_to_party", "customer_name"])
                                elif clean_lookup in ("ship_to_party", "ship_to"):
                                    alt_lookups.extend(["ship_to_party", "sold_to_party"])
                                elif clean_lookup in ("plant_code", "plant"):
                                    alt_lookups.extend(["plant_code", "plant"])
                                elif clean_lookup in ("po_number", "purchase_order", "po"):
                                    alt_lookups.extend(["purchase_order", "po_number"])
                                elif clean_lookup in ("items", "line_items", "sap_items", "order_items"):
                                    alt_lookups.extend(["sap_items", "order_items", "items", "line_items"])
                                elif clean_lookup in ("storage_path", "attachment_path", "file_path"):
                                    alt_lookups.extend(["dest_path", "file_path", "path", "s3_uri", "object_key"])

                                for alt in alt_lookups:
                                    for k, v in target_dict.items():
                                        if str(k).lower().replace(" ", "_").replace("-", "_") == alt:
                                            value = v
                                            found = True
                                            break
                                    if not found:
                                        for k, v in target_dict.items():
                                            if isinstance(v, dict):
                                                for sub_k, sub_v in v.items():
                                                    if str(sub_k).lower().replace(" ", "_").replace("-", "_") == alt:
                                                        value = sub_v
                                                        found = True
                                                        break
                                                if found:
                                                    break
                                    if found:
                                        break

                    # Check if value itself has body_text when searching for body
                    if not found and norm_part in ("body", "text") and ("body_text" in value or "body" in value):
                        value = value.get("body") or value.get("body_text")
                        found = True
                    elif not found and norm_part == "sender" and "from" in value:
                        value = value["from"]
                        found = True

                    if not found:
                        if strict:
                            parent_path = ".".join(traversed[:-1])
                            available_keys = sorted(list(value.keys()))
                            raise VariableResolutionError(
                                f"Variable reference '{{{{{path}}}}}' failed: "
                                f"Key '{part}' not found in '{parent_path}'. "
                                f"Available keys: {available_keys}"
                            )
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
        elif hasattr(value, "get_field"):
            try:
                value = value.get_field(part)
            except Exception as exc:
                if strict:
                    parent_path = ".".join(traversed[:-1])
                    raise VariableResolutionError(
                        f"Variable reference '{{{{{path}}}}}' failed: "
                        f"Field '{part}' not found on '{parent_path}'."
                    ) from exc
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

    # Normalize quoted json array/dict templates like `": "{{node.items}}"` -> `": {{node.items}}"`
    clean_template = re.sub(
        r':\s*"(\{\{\s*[a-zA-Z0-9_.\-\[\] \'\"]+?\s*\}\})"',
        r': \1',
        template,
    )

    def _replace(
        match: re.Match[str],
    ) -> str:
        resolved = resolve_path(
            context,
            match.group(1),
            strict=strict,
        )

        if resolved is None:
            return ""
        if isinstance(resolved, (dict, list)):
            return json.dumps(resolved)
        return str(resolved)

    return _TEMPLATE_PATTERN.sub(
        _replace,
        clean_template,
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