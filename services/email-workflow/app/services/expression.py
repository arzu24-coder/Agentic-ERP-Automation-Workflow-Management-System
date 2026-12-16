"""Safe expression and condition evaluator for workflow control flow and activities.

Provides a single common platform-level ExpressionEngine for the entire workflow system:
- Resolves nodes via `node_name` and `activity_type`.
- Supports internal generated `node_id` for 100% backward compatibility.
- Evaluates expressions safely using Python's `ast` module WITHOUT unrestricted `eval()` or `exec()`.
- Unifies condition evaluation so all control-flow activities (If, Else If, While, Do While, Repeat, Switch)
  share the exact same evaluation infrastructure.
"""

from __future__ import annotations

import ast
import email.utils
import json
import operator
import re
from typing import Any

from app.services.template import (
    VariableResolutionError,
    _FULL_TEMPLATE_PATTERN,
    _TEMPLATE_PATTERN,
    resolve_path,
)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class ExpressionError(ValueError):
    """Base exception for all expression errors."""


class ExpressionEvaluationError(ExpressionError):
    """Raised when an expression cannot be evaluated or is unsafe."""


class ExpressionSyntaxError(ExpressionError):
    """Raised when expression syntax is invalid."""


class NodeNotFoundError(ExpressionError):
    """Raised when a referenced node cannot be found in the workflow context."""

    def __init__(self, node_ref: str, available_nodes: list[str] | None = None) -> None:
        self.node_ref = node_ref
        self.available_nodes = available_nodes or []
        avail_str = "\n".join(self.available_nodes) if self.available_nodes else "(none)"
        msg = (
            f"Unable to resolve expression:\n"
            f"Node '{node_ref}' was not found in the workflow context.\n"
            f"Available nodes:\n{avail_str}"
        )
        super().__init__(msg)


class FieldNotFoundError(ExpressionError):
    """Raised when a referenced field is missing from a resolved node."""

    def __init__(self, field_name: str, node_name: str, available_fields: list[str] | None = None) -> None:
        self.field_name = field_name
        self.node_name = node_name
        self.available_fields = available_fields or []
        avail_str = "\n".join(self.available_fields) if self.available_fields else "(none)"
        msg = (
            f"Field '{field_name}' was not found on node '{node_name}'.\n"
            f"Available fields:\n{avail_str}"
        )
        super().__init__(msg)


class AmbiguousReferenceError(ExpressionError):
    """Raised when a field or activity_type reference matches multiple nodes."""

    def __init__(self, ref_name: str, matching_nodes: list[str], is_field: bool = True) -> None:
        self.ref_name = ref_name
        self.matching_nodes = matching_nodes
        self.is_field = is_field
        nodes_str = "\n".join(matching_nodes)
        if is_field:
            msg = (
                f"Expression field '{ref_name}' is ambiguous.\n\n"
                f"Found in:\n{nodes_str}\n\n"
                f"Please specify the node name."
            )
        else:
            msg = (
                f"Expression references activity type '{ref_name}', but multiple nodes have this activity type:\n"
                f"{nodes_str}\n\n"
                f"Please specify the node name."
            )
        super().__init__(msg)


class UnsafeExpressionError(ExpressionEvaluationError):
    """Raised when an expression contains unauthorized or unsafe constructs."""


# ---------------------------------------------------------------------------
# Normalization Utilities
# ---------------------------------------------------------------------------


def normalize_node_name(name: str) -> str:
    """Normalize a node name for deterministic, expression-safe identifier lookup.

    Examples:
        'Merge PDF' -> 'merge_pdf'
        'Merge Customer PDF' -> 'merge_customer_pdf'
        'merge_pdf_1' -> 'merge_pdf_1'
        'HTTP-Request #2' -> 'http_request_2'
    """
    if not name:
        return ""
    normalized = re.sub(r"[^a-zA-Z0-9]+", "_", name.strip())
    normalized = re.sub(r"_+", "_", normalized).strip("_").lower()
    return normalized


