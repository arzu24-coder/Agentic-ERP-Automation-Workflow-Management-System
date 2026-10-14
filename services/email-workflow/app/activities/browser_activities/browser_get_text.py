"""
Browser Get Text Activity.

Reads the visible text from an element in an existing
browser session.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager
from app.utils.input_normalizer import (
    normalize_selector,
    normalize_session_id,
    normalize_timeout,
)


class BrowserGetTextActivity(BaseActivity):
    """
    Get visible text from an element in an existing
    browser session.

    The browser session must have been created by
    ``browser_open`` in the same workflow execution.

    Example:

        {
            "session_id": "browser_...",
            "selector": "#flash"
        }

    The session ID can also be supplied using:

        {{open_browser_1.data.session_id}}
    """

    activity_key = "browser_get_text"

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
            #
            # No default in seed.
            # If omitted, browser session default is used.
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
            # Locator
            # -------------------------------------------------

            locator = (
                session.page
                .locator(selector)
                .first
            )

            # -------------------------------------------------
            # Get visible text
            # -------------------------------------------------

            if timeout_ms is not None:
                text = await locator.inner_text(
                    timeout=timeout_ms
                )
            else:
                text = await locator.inner_text()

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
                    "status": "TEXT_RETRIEVED",
                    "text": text,
                    "text_length": len(text),
                    "url": session.page.url,
                    "title": (
                        await session.page.title()
                    ),
                },
                activity_key=(
                    self.activity_key
                ),
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    "Failed to get text from "
                    f"browser element: {exc}"
                ),
                activity_key=(
                    self.activity_key
                ),
            )