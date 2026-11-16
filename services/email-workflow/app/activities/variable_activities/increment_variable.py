
"""Increment Variable workflow activity."""

from __future__ import annotations

import math
from typing import Any

from app.activities.base import BaseActivity, build_result


class IncrementVariableActivity(BaseActivity):
    """Increment an existing numeric workflow variable."""

    activity_key = "increment_variable"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:

        payload = {**config, **input_data}

        # ---------------------------------------------------------
        # 1. Validate variable name
        # ---------------------------------------------------------

        name = payload.get("name")

        if not isinstance(name, str):
            return build_result(
                False,
                error="Variable name must be a string.",
                activity_key=self.activity_key,
            )

        name = name.strip()

        if not name:
            return build_result(
                False,
                error="Variable name cannot be empty.",
                activity_key=self.activity_key,
            )

        # ---------------------------------------------------------
        # 2. Validate increment amount
        # ---------------------------------------------------------

        amount = payload.get("amount", 1)

        if isinstance(amount, bool) or not isinstance(
            amount, (int, float)
        ):
            return build_result(
                False,
                error="Increment amount must be a number.",
                activity_key=self.activity_key,
            )

        if isinstance(amount, float) and not math.isfinite(amount):
            return build_result(
                False,
                error="Increment amount must be a finite number.",
                activity_key=self.activity_key,
            )

        if amount <= 0:
            return build_result(
                False,
                error="Increment amount must be greater than zero.",
                activity_key=self.activity_key,
            )

        # ---------------------------------------------------------
        # 3. Get workflow variables
        # ---------------------------------------------------------

        variables = context.get("variables")

        if not isinstance(variables, dict):
            return build_result(
                False,
                error="Workflow variable context is not available.",
                activity_key=self.activity_key,
            )

        # ---------------------------------------------------------
        # 4. Check variable exists
        # ---------------------------------------------------------

        if name not in variables:
            return build_result(
                False,
                error=(
                    f"Variable '{name}' has not been declared. "
                    "Declare the variable before using Increment Variable."
                ),
                activity_key=self.activity_key,
            )

        # ---------------------------------------------------------
        # 5. Validate existing variable value
        # ---------------------------------------------------------

        old_value = variables[name]

        if isinstance(old_value, bool) or not isinstance(
            old_value, (int, float)
        ):
            return build_result(
                False,
                error=(
                    f"Variable '{name}' must contain a numeric value "
                    "to perform increment operation."
                ),
                activity_key=self.activity_key,
            )

        if isinstance(old_value, float) and not math.isfinite(old_value):
            return build_result(
                False,
                error=f"Variable '{name}' must contain a finite number.",
                activity_key=self.activity_key,
            )

        # ---------------------------------------------------------
        # 6. Perform increment
        # ---------------------------------------------------------

        new_value = old_value + amount

        if isinstance(new_value, float) and not math.isfinite(new_value):
            return build_result(
                False,
                error="Increment operation resulted in a non-finite number.",
                activity_key=self.activity_key,
            )

        # ---------------------------------------------------------
        # 7. Return result
        # ---------------------------------------------------------

        return build_result(
            True,
            data={
                "name": name,
                "old_value": old_value,
                "increment_by": amount,
                "value": new_value,
                "status": "UPDATED",
            },
            activity_key=self.activity_key,
        )