def normalize_expression_syntax(expr_str: str) -> str:
    """Preprocess natural syntax operators in expressions for Python AST parsing."""
    if not isinstance(expr_str, str):
        return expr_str

    cleaned = expr_str.strip()
    if not cleaned:
        return cleaned

    # Auto-quote unquoted email addresses outside of existing quotes
    parts = re.split(r'("[^"]*"|\'[^\']*\')', cleaned)
    for i in range(0, len(parts), 2):
        parts[i] = re.sub(r'([a-zA-Z0-9._%+-]*@[a-zA-Z0-9.-]+)', r'"\1"', parts[i])
    cleaned = "".join(parts)

    # Automatically normalize node names with spaces (e.g. 'Receive Email.count' -> 'receive_email.count')
    def _norm_node_ref(m: re.Match[str]) -> str:
        prefix = m.group(1).strip()
        field = m.group(2).strip()
        norm_prefix = re.sub(r"\s+", "_", prefix).lower()
        return f"{norm_prefix}.{field}"

    cleaned = re.sub(
        r"\b([A-Za-z][A-Za-z0-9]*(?:\s+[A-Za-z0-9]+)+)\.([a-zA-Z_][a-zA-Z0-9_]*)",
        _norm_node_ref,
        cleaned,
    )

    target_pattern = r'(?:\{\{[^{}]+\}\}|"[^"]*"|\'[^\']*\'|[a-zA-Z0-9_\.\[\]]+)'
    value_pattern = r'(?:\{\{[^{}]+\}\}|"[^"]*"|\'[^\']*\'|[^\s\)]+)'

    # '<left> does not contain <right>' / '<left> not contains <right>' -> '<right> not in <left>'
    cleaned = re.sub(
        rf"({target_pattern})\s+(?:does\s+not\s+contain|not\s+contains?)\s+({value_pattern})",
        r"\2 not in \1",
        cleaned,
        flags=re.IGNORECASE,
    )

    # '<left> contains <right>' / '<left> has <right>' -> '<right> in <left>'
    cleaned = re.sub(
        rf"({target_pattern})\s+(?:contains?|has)\s+({value_pattern})",
        r"\2 in \1",
        cleaned,
        flags=re.IGNORECASE,
    )

    # '<left> startswith <right>' -> '<left>.startswith(<right>)'
    cleaned = re.sub(
        rf"({target_pattern})\s+startswith\s+({value_pattern})",
        r"\1.startswith(\2)",
        cleaned,
        flags=re.IGNORECASE,
    )

    # '<left> endswith <right>' -> '<left>.endswith(<right>)'
    cleaned = re.sub(
        rf"({target_pattern})\s+endswith\s+({value_pattern})",
        r"\1.endswith(\2)",
        cleaned,
        flags=re.IGNORECASE,
    )

    # Replace bare 'from' identifier with 'sender' because 'from' is a reserved Python keyword
    cleaned = re.sub(
        r'(?<!["\'\{a-zA-Z0-9_])from(?!["\'\}a-zA-Z0-9_])',
        "sender",
        cleaned,
        flags=re.IGNORECASE,
    )

    return cleaned


# ---------------------------------------------------------------------------
# Node Context & Node Proxy
# ---------------------------------------------------------------------------


class NodeProxy:
    """Intelligent proxy for a workflow node's runtime execution output."""

    def __init__(self, context_node: "NodeContext") -> None:
        self._node = context_node

    @property
    def node_id(self) -> str:
        return self._node.node_id

    @property
    def node_name(self) -> str:
        return self._node.node_name

    @property
    def activity_type(self) -> str:
        return self._node.activity_type

    @property
    def data(self) -> Any:
        return self._node.data

    @property
    def raw_output(self) -> dict[str, Any]:
        return self._node.raw_output

    @property
    def success(self) -> bool:
        if isinstance(self._node.raw_output, dict):
            return bool(self._node.raw_output.get("success", True))
        return True

    @property
    def error(self) -> str | None:
        if isinstance(self._node.raw_output, dict):
            return self._node.raw_output.get("error")
        return None

    @property
    def status(self) -> str:
        if isinstance(self._node.data, dict) and "status" in self._node.data:
            return str(self._node.data["status"])
        if isinstance(self._node.raw_output, dict):
            if "status" in self._node.raw_output:
                return str(self._node.raw_output["status"])
            return "success" if self._node.raw_output.get("success", True) else "failed"
        return "success"

    def has_field(self, name: str) -> bool:
        """Check if field exists directly or within data/messages."""
        norm_name = name.lower()
        if norm_name in ("status", "success", "error", "data", "result", "node_name", "activity_type", "node_id"):
            return True

        if isinstance(self._node.data, dict):
            if name in self._node.data or norm_name in self._node.data:
                return True
            msgs = self._node.data.get("messages")
            if isinstance(msgs, list) and msgs and isinstance(msgs[0], dict):
                first_msg = msgs[0]
                if name in first_msg or norm_name in first_msg:
                    return True
                if norm_name in ("sender", "sender_email") and ("from" in first_msg or "sender_email" in first_msg):
                    return True
                if norm_name in ("body", "text") and ("body" in first_msg or "body_text" in first_msg):
                    return True

        if isinstance(self._node.raw_output, dict):
            if name in self._node.raw_output or norm_name in self._node.raw_output:
                return True

        return False

    def get_field(self, name: str) -> Any:
        """Retrieve a field value with intelligent precedence."""
        norm_name = name.lower()

        if norm_name == "status":
            return self.status
        if norm_name == "success":
            return self.success
        if norm_name == "error":
            return self.error
        if norm_name == "data":
            return self.data
        if norm_name == "result":
            if isinstance(self._node.data, dict) and "result" in self._node.data:
                return self._node.data["result"]
            return self.data
        if norm_name == "node_name":
            return self.node_name
        if norm_name == "activity_type":
            return self.activity_type
        if norm_name == "node_id":
            return self.node_id

        # 1. Look inside data dict
        if isinstance(self._node.data, dict):
            if name in self._node.data:
                return self._node.data[name]
            if norm_name in self._node.data:
                return self._node.data[norm_name]
            # Messages array fallback (e.g. email_receive)
            msgs = self._node.data.get("messages")
            if isinstance(msgs, list) and msgs and isinstance(msgs[0], dict):
                first_msg = msgs[0]
                if name in first_msg:
                    return first_msg[name]
                if norm_name in first_msg:
                    return first_msg[norm_name]
                if norm_name in ("sender", "sender_email"):
                    return first_msg.get("sender_email") or first_msg.get("from")
                if norm_name in ("body", "text"):
                    return first_msg.get("body") or first_msg.get("body_text")

        # 2. Look inside raw_output dict
        if isinstance(self._node.raw_output, dict):
            if name in self._node.raw_output:
                return self._node.raw_output[name]
            if norm_name in self._node.raw_output:
                return self._node.raw_output[norm_name]

        raise FieldNotFoundError(name, self.node_name, self.available_fields())

    def available_fields(self) -> list[str]:
        """List all available field names on this node for clear error messages."""
        fields: set[str] = {"status", "success", "data", "result", "error"}
        if isinstance(self._node.data, dict):
            fields.update(self._node.data.keys())
            msgs = self._node.data.get("messages")
            if isinstance(msgs, list) and msgs and isinstance(msgs[0], dict):
                fields.update(msgs[0].keys())
                if "from" in msgs[0]:
                    fields.add("sender")
        if isinstance(self._node.raw_output, dict):
            fields.update(self._node.raw_output.keys())
        return sorted(list(fields))

    def __getattr__(self, name: str) -> Any:
        try:
            return self.get_field(name)
        except FieldNotFoundError as exc:
            raise AttributeError(str(exc)) from exc

    def __getitem__(self, key: str) -> Any:
        return self.get_field(key)

    def __contains__(self, key: str) -> bool:
        return self.has_field(key)

    def __repr__(self) -> str:
        return f"<NodeProxy node_name='{self.node_name}' activity_type='{self.activity_type}'>"


