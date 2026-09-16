"""
Browser Type Activity.

Types text into an element in an existing browser session.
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


def _as_bool(
    value: Any,
    *,
    field_name: str,
) -> bool:
    """Convert a value to a boolean."""

    if isinstance(value, bool):
        return value

    if isinstance(value, int) and value in (0, 1):
        return bool(value)

    if isinstance(value, str):

        normalized = value.strip().lower()

        if normalized in {
            "true",
            "1",
            "yes",
            "y",
            "on",
        }:
            return True

        if normalized in {
            "false",
            "0",
            "no",
            "n",
            "off",
        }:
            return False

    raise ValueError(
        f"{field_name} must be a boolean"
    )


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


def _validate_text(
    value: Any,
) -> str:
    """Validate text input."""

    if not isinstance(value, str):
        raise ValueError(
            "text is required and must be a string"
        )

    return value


class BrowserTypeActivity(BaseActivity):
    """
    Type text into an existing browser session.

    The browser session must have been created by
    ``browser_open`` in the same workflow execution.

    Example:

        {
            "session_id": "browser_...",
            "selector": "#username",
            "text": "tomsmith"
        }

    The session ID can also be passed as:

        {{open_browser_1.data.session_id}}
    """

    activity_key = "browser_type"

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

            # -------------------------------------------------
            # Selector
            # -------------------------------------------------

            selector = _validate_selector(
                payload.get("selector")
            )

            # -------------------------------------------------
            # Text
            # -------------------------------------------------

            text = _validate_text(
                payload.get("text")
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
            # Clear before type
            # -------------------------------------------------

            clear_before_type = _as_bool(
                payload.get(
                    "clear_before_type",
                    True,
                ),
                field_name="clear_before_type",
            )

            # -------------------------------------------------
            # Execution ownership
            # -------------------------------------------------

            execution_id = context.get(
                "__execution_id"
            )

            session = (
                browser_session_manager.get_session(
                    session_id.strip(),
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
            # Type text
            # -------------------------------------------------

            if clear_before_type:
                await locator.fill(
                    text,
                    **(
                        {"timeout": timeout_ms}
                        if timeout_ms is not None
                        else {}
                    ),
                )

            else:
                await locator.press_sequentially(
                    text,
                    **(
                        {"timeout": timeout_ms}
                        if timeout_ms is not None
                        else {}
                    ),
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
                    "status": "TYPED",
                    "text_length": len(text),
                    "clear_before_type": (
                        clear_before_type
                    ),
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
                    "Failed to type text into "
                    f"browser element: {exc}"
                ),
                activity_key=(
                    self.activity_key
                ),
            )