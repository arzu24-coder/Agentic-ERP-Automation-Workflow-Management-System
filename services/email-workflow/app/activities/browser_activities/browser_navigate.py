"""Navigate an existing browser session to a URL."""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager
from app.utils.input_normalizer import (
    normalize_required_string,
    normalize_session_id,
    normalize_timeout,
    normalize_wait_until,
)

DEFAULT_WAIT_UNTIL = "load"
DEFAULT_TIMEOUT_MS = 30_000


class BrowserNavigateActivity(BaseActivity):
    """
    Navigate an existing browser session.

    Example:

    {
        "session_id": "{{open_browser_1.data.session_id}}",
        "url": "https://the-internet.herokuapp.com/login",
        "timeout": 30000,
        "wait_until": "load"
    }
    """

    activity_key = "browser_navigate"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:

        # Activity input overrides workflow config
        payload = {
            **config,
            **input_data,
        }

        try:
            # =================================================
            # Session 
            # =================================================

            session_id = normalize_session_id(
                payload.get("session_id")
            )

            # =================================================
            # URL
            # =================================================

            url = normalize_required_string(
                payload.get("url"),
                field_name="url",
            )

            # =================================================
            # Timeout
            # =================================================

            timeout = normalize_timeout(
                payload.get("timeout"),
                field_name="timeout",
                default=DEFAULT_TIMEOUT_MS,
            )

            # =================================================
            # Wait Until
            # =================================================

            wait_until = normalize_wait_until(
                payload.get("wait_until"),
                default=DEFAULT_WAIT_UNTIL,
            )

            
            # =================================================
            # Execution ownership
            # =================================================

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

            # =================================================
            # Navigate
            # =================================================

            response = await session.page.goto(
                url,
                timeout=timeout,
                wait_until=wait_until,
            )

            # =================================================
            # HTTP status
            # =================================================

            http_status = None

            if response is not None:
                http_status = response.status

            # =================================================
            # Result
            # =================================================

            return build_result(
                True,
                data={
                    "url": session.page.url,
                    "title": await session.page.title(),
                    "status": "NAVIGATED",
                    "session_id": session.session_id,
                    "wait_until": wait_until,
                    "http_status": http_status,
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to navigate browser page: "
                    f"{exc}"
                ),
                activity_key=self.activity_key,
            )