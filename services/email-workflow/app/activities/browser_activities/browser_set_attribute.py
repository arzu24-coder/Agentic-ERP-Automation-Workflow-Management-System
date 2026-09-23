"""Browser Set Attribute Activity.

Sets an HTML attribute on an element in an existing browser session.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager


MIN_TIMEOUT_MS = 1_000
MAX_TIMEOUT_MS = 300_000


def _as_int(value: Any, *, field_name: str) -> int:
    """Convert a value to an integer."""

    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer")

    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be an integer") from exc


def _validate_required_string(value: Any, *, field_name: str) -> str:
    """Validate a required non-empty string."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"{field_name} is required and must be a non-empty string"
        )

    return value.strip()


class BrowserSetAttributeActivity(BaseActivity):
    """Set an HTML attribute on an element in the current page.

    The browser session is normally injected automatically by the
    Temporal workflow runtime. Explicit session_id values remain
    supported for backward compatibility.

    Example:
        {
            "session_id": "browser_...",
            "selector": "#username",
            "attribute": "data-test-id",
            "value": "username-field"
        }
    """

    activity_key = "browser_set_attribute"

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
            # -------------------------------------------------
            # Session ID
            # -------------------------------------------------
            session_id = _validate_required_string(
                payload.get("session_id"),
                field_name="session_id",
            )

            # -------------------------------------------------
            # Selector
            # -------------------------------------------------
            selector = _validate_required_string(
                payload.get("selector"),
                field_name="selector",
            )

            # -------------------------------------------------
            # Attribute name
            # -------------------------------------------------
            attribute = _validate_required_string(
                payload.get("attribute"),
                field_name="attribute",
            )

            # -------------------------------------------------
            # Attribute value
            # -------------------------------------------------
            if "value" not in payload or payload.get("value") is None:
                raise ValueError(
                    "value is required and must not be null"
                )

            value = payload.get("value")

            if not isinstance(value, str):
                value = str(value)

            # -------------------------------------------------
            # Timeout
            # -------------------------------------------------
            timeout_value = payload.get("timeout")
            timeout_ms: int | None = None

            if timeout_value is not None:
                timeout_ms = _as_int(
                    timeout_value,
                    field_name="timeout",
                )

                if (
                    timeout_ms < MIN_TIMEOUT_MS
                    or timeout_ms > MAX_TIMEOUT_MS
                ):
                    raise ValueError(
                        "timeout must be between "
                        "1000 and 300000 milliseconds"
                    )

            # -------------------------------------------------
            # Execution ownership
            # -------------------------------------------------
            execution_id = context.get("__execution_id")

            session = browser_session_manager.get_session(
                session_id,
                execution_id=execution_id,
            )

            # -------------------------------------------------
            # Locate element
            # -------------------------------------------------
            locator = session.page.locator(selector).first

            if timeout_ms is None:
                await locator.wait_for(state="attached")
            else:
                await locator.wait_for(
                    state="attached",
                    timeout=timeout_ms,
                )

            # -------------------------------------------------
            # Set attribute
            # -------------------------------------------------
            await locator.evaluate(
                """(element, args) => {
                    element.setAttribute(args.attribute, args.value);
                }""",
                {
                    "attribute": attribute,
                    "value": value,
                },
            )

            # -------------------------------------------------
            # Read it back to verify
            # -------------------------------------------------
            if timeout_ms is None:
                updated_value = await locator.get_attribute(
                    attribute
                )
            else:
                updated_value = await locator.get_attribute(
                    attribute,
                    timeout=timeout_ms,
                )

            return build_result(
                True,
                data={
                    "session_id": session.session_id,
                    "selector": selector,
                    "attribute": attribute,
                    "value": updated_value,
                    "status": "ATTRIBUTE_SET",
                    "url": session.page.url,
                    "title": await session.page.title(),
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:
            return build_result(
                False,
                error=(
                    "Failed to set browser element "
                    f"attribute: {exc}"
                ),
                activity_key=self.activity_key,
            )