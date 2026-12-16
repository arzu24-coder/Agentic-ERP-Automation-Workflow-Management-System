
"""Get Variable workflow activity."""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result


class GetVariableActivity(BaseActivity):
    """Return the current value of an existing workflow variable."""

    activity_key = "get_variable"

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
                error=f"Variable '{name}' has not been declared.",
                activity_key=self.activity_key,
            )

        return build_result(
            True,
            data={
                "name": name,
                "value": variables[name],
            },
            activity_key=self.activity_key,
        )
