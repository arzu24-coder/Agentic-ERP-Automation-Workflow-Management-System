"""Scroll the current browser page or scroll to an element."""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager


MIN_TIMEOUT_MS = 1_000
MAX_TIMEOUT_MS = 300_000

MIN_SCROLL_AMOUNT = 1

SUPPORTED_DIRECTIONS = {
    "up",
    "down",
    "left",
    "right",
}

SUPPORTED_MODES = {
    "pixels",
    "element",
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


def _validate_required_string(
    value: Any,
    *,
    field_name: str,
) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
    ):
        raise ValueError(
            f"{field_name} is required and must be "
            "a non-empty string"
        )

    return value.strip()


class BrowserScrollActivity(BaseActivity):
    """
    Scroll an existing browser session.

    Pixel scrolling:

        {
            "session_id": "{{open_browser_1.data.session_id}}",
            "mode": "pixels",
            "direction": "down",
            "amount": 800
        }

    Scroll to element:

        {
            "session_id": "{{open_browser_1.data.session_id}}",
            "mode": "element",
            "selector": "#footer"
        }
    """

    activity_key = "browser_scroll"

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
            # Mode
            # -------------------------------------------------

            mode = payload.get(
                "mode",
                "pixels",
            )

            if not isinstance(mode, str):
                raise ValueError(
                    "mode must be a string"
                )

            mode = mode.strip().lower()

            if mode not in SUPPORTED_MODES:
                raise ValueError(
                    "mode must be one of: "
                    "pixels, element"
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
            # Scroll to element
            # -------------------------------------------------

            if mode == "element":

                selector = _validate_required_string(
                    payload.get("selector"),
                    field_name="selector",
                )

                locator = session.page.locator(
                    selector
                ).first

                if timeout_ms is None:
                    await locator.scroll_into_view_if_needed()
                else:
                    await locator.scroll_into_view_if_needed(
                        timeout=timeout_ms
                    )

                return build_result(
                    True,
                    data={
                        "session_id": session.session_id,
                        "mode": "element",
                        "selector": selector,
                        "url": session.page.url,
                        "title": await session.page.title(),
                        "status": "SCROLLED_TO_ELEMENT",
                    },
                    activity_key=self.activity_key,
                )

            # -------------------------------------------------
            # Pixel scrolling
            # -------------------------------------------------

            direction = payload.get(
                "direction",
                "down",
            )

            if not isinstance(direction, str):
                raise ValueError(
                    "direction must be a string"
                )

            direction = direction.strip().lower()

            if direction not in SUPPORTED_DIRECTIONS:
                raise ValueError(
                    "direction must be one of: "
                    "up, down, left, right"
                )

            amount = _as_int(
                payload.get(
                    "amount",
                    500,
                ),
                field_name="amount",
            )

            if amount < MIN_SCROLL_AMOUNT:
                raise ValueError(
                    "amount must be greater than 0"
                )

            # -------------------------------------------------
            # Calculate X/Y movement
            # -------------------------------------------------

            delta_x = 0
            delta_y = 0

            if direction == "down":
                delta_y = amount

            elif direction == "up":
                delta_y = -amount

            elif direction == "right":
                delta_x = amount

            elif direction == "left":
                delta_x = -amount

            # -------------------------------------------------
            # Execute JavaScript scroll
            # -------------------------------------------------

            await session.page.evaluate(
                """
                ({ deltaX, deltaY }) => {
                    window.scrollBy(deltaX, deltaY);
                }
                """,
                {
                    "deltaX": delta_x,
                    "deltaY": delta_y,
                },
            )

            # -------------------------------------------------
            # Get scroll position
            # -------------------------------------------------

            scroll_position = await session.page.evaluate(
                """
                () => ({
                    x: window.scrollX,
                    y: window.scrollY,
                    document_width: document.documentElement.scrollWidth,
                    document_height: document.documentElement.scrollHeight,
                    viewport_width: window.innerWidth,
                    viewport_height: window.innerHeight
                })
                """
            )

            # -------------------------------------------------
            # Result
            # -------------------------------------------------

            return build_result(
                True,
                data={
                    "session_id": session.session_id,
                    "mode": "pixels",
                    "direction": direction,
                    "amount": amount,
                    "scroll_position": scroll_position,
                    "url": session.page.url,
                    "title": await session.page.title(),
                    "status": "SCROLLED",
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to scroll browser page: {exc}"
                ),
                activity_key=self.activity_key,
            )