class NodeContext:
    """Stores metadata and runtime output of one executed workflow node."""

    def __init__(
        self,
        node_id: str,
        node_name: str,
        activity_type: str,
        data: Any,
        raw_output: dict[str, Any] | None = None,
    ) -> None:
        self.node_id = str(node_id)
        self.node_name = str(node_name or node_id)
        self.activity_type = str(activity_type or "")
        self.data = data
        self.raw_output = raw_output if raw_output is not None else (
            data if isinstance(data, dict) else {"success": True, "data": data}
        )
        self.proxy = NodeProxy(self)


class ExpressionContext(dict):
    """Workflow runtime context with node name, activity type, and variable resolution.

    Inherits from dict to maintain 100% backward compatibility with existing
    dict-based context operations (`context[node_id]`, `context.get(...)`, etc.).
    """

    def __init__(
        self,
        *args: Any,
        variables: dict[str, Any] | None = None,
        workflow_info: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._nodes: list[NodeContext] = []
        self._nodes_by_id: dict[str, NodeContext] = {}
        self._nodes_by_name: dict[str, list[NodeContext]] = {}
        self._nodes_by_type: dict[str, list[NodeContext]] = {}
        self._node_metadata: dict[str, dict[str, str]] = {}

        self._variables: dict[str, Any] = dict(variables or {})
        self._workflow_info: dict[str, Any] = dict(workflow_info or {})

        if "variables" not in self:
            super().__setitem__("variables", self._variables)
        else:
            self._variables = self["variables"]

        if "workflow" not in self:
            super().__setitem__("workflow", self._workflow_info)
        else:
            self._workflow_info = self["workflow"]

    @property
    def variables(self) -> dict[str, Any]:
        return self.get("variables", self._variables)

    @property
    def workflow_info(self) -> dict[str, Any]:
        return self.get("workflow", self._workflow_info)

    def register_node_metadata(
        self,
        node_id: str,
        node_name: str,
        activity_type: str,
    ) -> None:
        """Register node definition metadata before it executes."""
        self._node_metadata[node_id] = {
            "node_name": node_name,
            "activity_type": activity_type,
        }

    def register_node(
        self,
        node_name: str,
        activity_type: str,
        node_id: str,
        data: Any,
        metadata: dict[str, Any] | None = None,
    ) -> NodeProxy:
        """Register an executed node's output into the expression context."""
        raw_output: dict[str, Any]
        node_data: Any

        if isinstance(data, dict) and ("success" in data or "data" in data):
            raw_output = dict(data)
            node_data = data.get("data")
        else:
            node_data = data
            raw_output = {
                "success": True,
                "data": node_data,
                "metadata": metadata or {"activity": activity_type},
                "error": None,
            }

        super().__setitem__(node_id, raw_output)

        node_ctx = NodeContext(
            node_id=node_id,
            node_name=node_name or self._node_metadata.get(node_id, {}).get("node_name", node_id),
            activity_type=activity_type or self._node_metadata.get(node_id, {}).get("activity_type", ""),
            data=node_data,
            raw_output=raw_output,
        )

        if node_id in self._nodes_by_id:
            old_ctx = self._nodes_by_id[node_id]
            if old_ctx in self._nodes:
                self._nodes.remove(old_ctx)
            for name_key in (old_ctx.node_name, normalize_node_name(old_ctx.node_name)):
                if name_key in self._nodes_by_name and old_ctx in self._nodes_by_name[name_key]:
                    self._nodes_by_name[name_key].remove(old_ctx)
            for type_key in (old_ctx.activity_type, normalize_node_name(old_ctx.activity_type)):
                if type_key in self._nodes_by_type and old_ctx in self._nodes_by_type[type_key]:
                    self._nodes_by_type[type_key].remove(old_ctx)

        self._nodes.append(node_ctx)
        self._nodes_by_id[node_id] = node_ctx

        for name_key in {node_ctx.node_name, normalize_node_name(node_ctx.node_name), node_ctx.node_name.lower()}:
            if name_key:
                self._nodes_by_name.setdefault(name_key, []).append(node_ctx)

        for type_key in {node_ctx.activity_type, normalize_node_name(node_ctx.activity_type), node_ctx.activity_type.lower()}:
            if type_key:
                self._nodes_by_type.setdefault(type_key, []).append(node_ctx)

        safe_name = normalize_node_name(node_ctx.node_name)
        if safe_name and safe_name not in self:
            super().__setitem__(safe_name, raw_output)

        return node_ctx.proxy

    def to_serializable_dict(self) -> dict[str, Any]:
        """Return a clean dictionary containing only JSON-serializable items."""
        out: dict[str, Any] = {}
        for k, v in self.items():
            if isinstance(v, NodeProxy):
                out[k] = v.raw_output
            elif hasattr(v, "to_dict"):
                out[k] = v.to_dict()
            else:
                out[k] = v
        return out

    def resolve_node(self, ref: str) -> NodeProxy:
        """Resolve a node identifier with deterministic priority:

        Priority 1: Explicit node name (exact or normalized)
        Priority 2: Unique activity type
        Priority 3: Legacy internal node_id
        """
        if not ref or not ref.strip():
            raise NodeNotFoundError(ref, self.available_node_names())

        ref_clean = ref.strip()
        ref_norm = normalize_node_name(ref_clean)

        # Priority 1: Check node_name
        for candidate_key in (ref_clean, ref_clean.lower(), ref_norm):
            matches = self._nodes_by_name.get(candidate_key)
            if matches:
                return matches[-1].proxy

        # Priority 2: Check activity_type
        for candidate_key in (ref_clean, ref_clean.lower(), ref_norm):
            matches = self._nodes_by_type.get(candidate_key)
            if matches:
                if len(matches) == 1:
                    return matches[0].proxy
                matching_names = [n.node_name for n in matches]
                raise AmbiguousReferenceError(ref_clean, matching_names, is_field=False)

        # Priority 3: Check internal node_id (e.g. node_1_1790769536473)
        if ref_clean in self._nodes_by_id:
            return self._nodes_by_id[ref_clean].proxy

        for nid, meta in self._node_metadata.items():
            if nid == ref_clean:
                raise NodeNotFoundError(ref_clean, self.available_node_names())
            if normalize_node_name(meta.get("node_name", "")) == ref_norm:
                raise NodeNotFoundError(ref_clean, self.available_node_names())

        raise NodeNotFoundError(ref_clean, self.available_node_names())

    def resolve_shorthand_field(self, field_name: str) -> tuple[bool, Any]:
        """Priority 3: Shorthand field lookup across nodes and variables."""
        vars_dict = self.variables
        if isinstance(vars_dict, dict) and field_name in vars_dict:
            return True, vars_dict[field_name]

        matching_nodes: list[NodeContext] = []
        for node_ctx in self._nodes:
            if node_ctx.proxy.has_field(field_name):
                matching_nodes.append(node_ctx)

        if not matching_nodes:
            return False, None

        if len(matching_nodes) == 1:
            return True, matching_nodes[0].proxy.get_field(field_name)

        names = [n.node_name for n in matching_nodes]
        raise AmbiguousReferenceError(field_name, names, is_field=True)

    def available_node_names(self) -> list[str]:
        """List distinct user-facing node names for clear error reporting."""
        names: set[str] = set()
        for node in self._nodes:
            names.add(node.node_name)
        if not names:
            for meta in self._node_metadata.values():
                if meta.get("node_name"):
                    names.add(meta["node_name"])
        return sorted(list(names))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ExpressionContext":
        """Wrap or upgrade an existing context dict into an ExpressionContext."""
        if isinstance(data, cls):
            return data

        expr_ctx = cls(
            variables=dict(data.get("variables") or {}),
            workflow_info=dict(data.get("workflow") or {}),
        )

        for k, v in data.items():
            if k in ("variables", "workflow", "error", "__output", "__execution_id"):
                expr_ctx[k] = v
                continue

            expr_ctx[k] = v
            if isinstance(v, dict):
                meta = v.get("metadata") or {}
                act_type = meta.get("activity") or v.get("activity_key") or ""
                node_name = v.get("node_name") or meta.get("node_name") or k
                expr_ctx.register_node(
                    node_name=str(node_name),
                    activity_type=str(act_type),
                    node_id=str(k),
                    data=v,
                )

        return expr_ctx


# ---------------------------------------------------------------------------
# AST Operators & Evaluation
# ---------------------------------------------------------------------------


def _safe_eq(a: Any, b: Any) -> bool:
    if a == b:
        return True
    if isinstance(a, str) and isinstance(b, str):
        if a.strip().lower() == b.strip().lower():
            return True
        addr_a = email.utils.parseaddr(a)[1].strip().lower()
        addr_b = email.utils.parseaddr(b)[1].strip().lower()
        if addr_a and addr_b and addr_a == addr_b:
            return True
    return False


def _safe_ne(a: Any, b: Any) -> bool:
    return not _safe_eq(a, b)


def _safe_in(a: Any, b: Any) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return a.strip().lower() in b.strip().lower()
    if b is None:
        return False
    try:
        return a in b
    except TypeError:
        return False


def _safe_not_in(a: Any, b: Any) -> bool:
    return not _safe_in(a, b)


_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.Eq: _safe_eq,
    ast.NotEq: _safe_ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
    ast.In: _safe_in,
    ast.NotIn: _safe_not_in,
    ast.Not: operator.not_,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
    ast.MatMult: lambda a, b: f"{a}@{b}",
}

