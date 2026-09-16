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


DEFAULT_BROWSER = "chromium"
DEFAULT_HEADLESS = True
DEFAULT_VIEWPORT_WIDTH = 1280
DEFAULT_VIEWPORT_HEIGHT = 720
DEFAULT_TIMEOUT_MS = 30_000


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


class BrowserOpenActivity(BaseActivity):
    """Launch a browser session for downstream browser activities.

    This activity deliberately does not navigate, click, type, or close the
    browser. It only creates the browser/context/page session and returns a
    serializable session ID.
    """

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

            browser_name = str(
                payload.get(
                    "browser",
                    DEFAULT_BROWSER,
                )
            ).strip().lower()

            headless = _as_bool(
                payload.get(
                    "headless",
                    DEFAULT_HEADLESS,
                ),
                field_name="headless",
            )

            viewport_width = _as_int(
                payload.get(
                    "viewport_width",
                    DEFAULT_VIEWPORT_WIDTH,
                ),
                field_name="viewport_width",
            )

            viewport_height = _as_int(
                payload.get(
                    "viewport_height",
                    DEFAULT_VIEWPORT_HEIGHT,
                ),
                field_name="viewport_height",
            )

            timeout_ms = _as_int(
                payload.get(
                    "timeout",
                    DEFAULT_TIMEOUT_MS,
                ),
                field_name="timeout",
            )

            execution_id = context.get(
                "__execution_id"
            )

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