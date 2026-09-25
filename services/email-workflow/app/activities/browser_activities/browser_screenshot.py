"""Take screenshots from an existing Playwright browser session."""

from __future__ import annotations

import os
import uuid
from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager
from app.utils.input_normalizer import (
    normalize_bool,
    normalize_required_string,
    normalize_session_id,
    normalize_timeout,
)


# ---------------------------------------------------------
# Screenshot configuration
# ---------------------------------------------------------

BROWSER_SCREENSHOT_DIR = "/shared/browser_files/screenshots"

DEFAULT_SCREENSHOT_TYPE = "page"
DEFAULT_FULL_PAGE = False

SUPPORTED_SCREENSHOT_TYPES = {
    "page",
    "element",
}


class BrowserScreenshotActivity(BaseActivity):
    """
    Capture a screenshot from an existing browser session.

    Page screenshot:

        {
            "session_id": "{{open_browser_1.data.session_id}}"
        }

    Page screenshot with full page:

        {
            "session_id": "{{open_browser_1.data.session_id}}",
            "screenshot_type": "page",
            "full_page": true
        }

    Element screenshot:

        {
            "session_id": "{{open_browser_1.data.session_id}}",
            "screenshot_type": "element",
            "selector": "#login"
        }

    The screenshot file path is generated internally by the
    backend and is not required from the user.
    """

    activity_key = "browser_screenshot"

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
            # Screenshot type
            # -------------------------------------------------

            screenshot_type = payload.get(
                "screenshot_type",
                DEFAULT_SCREENSHOT_TYPE,
            )

            if screenshot_type is None:
                screenshot_type = DEFAULT_SCREENSHOT_TYPE

            if not isinstance(
                screenshot_type,
                str,
            ):
                raise ValueError(
                    "screenshot_type must be a string"
                )

            screenshot_type = (
                screenshot_type.strip().lower()
            )

            if screenshot_type not in (
                SUPPORTED_SCREENSHOT_TYPES
            ):
                raise ValueError(
                    "screenshot_type must be one of: "
                    "page, element"
                )

            # -------------------------------------------------
            # Selector
            # -------------------------------------------------

            selector = payload.get("selector")

            if screenshot_type == "element":

                selector = normalize_required_string(
                    selector,
                    field_name="selector",
                )

            elif selector is not None:

                if not isinstance(
                    selector,
                    str,
                ):
                    raise ValueError(
                        "selector must be a string"
                    )

                selector = selector.strip()

                if not selector:
                    selector = None

            # -------------------------------------------------
            # Timeout
            # -------------------------------------------------

            timeout_ms = normalize_timeout(
                payload.get("timeout"),
                field_name="timeout",
            )

            # -------------------------------------------------
            # Full page
            # -------------------------------------------------

            full_page = normalize_bool(
                payload.get(
                    "full_page",
                    DEFAULT_FULL_PAGE,
                ),
                field_name="full_page",
                default=DEFAULT_FULL_PAGE,
            )

            # -------------------------------------------------
            # Execution ownership
            # -------------------------------------------------

            execution_id = context.get(
                "__execution_id"
            )

            # -------------------------------------------------
            # Get browser session
            # -------------------------------------------------

            session = (
                browser_session_manager.get_session(
                    session_id,
                    execution_id=execution_id,
                )
            )

            # -------------------------------------------------
            # Create screenshot directory
            # -------------------------------------------------

            os.makedirs(
                BROWSER_SCREENSHOT_DIR,
                exist_ok=True,
            )

            # -------------------------------------------------
            # Generate internal file path
            # -------------------------------------------------

            unique_id = uuid.uuid4().hex

            if screenshot_type == "element":
                file_name = (
                    f"screenshot_element_{unique_id}.png"
                )
            else:
                file_name = (
                    f"screenshot_page_{unique_id}.png"
                )

            file_path = os.path.join(
                BROWSER_SCREENSHOT_DIR,
                file_name,
            )

            # -------------------------------------------------
            # Screenshot
            # -------------------------------------------------

            if screenshot_type == "element":

                locator = session.page.locator(
                    selector
                ).first

                screenshot_kwargs: dict[str, Any] = {
                    "path": file_path,
                }

                if timeout_ms is not None:
                    screenshot_kwargs["timeout"] = (
                        timeout_ms
                    )

                await locator.screenshot(
                    **screenshot_kwargs
                )

            else:

                screenshot_kwargs = {
                    "path": file_path,
                    "full_page": full_page,
                }

                if timeout_ms is not None:
                    screenshot_kwargs["timeout"] = (
                        timeout_ms
                    )

                await session.page.screenshot(
                    **screenshot_kwargs
                )

            # -------------------------------------------------
            # Verify generated file
            # -------------------------------------------------

            if not os.path.isfile(file_path):
                raise RuntimeError(
                    "Screenshot was created but the "
                    "output file could not be found."
                )

            file_size = os.path.getsize(
                file_path
            )

            # -------------------------------------------------
            # Result
            # -------------------------------------------------

            return build_result(
                True,
                data={
                    "session_id": session.session_id,
                    "screenshot_type": screenshot_type,
                    "selector": selector,
                    "file_path": file_path,
                    "file_name": file_name,
                    "file_size": file_size,
                    "full_page": (
                        full_page
                        if screenshot_type == "page"
                        else False
                    ),
                    "url": session.page.url,
                    "title": await session.page.title(),
                    "status": "SCREENSHOT_TAKEN",
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to take screenshot: {exc}"
                ),
                activity_key=self.activity_key,
            )