_OP_SYMBOLS = {
    ast.Eq: "==",
    ast.NotEq: "!=",
    ast.Lt: "<",
    ast.LtE: "<=",
    ast.Gt: ">",
    ast.GtE: ">=",
    ast.Is: "is",
    ast.IsNot: "is not",
    ast.In: "contains",
    ast.NotIn: "does not contain",
}

_SAFE_CONSTANTS = {
    "true": True,
    "True": True,
    "false": False,
    "False": False,
    "null": None,
    "none": None,
    "None": None,
}

_SAFE_BUILTIN_FUNCTIONS = {
    "len": lambda x: len(x),
    "str": lambda x: str(x),
    "int": lambda x: int(x),
    "float": lambda x: float(x),
    "bool": lambda x: bool(x),
}


class _ASTEvaluator:
    """Safe AST walker that evaluates against ExpressionContext."""

    def __init__(self, context: ExpressionContext) -> None:
        self.context = context
        self.trace_data: dict[str, Any] = {}

    def eval(self, node: ast.AST) -> Any:
        if isinstance(node, ast.Constant):
            return node.value

        if hasattr(ast, "NameConstant") and isinstance(node, ast.NameConstant):  # type: ignore[attr-defined]
            return node.value

        if isinstance(node, ast.Name):
            name_id = node.id
            if name_id in _SAFE_CONSTANTS:
                return _SAFE_CONSTANTS[name_id]

            # 1. Try to resolve as a node in ExpressionContext
            try:
                node_proxy = self.context.resolve_node(name_id)
                return node_proxy
            except AmbiguousReferenceError:
                raise
            except NodeNotFoundError:
                pass

            # 2. Try shorthand field lookup across nodes and variables
            try:
                found, field_val = self.context.resolve_shorthand_field(name_id)
                if found:
                    return field_val
            except AmbiguousReferenceError:
                raise

            # 3. Fallback to resolve_path on context (e.g. variables)
            val = resolve_path(self.context, name_id, strict=False)
            if val is not None:
                return val

            # Unresolved identifier treated as string literal (e.g. approved -> 'approved')
            return name_id

        if isinstance(node, ast.Attribute):
            obj = self.eval(node.value)
            attr = node.attr

            if isinstance(obj, str):
                try:
                    obj = self.context.resolve_node(obj)
                except AmbiguousReferenceError:
                    raise
                except NodeNotFoundError:
                    val = resolve_path(self.context, f"{obj}.{attr}", strict=False)
                    if val is not None:
                        return val
                    raise NodeNotFoundError(obj, self.context.available_node_names())

            if isinstance(obj, NodeProxy):
                self.trace_data["node_name"] = obj.node_name
                self.trace_data["activity_type"] = obj.activity_type
                self.trace_data["field"] = attr
                try:
                    return obj.get_field(attr)
                except FieldNotFoundError:
                    raise

            if isinstance(obj, dict):
                if attr in obj:
                    return obj[attr]
                v_data = obj.get("data") if isinstance(obj.get("data"), dict) else None
                if v_data and attr in v_data:
                    return v_data[attr]
                if v_data and isinstance(v_data.get("messages"), list) and v_data["messages"]:
                    first_msg = v_data["messages"][0]
                    if isinstance(first_msg, dict) and attr in first_msg:
                        return first_msg[attr]
                return None

            if hasattr(obj, attr) and not attr.startswith("_"):
                return getattr(obj, attr)

            return f"{obj}.{attr}"

        if isinstance(node, ast.UnaryOp):
            op = _OPERATORS.get(type(node.op))
            if op is None:
                raise ExpressionEvaluationError(
                    f"Unsupported unary operator: {type(node.op).__name__}"
                )
            return op(self.eval(node.operand))

        if isinstance(node, ast.BinOp):
            op = _OPERATORS.get(type(node.op))
            if op is None:
                raise ExpressionEvaluationError(
                    f"Unsupported binary operator: {type(node.op).__name__}"
                )
            left = self.eval(node.left)
            right = self.eval(node.right)
            return op(left, right)

        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                for val_node in node.values:
                    if not self.eval(val_node):
                        return False
                return True
            elif isinstance(node.op, ast.Or):
                for val_node in node.values:
                    if self.eval(val_node):
                        return True
                return False
            else:
                raise ExpressionEvaluationError(
                    f"Unsupported boolean operator: {type(node.op).__name__}"
                )

        if isinstance(node, ast.Compare):
            left_val = self.eval(node.left)
            self.trace_data["actual_value"] = left_val

            for op_type, comparator in zip(node.ops, node.comparators):
                op = _OPERATORS.get(type(op_type))
                if op is None:
                    raise ExpressionEvaluationError(
                        f"Unsupported comparison operator: {type(op_type).__name__}"
                    )
                right_val = self.eval(comparator)
                self.trace_data["expected_value"] = right_val
                self.trace_data["operator"] = _OP_SYMBOLS.get(type(op_type), str(type(op_type).__name__))

                if not op(left_val, right_val):
                    self.trace_data["result"] = False
                    return False
                left_val = right_val

            self.trace_data["result"] = True
            return True

        if isinstance(node, ast.List):
            return [self.eval(elem) for elem in node.elts]

        if isinstance(node, ast.Tuple):
            return tuple(self.eval(elem) for elem in node.elts)

        if isinstance(node, ast.Dict):
            return {
                self.eval(k): self.eval(v)
                for k, v in zip(node.keys, node.values)
                if k is not None
            }

        if isinstance(node, ast.Subscript):
            val = self.eval(node.value)
            idx = self.eval(node.slice)
            if isinstance(val, (list, tuple)):
                try:
                    return val[int(idx)]
                except (IndexError, ValueError, TypeError):
                    return None
            if isinstance(val, str):
                try:
                    return val[int(idx)]
                except (IndexError, ValueError, TypeError):
                    return ''
            if isinstance(val, dict):
                if idx in val:
                    return val[idx]
                norm_idx = str(idx).lower().replace(' ', '_').replace('-', '_')
                for k, v in val.items():
                    if str(k).lower().replace(' ', '_').replace('-', '_') == norm_idx:
                        return v
                return None
            return None

        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute):
                obj = self.eval(node.func.value)
                method_name = node.func.attr
                if method_name in ("lower", "upper", "strip", "lstrip", "rstrip", "title", "capitalize"):
                    if isinstance(obj, str):
                        return getattr(obj, method_name)()
                    return ""
                elif method_name in ("startswith", "endswith", "replace"):
                    args = [self.eval(a) for a in node.args]
                    if isinstance(obj, str):
                        return getattr(obj, method_name)(*args)
                    return False
                elif method_name == "get":
                    args = [self.eval(a) for a in node.args]
                    if isinstance(obj, dict):
                        if args and args[0] in obj:
                            return obj.get(*args)
                        if args:
                            key_lookup = str(args[0]).lower().replace(" ", "_").replace("-", "_")
                            # 1. Direct case/space/dash-insensitive key match
                            for k, v in obj.items():
                                if str(k).lower().replace(" ", "_").replace("-", "_") == key_lookup:
                                    return v
                            # 2. Check inside any nested dictionary (e.g. obj["customer_mapping"]["customer_id"])
                            for k, v in obj.items():
                                if isinstance(v, dict):
                                    for sub_k, sub_v in v.items():
                                        if str(sub_k).lower().replace(" ", "_").replace("-", "_") == key_lookup:
                                            return sub_v
                            # 3. Generic _code <-> _id equivalence (e.g. customer_code <-> customer_id)
                            alt_lookups: list[str] = []
                            if key_lookup.endswith("_code"):
                                alt_lookups.extend([key_lookup[:-5] + "_id", key_lookup[:-5]])
                            elif key_lookup.endswith("_id"):
                                alt_lookups.extend([key_lookup[:-3] + "_code", key_lookup[:-3]])
                            else:
                                alt_lookups.extend([key_lookup + "_code", key_lookup + "_id"])

                            for alt in alt_lookups:
                                for k, v in obj.items():
                                    if str(k).lower().replace(" ", "_").replace("-", "_") == alt:
                                        return v
                                for k, v in obj.items():
                                    if isinstance(v, dict):
                                        for sub_k, sub_v in v.items():
                                            if str(sub_k).lower().replace(" ", "_").replace("-", "_") == alt:
                                                return sub_v
                        return obj.get(*args)
                    if isinstance(obj, NodeProxy) and args:
                        try:
                            return obj.get_field(str(args[0]))
                        except Exception:
                            return args[1] if len(args) > 1 else None
                    if hasattr(obj, "get") and callable(getattr(obj, "get")):
                        try:
                            return obj.get(*args)
                        except Exception:
                            return args[1] if len(args) > 1 else None
                    return args[1] if len(args) > 1 else None
                raise UnsafeExpressionError(f"Unsupported or unauthorized method call: .{method_name}()")

            if isinstance(node.func, ast.Name):
                func_name = node.func.id.lower()
                args = [self.eval(a) for a in node.args]
                if func_name in _SAFE_BUILTIN_FUNCTIONS:
                    if len(args) == 1:
                        return _SAFE_BUILTIN_FUNCTIONS[func_name](args[0])
                    raise ExpressionEvaluationError(f"Function '{func_name}' expects exactly 1 argument")
                raise UnsafeExpressionError(f"Unsupported or unauthorized function call: {node.func.id}()")

        raise UnsafeExpressionError(
            f"Expression contains unsupported construct: {type(node).__name__}"
        )


