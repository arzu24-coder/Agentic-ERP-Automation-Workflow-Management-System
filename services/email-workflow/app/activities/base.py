"""Base class + standardized result builder for dynamic workflow activities."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class BaseActivity(ABC):
    """Contract every registered activity must implement.

    ``run`` receives already variable-resolved ``input_data``/``config``
    (see ``app/services/template.py``) plus the full execution *context*
    (outputs of previously executed nodes, keyed by node id).
    """

    activity_key: str

    @abstractmethod
    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute the activity and return a standardized result dict."""
        raise NotImplementedError

    def evaluate_expression(
        self,
        expression: Any,
        context: dict[str, Any] | Any = None,
    ) -> Any:
        """Evaluate an expression using the platform ExpressionEngine."""
        from app.services.expression import ExpressionEngine
        return ExpressionEngine.evaluate(expression, context)

    def evaluate_condition(
        self,
        condition: Any,
        context: dict[str, Any] | Any = None,
    ) -> bool:
        """Evaluate a condition expression returning a boolean using the platform ExpressionEngine."""
        from app.services.expression import ExpressionEngine
        return ExpressionEngine.evaluate_condition(condition, context)


def build_result(
    success: bool,
    *,
    data: dict[str, Any] | None = None,
    error: str | None = None,
    activity_key: str = "",
) -> dict[str, Any]:
    """Build the standardized ``{success, data, metadata, error}`` result shape."""
    return {
        "success": success,
        "data": data,
        "metadata": {"activity": activity_key},
        "error": error,
    }
