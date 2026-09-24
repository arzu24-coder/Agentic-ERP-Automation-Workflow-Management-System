"""Click an element in an existing browser session."""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager

from app.utils.input_normalizer import (
    normalize_bool,
    normalize_button,
    normalize_int,
    normalize_selector,
    normalize_session_id,
    normalize_timeout,
)


DEFAULT_CLICK_COUNT = 1
MIN_CLICK_COUNT = 1
MAX_CLICK_COUNT = 10
DEFAULT_FORCE = False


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

            session_id = normalize_session_id(
                payload.get("session_id")
            )

            # -------------------------------------------------
            # Selector
            # -------------------------------------------------

            selector = normalize_selector(
                payload.get("selector")
            )

            # -------------------------------------------------
            # Timeout
            # -------------------------------------------------

            timeout_ms = normalize_timeout(
                payload.get("timeout"),
                field_name="timeout",
                default=None,
            )

            # -------------------------------------------------
            # Mouse button
            # -------------------------------------------------

            button = normalize_button(
                payload.get("button"),
                default="left",
            )

            # -------------------------------------------------
            # Click count
            # -------------------------------------------------

            click_count = normalize_int(
                payload.get("click_count"),
                field_name="click_count",
                default=DEFAULT_CLICK_COUNT,
                minimum=MIN_CLICK_COUNT,
                maximum=MAX_CLICK_COUNT,
            )

            # -------------------------------------------------
            # Force
            # -------------------------------------------------

            force = normalize_bool(
                payload.get("force"),
                field_name="force",
                default=DEFAULT_FORCE,
            )


            # -------------------------------------------------
            # Execution ownership
            # -------------------------------------------------

            execution_id = context.get(
                "__execution_id"
            )

            # =================================================
            # Get browser session
            # =================================================

            session = browser_session_manager.get_session(
                session_id,
                execution_id=execution_id,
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

            click_kwargs = {
                "button": button,
                "click_count": click_count,
                "force": force,
            }

            if timeout_ms is not None:
                click_kwargs["timeout"] = timeout_ms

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