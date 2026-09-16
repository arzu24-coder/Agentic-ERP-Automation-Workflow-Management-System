"""Click an element in an existing browser session."""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager


DEFAULT_CLICK_COUNT = 1

MIN_CLICK_COUNT = 1
MAX_CLICK_COUNT = 10

MIN_TIMEOUT_MS = 1_000
MAX_TIMEOUT_MS = 300_000

SUPPORTED_BUTTONS = {
    "left",
    "middle",
    "right",
}


def _as_int(
    value: Any,
    *,
    field_name: str,
) -> int:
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
    if isinstance(value, bool):
        return value

    if isinstance(value, int) and value in (
        0,
        1,
    ):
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
    if (
        not isinstance(value, str)
        or not value.strip()
    ):
        raise ValueError(
            "selector is required and must be "
            "a non-empty string"
        )

    return value.strip()


def _validate_button(
    value: Any,
) -> str:
    if not isinstance(value, str):
        raise ValueError(
            "button must be a string"
        )

    button = value.strip().lower()

    if button not in SUPPORTED_BUTTONS:
        raise ValueError(
            "button must be one of: "
            "left, middle, right"
        )

    return button


class BrowserClickActivity(BaseActivity):
    """Click an element using a Playwright selector.

    The browser session must have been created by
    ``browser_open`` in the same workflow execution.

    The session ID can normally be supplied using:

        {{open_browser_1.data.session_id}}

    Example:

        {
            "session_id": "browser_...",
            "selector": "#username"
        }
    """

    activity_key = "browser_click"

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
            # Mouse button
            # -------------------------------------------------

            button = _validate_button(
                payload.get(
                    "button",
                    "left",
                )
            )

            # -------------------------------------------------
            # Click count
            # -------------------------------------------------

            click_count = _as_int(
                payload.get(
                    "click_count",
                    DEFAULT_CLICK_COUNT,
                ),
                field_name="click_count",
            )

            if (
                click_count < MIN_CLICK_COUNT
                or click_count > MAX_CLICK_COUNT
            ):
                raise ValueError(
                    "click_count must be between "
                    "1 and 10"
                )

            # -------------------------------------------------
            # Force
            # -------------------------------------------------

            force = _as_bool(
                payload.get(
                    "force",
                    False,
                ),
                field_name="force",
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
            # Click
            # -------------------------------------------------

            click_kwargs: dict[str, Any] = {
                "button": button,
                "click_count": click_count,
                "force": force,
            }

            if timeout_ms is not None:

                click_kwargs["timeout"] = (
                    timeout_ms
                )

            await locator.click(
                **click_kwargs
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
                    "status": "CLICKED",
                    "url": session.page.url,
                    "title": (
                        await session.page.title()
                    ),
                    "button": button,
                    "click_count": click_count,
                    "force": force,
                },
                activity_key=(
                    self.activity_key
                ),
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    "Failed to click browser "
                    f"element: {exc}"
                ),
                activity_key=(
                    self.activity_key
                ),
            )