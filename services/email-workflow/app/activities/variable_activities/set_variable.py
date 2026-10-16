
"""Set Variable workflow activity."""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result


class SetVariableActivity(BaseActivity):
    """Set the value of an existing workflow variable."""

    activity_key = "set_variable"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}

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

        if "value" not in payload:
            return build_result(
                False,
                error=f"Variable '{name}' is missing the value.",
                activity_key=self.activity_key,
            )

        variables = context.get("variables")

        if not isinstance(variables, dict):
            return build_result(
                False,
                error="Workflow variable context is not available.",
                activity_key=self.activity_key,
            )

        if name not in variables:
            return build_result(
                False,
                error=(
                    f"Variable '{name}' has not been declared. "
                    "Declare the variable before using Set Variable."
                ),
                activity_key=self.activity_key,
            )

        old_value = variables[name]
        new_value = payload["value"]

        return build_result(
            True,
            data={
                "name": name,
                "old_value": old_value,
                "value": new_value,
                "status": "UPDATED",
            },
            activity_key=self.activity_key,
        )
