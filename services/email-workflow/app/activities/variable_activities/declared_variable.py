"""Declared Variable workflow activity."""

from __future__ import annotations

import json
import re
from typing import Any

from app.activities.base import BaseActivity, build_result


_INTEGER_PATTERN = re.compile(r"^-?(0|[1-9]\d*)$")
_FLOAT_PATTERN = re.compile(
    r"^-?(?:0|[1-9]\d*)\.\d+$"
)


class DeclaredVariableActivity(BaseActivity):
    """Declare workflow variables for downstream activities.

    The frontend sends only:

        {
            "variables": [
                {
                    "name": "employee_name",
                    "value": "Neeraj"
                },
                {
                    "name": "employee_id",
                    "value": "101"
                }
            ]
        }

    Variable types are determined by the backend.
    """

    activity_key = "declared_variable"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:

        payload = {
            **config,
            **input_data,
        }

        variables = payload.get("variables")

        if not isinstance(variables, list):
            return build_result(
                False,
                error="declared_variable requires 'variables' to be a list.",
                activity_key=self.activity_key,
            )

        if not variables:
            return build_result(
                False,
                error="At least one variable must be declared.",
                activity_key=self.activity_key,
            )

        declared_variables: dict[str, Any] = {}

        for index, variable in enumerate(variables):

            if not isinstance(variable, dict):
                return build_result(
                    False,
                    error=(
                        f"Variable at index {index} must be an object "
                        "containing 'name' and 'value'."
                    ),
                    activity_key=self.activity_key,
                )

            name = variable.get("name")

            if not isinstance(name, str):
                return build_result(
                    False,
                    error=(
                        f"Variable name at index {index} "
                        "must be a string."
                    ),
                    activity_key=self.activity_key,
                )

            name = name.strip()

            if not name:
                return build_result(
                    False,
                    error=(
                        f"Variable name at index {index} "
                        "cannot be empty."
                    ),
                    activity_key=self.activity_key,
                )

            if name in declared_variables:
                return build_result(
                    False,
                    error=(
                        f"Duplicate variable name '{name}'. "
                        "Variable names must be unique."
                    ),
                    activity_key=self.activity_key,
                )

            if "value" not in variable:
                return build_result(
                    False,
                    error=(
                        f"Variable '{name}' is missing the "
                        "'value' field."
                    ),
                    activity_key=self.activity_key,
                )

            raw_value = variable.get("value")

            declared_variables[name] = (
                self._normalize_value(raw_value)
            )

        return build_result(
            True,
            data={
                "variables": declared_variables,
            },
            activity_key=self.activity_key,
        )

    @classmethod
    def _normalize_value(cls, value: Any) -> Any:
        """Convert frontend values into backend Python types.

        Examples:

            "true"       -> True
            "false"      -> False
            "101"        -> 101
            "10.5"       -> 10.5
            "hello"      -> "hello"
            "null"       -> None
            "[1, 2]"     -> [1, 2]
            '{"a": 1}'   -> {"a": 1}

        Existing non-string Python values are preserved.
        """

        if not isinstance(value, str):
            return value

        value = value.strip()

        # Keep an explicitly empty value as a string.
        if value == "":
            return ""

        # Boolean
        lowered = value.lower()

        if lowered == "true":
            return True

        if lowered == "false":
            return False

        # Null
        if lowered == "null":
            return None

        # Integer
        #
        # Leading-zero values such as "00123" remain strings.
        if _INTEGER_PATTERN.fullmatch(value):
            try:
                return int(value)
            except ValueError:
                pass

        # Float
        if _FLOAT_PATTERN.fullmatch(value):
            try:
                return float(value)
            except ValueError:
                pass

        # JSON object / array
        #
        # This allows:
        #
        # {"department": "IT"}
        # [1, 2, 3]
        #
        if value.startswith("{") or value.startswith("["):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                # Not valid JSON, so treat it as a normal string.
                pass

        return value