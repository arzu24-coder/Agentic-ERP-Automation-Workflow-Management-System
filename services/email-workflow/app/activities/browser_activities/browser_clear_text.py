"""
Browser Clear Text Activity.

Clears the current value/text from an element in an
existing browser session.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager


MIN_TIMEOUT_MS = 1_000
MAX_TIMEOUT_MS = 300_000


def _as_int(
    value: Any,
    *,
    field_name: str,
) -> int:
    """Convert a value to an integer."""

    if isinstance(value, bool):
        raise ValueError(
            f"{field_name} must be an integer"
        )

    try:
        return int(value)

    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{field_name} must be an integer"
        ) from exc


def _validate_selector(
    value: Any,
) -> str:
    """Validate the target selector."""

    if (
        not isinstance(value, str)
        or not value.strip()
    ):
        raise ValueError(
            "selector is required and must be "
            "a non-empty string"
        )

    return value.strip()


class BrowserClearTextActivity(BaseActivity):
    """
    Clear text/value from an element in an existing
    browser session.

    The browser session must have been created by
    ``browser_open`` in the same workflow execution.

    Example:

        {
            "session_id": "browser_...",
            "selector": "#username"
        }

    The session ID can also be passed as:

        {{open_browser_1.data.session_id}}
    """

    activity_key = "browser_clear_text"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:

        # -----------------------------------------------------
        # Merge config and input data
        # -----------------------------------------------------

        payload = {
            **config,
            **input_data,
        }

        try:
            # -------------------------------------------------
            # Session ID
            # -------------------------------------------------

            session_id = payload.get(
                "session_id"
            )

            if (
                not isinstance(session_id, str)
                or not session_id.strip()
            ):
                raise ValueError(
                    "session_id is required. "
                    "Use the session_id returned "
                    "by browser_open."
                )

            session_id = session_id.strip()

            # -------------------------------------------------
            # Selector
            # -------------------------------------------------

            selector = _validate_selector(
                payload.get("selector")
            )

            # -------------------------------------------------
            # Timeout
            # -------------------------------------------------

            timeout_value = payload.get(
                "timeout"
            )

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

            execution_id = context.get(
                "__execution_id"
            )

            session = (
                browser_session_manager.get_session(
                    session_id,
                    execution_id=execution_id,
                )
            )

            # -------------------------------------------------
            # Locator
            # -------------------------------------------------

            locator = (
                session.page
                .locator(selector)
                .first
            )

            # -------------------------------------------------
            # Clear text
            # -------------------------------------------------

            clear_kwargs: dict[str, Any] = {}

            if timeout_ms is not None:
                clear_kwargs["timeout"] = timeout_ms

            await locator.clear(
                **clear_kwargs
            )

            # -------------------------------------------------
            # Result
            # -------------------------------------------------

            return build_result(
                True,
                data={
                    "session_id": (
                        session.session_id
                    ),
                    "selector": selector,
                    "status": "CLEARED",
                    "url": session.page.url,
                    "title": (
                        await session.page.title()
                    ),
                },
                activity_key=(
                    self.activity_key
                ),
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    "Failed to clear browser "
                    f"element: {exc}"
                ),
                activity_key=(
                    self.activity_key
                ),
            )