def _resolve_expr_templates(expr_str: str, context: ExpressionContext) -> str:
    """Resolve embedded templates in expression strictly."""

    def _replace(match: re.Match[str]) -> str:
        var_path = match.group(1).strip()
        try:
            val = resolve_path(context, var_path, strict=True)
        except VariableResolutionError:
            parts = var_path.split(".", 1)
            node_ref = parts[0]
            field_path = parts[1] if len(parts) > 1 else ""
            try:
                node_proxy = context.resolve_node(node_ref)
                if not field_path:
                    val = node_proxy.data
                else:
                    val = node_proxy.get_field(field_path)
            except Exception as e:
                raise ExpressionEvaluationError(
                    f"Unable to resolve workflow variable in '{expr_str}': {e}"
                ) from e

        start, end = match.span()
        is_quoted = (
            start > 0
            and expr_str[start - 1] in ('"', "'")
            and end < len(expr_str)
            and expr_str[end] == expr_str[start - 1]
        )

        if val is None:
            return "" if is_quoted else "None"
        if isinstance(val, bool):
            return "True" if val else "False"
        if isinstance(val, (int, float)):
            return str(val)
        if isinstance(val, (list, dict, tuple)):
            return repr(val)
        if isinstance(val, str):
            if is_quoted:
                return val
            return repr(val)
        return repr(val)

    return _TEMPLATE_PATTERN.sub(_replace, expr_str)


