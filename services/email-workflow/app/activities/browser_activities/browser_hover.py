"""Hover over an element in an existing browser session."""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager
from app.utils.input_normalizer import (
    normalize_bool,
    normalize_required_string,
    normalize_session_id,
    normalize_timeout,
)


class BrowserHoverActivity(BaseActivity):
    """
    Hover over an element using a Playwright selector.

    The browser session must already exist and must have
    been created by browser_open.

    Example:

        {
            "session_id": "{{open_browser_1.data.session_id}}",
            "selector": "#username",
            "timeout": 30000,
            "force": false
        }
    """

    activity_key = "browser_hover"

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

            selector = normalize_required_string(
                payload.get("selector"),
                field_name="selector",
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
                default=None,
            )

            # -------------------------------------------------
            # Force
            #
            # Existing default = False.
            # -------------------------------------------------

            force = normalize_bool(
                payload.get("force"),
                field_name="force",
                default=False,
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
            # Locate element
            # -------------------------------------------------

            locator = (
                session.page
                .locator(selector)
                .first
            )

            # -------------------------------------------------
            # Hover
            # -------------------------------------------------

            hover_kwargs: dict[str, Any] = {
                "force": force,
            }

            if timeout_ms is not None:
                hover_kwargs["timeout"] = timeout_ms

            await locator.hover(
                **hover_kwargs
            )

            # -------------------------------------------------
            # Result
            # -------------------------------------------------

            return build_result(
                True,
                data={
                    "session_id": session.session_id,
                    "selector": selector,
                    "force": force,
                    "url": session.page.url,
                    "title": (
                        await session.page.title()
                    ),
                    "status": "HOVERED",
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to hover over element: "
                    f"{exc}"
                ),
                activity_key=self.activity_key,
            )