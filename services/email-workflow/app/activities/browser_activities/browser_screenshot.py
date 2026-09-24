"""Take screenshots from an existing Playwright browser session."""

from __future__ import annotations

import os
from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager
from app.utils.input_normalizer import (
    normalize_bool,
    normalize_required_string,
    normalize_session_id,
    normalize_timeout,
)


SUPPORTED_SCREENSHOT_TYPES = {
    "page",
    "element",
}

DEFAULT_SCREENSHOT_TYPE = "page"
DEFAULT_TIMEOUT_MS = None
DEFAULT_FULL_PAGE = False


class BrowserScreenshotActivity(BaseActivity):
    """
    Capture a screenshot from an existing browser session.

    Page screenshot:

        {
            "session_id": "{{open_browser_1.data.session_id}}",
            "file_path": "/shared/browser_files/page.png"
        }

    Element screenshot:

        {
            "session_id": "{{open_browser_1.data.session_id}}",
            "screenshot_type": "element",
            "selector": "#login",
            "file_path": "/shared/browser_files/login.png"
        }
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
            # Session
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
            # Selector for element screenshot
            # -------------------------------------------------

            selector = payload.get(
                "selector"
            )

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

            # -------------------------------------------------
            # Destination
            # -------------------------------------------------

            file_path = normalize_required_string(
                payload.get("file_path"),
                field_name="file_path",
            )

            # -------------------------------------------------
            # Timeout
            #
            # Existing default = None.
            # Preserve existing behavior.
            # -------------------------------------------------

            timeout_ms = normalize_timeout(
                payload.get("timeout"),
                field_name="timeout",
                default=DEFAULT_TIMEOUT_MS,
            )

            # -------------------------------------------------
            # Full page
            #
            # Existing default = False.
            # -------------------------------------------------

            full_page = normalize_bool(
                payload.get("full_page"),
                field_name="full_page",
                default=DEFAULT_FULL_PAGE,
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
            # Create destination directory
            # -------------------------------------------------

            directory = os.path.dirname(
                os.path.abspath(file_path)
            )

            if directory:
                os.makedirs(
                    directory,
                    exist_ok=True,
                )

            # -------------------------------------------------
            # Screenshot
            # -------------------------------------------------

            if screenshot_type == "element":

                locator = (
                    session.page
                    .locator(selector)
                    .first
                )

                screenshot_kwargs: dict[str, Any] = {
                    "path": file_path,
                }

                if timeout_ms is not None:
                    screenshot_kwargs[
                        "timeout"
                    ] = timeout_ms

                await locator.screenshot(
                    **screenshot_kwargs
                )

            else:

                screenshot_kwargs: dict[str, Any] = {
                    "path": file_path,
                    "full_page": full_page,
                }

                if timeout_ms is not None:
                    screenshot_kwargs[
                        "timeout"
                    ] = timeout_ms

                await session.page.screenshot(
                    **screenshot_kwargs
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
                    "file_name": os.path.basename(
                        file_path
                    ),
                    "file_size": os.path.getsize(
                        file_path
                    ),
                    "full_page": (
                        full_page
                        if screenshot_type == "page"
                        else False
                    ),
                    "url": session.page.url,
                    "title": (
                        await session.page.title()
                    ),
                    "status": "SCREENSHOT_TAKEN",
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to take screenshot: "
                    f"{exc}"
                ),
                activity_key=self.activity_key,
            )