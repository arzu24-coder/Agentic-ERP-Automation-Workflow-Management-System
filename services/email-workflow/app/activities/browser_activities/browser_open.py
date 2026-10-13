"""Open Browser workflow activity."""

from __future__ import annotations

from typing import Any

from app.activities.base import (
    BaseActivity,
    build_result,
)
from app.services.browser import (
    browser_session_manager,
)
from app.utils.input_normalizer import (
    normalize_browser,
    normalize_headless,
    normalize_viewport_width,
    normalize_viewport_height,
    normalize_timeout,
)


DEFAULT_BROWSER = "chromium"
DEFAULT_HEADLESS = False
DEFAULT_VIEWPORT_WIDTH = 1280
DEFAULT_VIEWPORT_HEIGHT = 720
DEFAULT_TIMEOUT_MS = 30_000


class BrowserOpenActivity(
    BaseActivity
):

    activity_key = "browser_open"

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

            # =================================================
            # Browser
            # =================================================

            browser_name = normalize_browser(
                payload.get("browser"),
                default=DEFAULT_BROWSER,
            )

            # =================================================
            # Headless
            # =================================================

            headless = normalize_headless(
                payload.get("headless"),
                default=DEFAULT_HEADLESS,
            )

            # =================================================
            # Viewport Width
            # =================================================

            viewport_width = normalize_viewport_width(
                payload.get("viewport_width"),
                default=DEFAULT_VIEWPORT_WIDTH,
            )


            # =================================================
            # Viewport Height
            # =================================================

            viewport_height = normalize_viewport_height(
                payload.get("viewport_height"),
                default=DEFAULT_VIEWPORT_HEIGHT,
            )

            # =================================================
            # Timeout
            # =================================================

            timeout_ms = normalize_timeout(
                payload.get("timeout"),
                field_name="timeout",
                default=DEFAULT_TIMEOUT_MS,
            )

            # =================================================
            # Temporal Execution Ownership
            # =================================================

            execution_id = context.get(
                "__execution_id"
            )

            # =================================================
            # Create Browser Session
            # =================================================

            session = (
                await browser_session_manager.create_session(
                    execution_id=execution_id,
                    browser_name=browser_name,
                    headless=headless,
                    viewport_width=viewport_width,
                    viewport_height=viewport_height,
                    timeout_ms=timeout_ms,
                )
            )

            # =================================================
            # Success Response
            # =================================================

            return build_result(
                True,
                data={
                    "session_id": session.session_id,
                    "browser": session.browser_name,
                    "headless": session.headless,
                    "viewport": {
                        "width": viewport_width,
                        "height": viewport_height,
                    },
                    "timeout": session.timeout_ms,
                    "url": session.page.url,
                    "title": await session.page.title(),
                    "status": "OPEN",
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to open browser: {exc}"
                ),
                activity_key=self.activity_key,
            )