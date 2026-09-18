"""Take screenshots from an existing Playwright browser session."""

from __future__ import annotations

import os
from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager


MIN_TIMEOUT_MS = 1_000
MAX_TIMEOUT_MS = 300_000

SUPPORTED_SCREENSHOT_TYPES = {
    "page",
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

            session_id = _validate_required_string(
                payload.get("session_id"),
                field_name="session_id",
            )

            # -------------------------------------------------
            # Screenshot type
            # -------------------------------------------------

            screenshot_type = payload.get(
                "screenshot_type",
                "page",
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

                selector = _validate_required_string(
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

            file_path = _validate_required_string(
                payload.get("file_path"),
                field_name="file_path",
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
            # Full page
            # -------------------------------------------------

            full_page = _as_bool(
                payload.get(
                    "full_page",
                    False,
                ),
                field_name="full_page",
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

                locator = session.page.locator(
                    selector
                ).first

                screenshot_kwargs = {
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

                screenshot_kwargs = {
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