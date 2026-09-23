"""Browser Select Dropdown Activity.

Selects one or more options from an HTML <select> element in an
existing browser session.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager


MIN_TIMEOUT_MS = 1_000
MAX_TIMEOUT_MS = 300_000
VALID_SELECTION_TYPES = {"value", "label", "index"}


def _as_int(value: Any, *, field_name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer")

    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be an integer") from exc


def _validate_required_string(value: Any, *, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"{field_name} is required and must be a non-empty string"
        )

    return value.strip()


class BrowserSelectDropdownActivity(BaseActivity):
    """Select an option from a native HTML select element."""

    activity_key = "browser_select_dropdown"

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

        try:
            # Session ID is injected by the workflow runtime.
            session_id = _validate_required_string(
                payload.get("session_id"),
                field_name="session_id",
            )

            selector = _validate_required_string(
                payload.get("selector"),
                field_name="selector",
            )

            select_by = _validate_required_string(
                payload.get("select_by", "value"),
                field_name="select_by",
            ).lower()

            if select_by not in VALID_SELECTION_TYPES:
                raise ValueError(
                    "select_by must be one of: value, label, index"
                )

            timeout_value = payload.get("timeout")
            timeout_ms: int | None = None

            if timeout_value is not None:
                timeout_ms = _as_int(
                    timeout_value,
                    field_name="timeout",
                )

                if not MIN_TIMEOUT_MS <= timeout_ms <= MAX_TIMEOUT_MS:
                    raise ValueError(
                        "timeout must be between "
                        "1000 and 300000 milliseconds"
                    )

            execution_id = context.get("__execution_id")

            session = browser_session_manager.get_session(
                session_id,
                execution_id=execution_id,
            )

            locator = session.page.locator(selector).first

            if timeout_ms is None:
                await locator.wait_for(state="attached")
            else:
                await locator.wait_for(
                    state="attached",
                    timeout=timeout_ms,
                )

            if select_by in {"value", "label"}:
                option = _validate_required_string(
                    payload.get("option"),
                    field_name="option",
                )

                if select_by == "value":
                    kwargs = {"value": option}
                else:
                    kwargs = {"label": option}

            else:
                index = payload.get("index")

                if index is None:
                    raise ValueError(
                        "index is required when select_by is 'index'"
                    )

                index = _as_int(
                    index,
                    field_name="index",
                )

                if index < 0:
                    raise ValueError("index must be >= 0")

                kwargs = {"index": index}

            if timeout_ms is not None:
                kwargs["timeout"] = timeout_ms

            selected_values = await locator.select_option(
                **kwargs
            )

            selected_labels = await locator.locator(
                "option:checked"
            ).all_text_contents()

            return build_result(
                True,
                data={
                    "session_id": session.session_id,
                    "selector": selector,
                    "select_by": select_by,
                    "option": payload.get("option"),
                    "index": payload.get("index"),
                    "selected_values": selected_values,
                    "selected_labels": [
                        label.strip()
                        for label in selected_labels
                    ],
                    "status": "DROPDOWN_SELECTED",
                    "url": session.page.url,
                    "title": await session.page.title(),
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:
            return build_result(
                False,
                error=(
                    "Failed to select browser dropdown option: "
                    f"{exc}"
                ),
                activity_key=self.activity_key,
            )