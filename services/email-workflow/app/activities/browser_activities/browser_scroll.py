"""Scroll the current browser page or scroll to an element."""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager
from app.utils.input_normalizer import (
    normalize_int,
    normalize_required_string,
    normalize_selector,
    normalize_session_id,
    normalize_timeout,
)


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

DEFAULT_MODE = "pixels"
DEFAULT_DIRECTION = "down"
DEFAULT_AMOUNT = 500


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

            session_id = normalize_session_id(
                payload.get("session_id")
            )

            # -------------------------------------------------
            # Mode
            # -------------------------------------------------

            mode = normalize_required_string(
                payload.get("mode", DEFAULT_MODE),
                field_name="mode",
            ).lower()

            if mode not in SUPPORTED_MODES:
                raise ValueError(
                    "mode must be one of: "
                    "pixels, element"
                )

            # -------------------------------------------------
            # Timeout
            #
            # No activity-level default.
            # If omitted, browser/session default is used.
            # -------------------------------------------------

            timeout_ms = normalize_timeout(
                payload.get("timeout"),
                field_name="timeout",
                default=None,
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

                selector = normalize_selector(
                    payload.get("selector")
                )

                locator = (
                    session.page
                    .locator(selector)
                    .first
                )

                scroll_kwargs: dict[str, Any] = {}

                if timeout_ms is not None:
                    scroll_kwargs["timeout"] = (
                        timeout_ms
                    )

                await locator.scroll_into_view_if_needed(
                    **scroll_kwargs
                )

                return build_result(
                    True,
                    data={
                        "session_id": session.session_id,
                        "mode": "element",
                        "selector": selector,
                        "url": session.page.url,
                        "title": (
                            await session.page.title()
                        ),
                        "status": (
                            "SCROLLED_TO_ELEMENT"
                        ),
                    },
                    activity_key=self.activity_key,
                )

            # -------------------------------------------------
            # Pixel scrolling
            # -------------------------------------------------

            direction = normalize_required_string(
                payload.get(
                    "direction",
                    DEFAULT_DIRECTION,
                ),
                field_name="direction",
            ).lower()

            if direction not in SUPPORTED_DIRECTIONS:
                raise ValueError(
                    "direction must be one of: "
                    "up, down, left, right"
                )

            # -------------------------------------------------
            # Amount
            # -------------------------------------------------

            amount = normalize_int(
                payload.get(
                    "amount",
                    DEFAULT_AMOUNT,
                ),
                field_name="amount",
                minimum=MIN_SCROLL_AMOUNT,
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

            scroll_position = (
                await session.page.evaluate(
                    """
                    () => ({
                        x: window.scrollX,
                        y: window.scrollY,
                        document_width:
                            document.documentElement
                                .scrollWidth,
                        document_height:
                            document.documentElement
                                .scrollHeight,
                        viewport_width:
                            window.innerWidth,
                        viewport_height:
                            window.innerHeight
                    })
                    """
                )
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
                    "scroll_position": (
                        scroll_position
                    ),
                    "url": session.page.url,
                    "title": (
                        await session.page.title()
                    ),
                    "status": "SCROLLED",
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to scroll browser page: "
                    f"{exc}"
                ),
                activity_key=self.activity_key,
            )