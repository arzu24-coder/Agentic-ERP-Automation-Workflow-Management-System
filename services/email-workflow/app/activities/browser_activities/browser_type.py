"""
Browser Type Activity.

Types text into an element in an existing browser session.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager
from app.utils.input_normalizer import (
    normalize_bool,
    normalize_required_string,
    normalize_selector,
    normalize_session_id,
    normalize_timeout,
)


DEFAULT_CLEAR_BEFORE_TYPE = True


class BrowserTypeActivity(BaseActivity):
    """
    Type text into an existing browser session.

    The browser session must have been created by
    ``browser_open`` in the same workflow execution.

    Example:

        {
            "session_id": "browser_...",
            "selector": "#username",
            "text": "tomsmith"
        }

    The session ID can also be passed as:

        {{open_browser_1.data.session_id}}
    """

    activity_key = "browser_type"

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
            # Text
            # -------------------------------------------------
            #
            # Text is required and must remain a string.
            # Do not use normalize_required_string here because
            # empty string behavior is different from selector.
            # -------------------------------------------------

            if not isinstance(
                payload.get("text"),
                str,
            ):
                raise ValueError(
                    "text is required and must be a string"
                )

            text = payload.get("text")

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
            # Clear Before Type
            # -------------------------------------------------

            clear_before_type = normalize_bool(
                payload.get(
                    "clear_before_type"
                ),
                field_name="clear_before_type",
                default=DEFAULT_CLEAR_BEFORE_TYPE,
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
            # Locator
            # -------------------------------------------------

            locator = (
                session.page
                .locator(selector)
                .first
            )

            # -------------------------------------------------
            # Type text
            # -------------------------------------------------

            type_kwargs: dict[str, Any] = {}

            if timeout_ms is not None:
                type_kwargs["timeout"] = timeout_ms

            if clear_before_type:

                await locator.fill(
                    text,
                    **type_kwargs,
                )

            else:

                await locator.press_sequentially(
                    text,
                    **type_kwargs,
                )

            # -------------------------------------------------
            # Result
            # -------------------------------------------------

            return build_result(
                True,
                data={
                    "session_id": session.session_id,
                    "selector": selector,
                    "status": "TYPED",
                    "text_length": len(text),
                    "clear_before_type": (
                        clear_before_type
                    ),
                    "url": session.page.url,
                    "title": (
                        await session.page.title()
                    ),
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    "Failed to type text into "
                    f"browser element: {exc}"
                ),
                activity_key=self.activity_key,
            )