# ---------------------------------------------------------------------------
# Platform-level ExpressionEngine
# ---------------------------------------------------------------------------


class ExpressionEngine:
    """Single common platform-level ExpressionEngine for the entire workflow system.

    Provides a centralized, AST-based expression and condition evaluation infrastructure
    that understands:
      - node_name
      - activity_type
      - activity output / runtime data
      - legacy node IDs and template syntax
    """

    @classmethod
    def _ensure_context(cls, context: Any) -> ExpressionContext:
        if isinstance(context, ExpressionContext):
            return context
        if isinstance(context, dict):
            return ExpressionContext.from_dict(context)
        return ExpressionContext()

    @classmethod
    def evaluate(
        cls,
        expression: Any,
        context: Any = None,
    ) -> Any:
        """Evaluate an expression safely against workflow context."""
        expr_ctx = cls._ensure_context(context)
        result, _ = cls._evaluate_internal(expression, expr_ctx)
        return result

    @classmethod
    def evaluate_condition(
        cls,
        condition: Any,
        context: Any = None,
    ) -> bool:
        """Evaluate a condition expression and return a Python boolean True or False.

        Used across all control-flow activities (If, Else If, While, Do While, Repeat, Switch).
        """
        result = cls.evaluate(condition, context)
        if isinstance(result, str):
            norm = result.strip().lower()
            if norm in ("true", "yes", "1"):
                return True
            if norm in ("false", "no", "0", ""):
                return False
        return bool(result)

    @classmethod
    def evaluate_with_trace(
        cls,
        expression: Any,
        context: Any = None,
    ) -> tuple[Any, dict[str, Any]]:
        """Evaluate an expression and return both the result and diagnostic trace metadata."""
        expr_ctx = cls._ensure_context(context)
        return cls._evaluate_internal(expression, expr_ctx)

    @classmethod
    def resolve(
        cls,
        expression: Any,
        context: Any = None,
    ) -> Any:
        return cls.evaluate(expression, context)

    @classmethod
    def validate(
        cls,
        expression: Any,
    ) -> bool:
        if not isinstance(expression, str):
            return True
        norm = normalize_expression_syntax(expression)
        try:
            ast.parse(norm, mode="eval")
            return True
        except SyntaxError as exc:
            raise ExpressionSyntaxError(f"Invalid expression syntax in '{expression}': {exc}") from exc

    @classmethod
    def _evaluate_internal(
        cls,
        expression: Any,
        context: ExpressionContext,
    ) -> tuple[Any, dict[str, Any]]:
        if not isinstance(expression, str):
            return expression, {
                "expression": expression,
                "resolved_expression": repr(expression),
                "result": expression,
            }

        raw_expr = expression.strip()
        if not raw_expr:
            return False, {
                "expression": expression,
                "resolved_expression": "",
                "result": False,
            }

        full_match = _FULL_TEMPLATE_PATTERN.match(raw_expr)
        if full_match:
            ref_path = full_match.group(1).strip()
            try:
                resolved_val = resolve_path(context, ref_path, strict=True)
            except VariableResolutionError:
                parts = ref_path.split(".", 1)
                node_proxy = context.resolve_node(parts[0])
                resolved_val = node_proxy.get_field(parts[1]) if len(parts) > 1 else node_proxy.data

            return resolved_val, {
                "expression": raw_expr,
                "resolved_expression": repr(resolved_val),
                "result": resolved_val,
            }

        normalized_syntax = normalize_expression_syntax(raw_expr)
        resolved_expr = _resolve_expr_templates(normalized_syntax, context)

        norm_val = resolved_expr.strip()
        if norm_val.lower() in ("true", "yes"):
            return True, {"expression": raw_expr, "resolved_expression": "True", "result": True}
        if norm_val.lower() in ("false", "no"):
            return False, {"expression": raw_expr, "resolved_expression": "False", "result": False}

        try:
            parsed = ast.parse(resolved_expr, mode="eval")
        except SyntaxError as e:
            raise ExpressionSyntaxError(
                f"Invalid expression: '{raw_expr}'. Expected supported comparison/operator syntax: {e}"
            ) from e

        evaluator = _ASTEvaluator(context)
        result = evaluator.eval(parsed.body)

        trace = {
            "expression": raw_expr,
            "resolved_expression": resolved_expr,
            "node_name": evaluator.trace_data.get("node_name"),
            "activity_type": evaluator.trace_data.get("activity_type"),
            "field": evaluator.trace_data.get("field"),
            "actual_value": evaluator.trace_data.get("actual_value"),
            "expected_value": evaluator.trace_data.get("expected_value"),
            "operator": evaluator.trace_data.get("operator"),
            "result": result,
        }

        return result, trace


# ---------------------------------------------------------------------------
# Backward Compatibility Wrappers
# ---------------------------------------------------------------------------


def safe_eval(
    expression: Any,
    context: dict[str, Any] | ExpressionContext,
) -> Any:
    """Evaluate a dynamic expression safely using ExpressionEngine."""
    return ExpressionEngine.evaluate(expression, context)


def evaluate_condition(
    condition: Any,
    context: dict[str, Any] | ExpressionContext,
) -> bool:
    """Evaluate a condition expression and return a Python boolean True or False."""
    return ExpressionEngine.evaluate_condition(condition, context)


__all__ = [
    "safe_eval",
    "evaluate_condition",
    "ExpressionEngine",
    "ExpressionContext",
    "NodeContext",
    "NodeProxy",
    "ExpressionError",
    "ExpressionEvaluationError",
    "ExpressionSyntaxError",
    "NodeNotFoundError",
    "FieldNotFoundError",
    "AmbiguousReferenceError",
    "UnsafeExpressionError",
    "normalize_node_name",
    "normalize_expression_syntax",
    "_safe_eq",
    "_safe_ne",
    "_OPERATORS",
    "_SAFE_CONSTANTS",
]
