"""Safe expression and condition evaluator for workflow control flow.

Evaluates conditional expressions (e.g. `{{node_1.data.status}} == 'approved'`)
using Python's `ast` module safely WITHOUT using unrestricted `eval()` or `exec()`.
"""

from __future__ import annotations

import ast
import operator
import re
from typing import Any

from app.services.template import (
    VariableResolutionError,
    _FULL_TEMPLATE_PATTERN,
    _TEMPLATE_PATTERN,
    resolve_path,
)


_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
    ast.Not: operator.not_,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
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


class ExpressionEvaluationError(ValueError):
    """Raised when an expression cannot be evaluated or is unsafe."""


def _eval_node(node: ast.AST) -> Any:
    """Recursively evaluate safe AST nodes."""
    if isinstance(node, ast.Constant):
        return node.value

    # Legacy Python AST compatibility for constants
    if hasattr(ast, "NameConstant") and isinstance(node, ast.NameConstant):  # type: ignore[attr-defined]
        return node.value

    if isinstance(node, ast.Name):
        if node.id in _SAFE_CONSTANTS:
            return _SAFE_CONSTANTS[node.id]
        # Treat unresolved identifiers as string literals (e.g. approved -> 'approved')
        return node.id

    if isinstance(node, ast.UnaryOp):
        op = _OPERATORS.get(type(node.op))
        if op is None:
            raise ExpressionEvaluationError(
                f"Unsupported unary operator: {type(node.op).__name__}"
            )
        return op(_eval_node(node.operand))

    if isinstance(node, ast.BinOp):
        op = _OPERATORS.get(type(node.op))
        if op is None:
            raise ExpressionEvaluationError(
                f"Unsupported binary operator: {type(node.op).__name__}"
            )
        left = _eval_node(node.left)
        right = _eval_node(node.right)
        return op(left, right)

    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            for val in node.values:
                if not _eval_node(val):
                    return False
            return True
        elif isinstance(node.op, ast.Or):
            for val in node.values:
                if _eval_node(val):
                    return True
            return False
        else:
            raise ExpressionEvaluationError(
                f"Unsupported boolean operator: {type(node.op).__name__}"
            )

    if isinstance(node, ast.Compare):
        left = _eval_node(node.left)
        for op_type, comparator in zip(node.ops, node.comparators):
            op = _OPERATORS.get(type(op_type))
            if op is None:
                raise ExpressionEvaluationError(
                    f"Unsupported comparison operator: {type(op_type).__name__}"
                )
            right = _eval_node(comparator)
            if not op(left, right):
                return False
            left = right
        return True

    if isinstance(node, ast.List):
        return [_eval_node(elem) for elem in node.elts]

    if isinstance(node, ast.Tuple):
        return tuple(_eval_node(elem) for elem in node.elts)

    if isinstance(node, ast.Dict):
        return {
            _eval_node(k): _eval_node(v)
            for k, v in zip(node.keys, node.values)
            if k is not None
        }

    if isinstance(node, ast.Call):
        # 1. Method call on object: e.g. x.lower(), x.strip(), x.startswith(...)
        if isinstance(node.func, ast.Attribute):
            obj = _eval_node(node.func.value)
            method_name = node.func.attr
            if method_name in ("lower", "upper", "strip", "lstrip", "rstrip", "title", "capitalize"):
                if isinstance(obj, str):
                    return getattr(obj, method_name)()
                return ""
            elif method_name in ("startswith", "endswith", "replace"):
                args = [_eval_node(a) for a in node.args]
                if isinstance(obj, str):
                    return getattr(obj, method_name)(*args)
                return False
            raise ExpressionEvaluationError(f"Unsupported method call: .{method_name}()")

        # 2. Builtin function call: e.g. len(x), int(x), str(x)
        if isinstance(node.func, ast.Name):
            func_name = node.func.id.lower()
            args = [_eval_node(a) for a in node.args]
            if func_name == "len" and len(args) == 1:
                return len(args[0])
            elif func_name == "str" and len(args) == 1:
                return str(args[0])
            elif func_name == "int" and len(args) == 1:
                return int(args[0])
            elif func_name == "float" and len(args) == 1:
                return float(args[0])
            elif func_name == "bool" and len(args) == 1:
                return bool(args[0])
            raise ExpressionEvaluationError(f"Unsupported function call: {node.func.id}()")

    raise ExpressionEvaluationError(
        f"Expression contains unsupported construct: {type(node).__name__}"
    )


def _resolve_expr_templates(expr_str: str, context: dict[str, Any]) -> str:
    """Resolve embedded templates in an expression string strictly.

    Formats Python values appropriately for AST parsing:
    - None -> 'None' (or '' if already inside quotes)
    - True/False -> 'True'/'False'
    - Numbers -> str(val)
    - Strings -> repr(val) (or raw val if already enclosed in quotes)
    - Lists/Dicts/Tuples -> repr(val)
    """

    def _replace(match: re.Match[str]) -> str:
        var_path = match.group(1).strip()
        try:
            val = resolve_path(context, var_path, strict=True)
        except VariableResolutionError as e:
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


def safe_eval(
    expression: Any,
    context: dict[str, Any],
) -> Any:
    """Evaluate a dynamic expression safely.

    1. If expression is not a string, it is returned unchanged (e.g. int, bool, list, dict, None).
    2. If expression is a single direct template (e.g. `{{node_1.data.count}}`), it resolves strictly
       and preserves the underlying type (int, list, dict, bool, None, etc.).
    3. If expression contains comparisons, boolean logic, or operators, embedded templates are resolved
       strictly and evaluated safely using Python's AST without unrestricted `eval()`.
    """
    if not isinstance(expression, str):
        return expression

    expr_str = expression.strip()
    if not expr_str:
        return False

    # Check for direct single template resolution (e.g. "{{node_1.data.items}}" or "{{node_1.success}}")
    full_match = _FULL_TEMPLATE_PATTERN.match(expr_str)
    if full_match:
        try:
            resolved_val = resolve_path(context, full_match.group(1).strip(), strict=True)
        except VariableResolutionError as e:
            raise ExpressionEvaluationError(
                f"Unable to resolve workflow variable in '{expr_str}': {e}"
            ) from e
        return resolved_val

    # Substitute embedded templates strictly and format values for AST parsing
    resolved_expr = _resolve_expr_templates(expr_str, context)

    # Normalize standalone boolean literal strings
    normalized = resolved_expr.strip()
    if normalized.lower() in ("true", "yes"):
        return True
    if normalized.lower() in ("false", "no"):
        return False

    # Parse and safely evaluate AST
    try:
        parsed = ast.parse(normalized, mode="eval")
        return _eval_node(parsed.body)
    except ExpressionEvaluationError:
        raise
    except SyntaxError as e:
        raise ExpressionEvaluationError(
            f"Invalid syntax in expression '{normalized}': {e}"
        ) from e
    except Exception as e:
        raise ExpressionEvaluationError(
            f"Failed to evaluate expression '{normalized}': {e}"
        ) from e


def evaluate_condition(
    condition: Any,
    context: dict[str, Any],
) -> bool:
    """Evaluate a condition and return an actual Python boolean True or False."""
    result = safe_eval(condition, context)
    if isinstance(result, str):
        normalized = result.strip().lower()
        if normalized in ("true", "yes", "1"):
            return True
        if normalized in ("false", "no", "0", ""):
            return False
    return bool(result)
