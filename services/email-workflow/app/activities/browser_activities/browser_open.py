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
    normalize_int,
)


DEFAULT_BROWSER = "chromium"
DEFAULT_HEADLESS = True
DEFAULT_VIEWPORT_WIDTH = 1280
DEFAULT_VIEWPORT_HEIGHT = 720
DEFAULT_TIMEOUT_MS = 30_000

MIN_VIEWPORT_WIDTH = 320
MAX_VIEWPORT_WIDTH = 7680

MIN_VIEWPORT_HEIGHT = 240
MAX_VIEWPORT_HEIGHT = 4320

MIN_TIMEOUT_MS = 1_000
MAX_TIMEOUT_MS = 300_000


def _as_bool(
    value: Any,
    *,
    field_name: str,
) -> bool:
    """
    Normalize a value to boolean.

    Supports values coming from frontend such as:

        true
        false
        "true"
        "false"
        1
        0
        "1"
        "0"
        null is NOT converted here because the caller
        supplies the default before calling this function.
    """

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

            browser_value = payload.get(
                "browser"
            )

            if browser_value is None:
                browser_name = DEFAULT_BROWSER

            else:
                browser_name = str(
                    browser_value
                ).strip().lower()

                if not browser_name:
                    browser_name = DEFAULT_BROWSER

            # =================================================
            # Headless
            # =================================================

            headless_value = payload.get(
                "headless"
            )

            if headless_value is None:
                headless = DEFAULT_HEADLESS

            else:
                headless = _as_bool(
                    headless_value,
                    field_name="headless",
                )

            # =================================================
            # Viewport Width
            # =================================================

            viewport_width = normalize_int(
                payload.get(
                    "viewport_width"
                ),
                field_name="viewport_width",
                default=DEFAULT_VIEWPORT_WIDTH,
                minimum=MIN_VIEWPORT_WIDTH,
                maximum=MAX_VIEWPORT_WIDTH,
            )

            # =================================================
            # Viewport Height
            # =================================================

            viewport_height = normalize_int(
                payload.get(
                    "viewport_height"
                ),
                field_name="viewport_height",
                default=DEFAULT_VIEWPORT_HEIGHT,
                minimum=MIN_VIEWPORT_HEIGHT,
                maximum=MAX_VIEWPORT_HEIGHT,
            )

            # =================================================
            # Timeout
            # =================================================

            timeout_ms = normalize_int(
                payload.get(
                    "timeout"
                ),
                field_name="timeout",
                default=DEFAULT_TIMEOUT_MS,
                minimum=MIN_TIMEOUT_MS,
                maximum=MAX_TIMEOUT_MS,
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