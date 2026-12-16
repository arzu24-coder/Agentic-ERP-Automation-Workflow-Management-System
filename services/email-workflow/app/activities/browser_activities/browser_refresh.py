"""Refresh the current page in an existing browser session."""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager
from app.utils.input_normalizer import (
    normalize_session_id,
    normalize_timeout,
    normalize_wait_until,
)

DEFAULT_WAIT_UNTIL = "load"


class BrowserRefreshActivity(BaseActivity):
    """
    Refresh the current page in an existing browser session.

    Example:

        {
            "session_id": "{{open_browser_1.data.session_id}}",
            "wait_until": "load",
            "timeout": 30000
        }
    """

    activity_key = "browser_refresh"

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
            # Wait Until
            # -------------------------------------------------

            wait_until = normalize_wait_until(
                payload.get("wait_until"),
                field_name="wait_until",
                default=DEFAULT_WAIT_UNTIL,
            )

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
            # Refresh page
            # -------------------------------------------------

            reload_kwargs: dict[str, Any] = {
                "wait_until": wait_until,
            }

            if timeout_ms is not None:
                reload_kwargs["timeout"] = timeout_ms

            response = await session.page.reload(
                **reload_kwargs
            )

            # -------------------------------------------------
            # Result information
            # -------------------------------------------------

            final_url = session.page.url

            title = await session.page.title()

            status_code = (
                response.status
                if response is not None
                else None
            )

            # -------------------------------------------------
            # Result
            # -------------------------------------------------

            return build_result(
                True,
                data={
                    "session_id": session.session_id,
                    "url": final_url,
                    "title": title,
                    "wait_until": wait_until,
                    "http_status": status_code,
                    "status": "REFRESHED",
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to refresh browser page: {exc}"
                ),
                activity_key=self.activity_key,
            )