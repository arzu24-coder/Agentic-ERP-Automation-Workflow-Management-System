"""Double Click an element in an existing browser session."""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager

from app.utils.input_normalizer import (
    normalize_bool,
    normalize_button,
    normalize_selector,
    normalize_session_id,
    normalize_timeout,
)

DEFAULT_FORCE = False


class BrowserDoubleClickActivity(BaseActivity):
    """
    Double-click an element using a Playwright selector.

    The browser session must have been created by
    ``browser_open`` in the same workflow execution.

    Example:

        {
        "session_id": "{{open_browser_1.data.session_id}}",
        "selector": "#login",
        "button": "left",
        "force": false,
        "timeout": 30000
    }

    The session ID can normally be supplied using:

        {{open_browser_1.data.session_id}}
    """

    activity_key = "browser_double_click"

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

            timeout_value = normalize_timeout(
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
            # Double Click
            # -------------------------------------------------

            click_kwargs = {
                "button": button,
                "force": force,
            }

            if timeout_value is not None:
                click_kwargs["timeout"] = timeout_value

            await locator.dblclick(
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
                    "status": "DOUBLE_CLICKED",
                    "url": session.page.url,
                    "title": (
                        await session.page.title()
                    ),
                    "button": button,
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
                    "Failed to double click "
                    f"browser element: {exc}"
                ),
                activity_key=(
                    self.activity_key
                ),
            )