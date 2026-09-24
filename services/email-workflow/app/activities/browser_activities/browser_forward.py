"""Navigate the current browser page forward by one history entry."""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser.manager import browser_session_manager
from app.utils.input_normalizer import (
    normalize_session_id,
    normalize_timeout,
    normalize_wait_until,
)


DEFAULT_WAIT_UNTIL = "load"
DEFAULT_TIMEOUT_MS = 30_000


class BrowserForwardActivity(BaseActivity):
    """
    Navigate the current browser page forward by one entry
    in browser history.
    """

    activity_key = "browser_forward"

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
            # Existing activity default = 30000.
            # Preserve this behavior.
            # -------------------------------------------------

            timeout = normalize_timeout(
                payload.get("timeout"),
                field_name="timeout",
                default=DEFAULT_TIMEOUT_MS,
            )

            # -------------------------------------------------
            # Get existing browser session
            # -------------------------------------------------

            session = browser_session_manager.get_session(
                session_id,
                execution_id=context.get(
                    "__execution_id"
                ),
            )

            if not session:
                return build_result(
                    False,
                    error=(
                        f"Browser session not found: "
                        f"{session_id}"
                    ),
                    activity_key=self.activity_key,
                )

            page = session.page

            # -------------------------------------------------
            # URL before going forward
            # -------------------------------------------------

            previous_url = page.url

            # -------------------------------------------------
            # Navigate forward
            # -------------------------------------------------

            response = await page.go_forward(
                wait_until=wait_until,
                timeout=timeout,
            )

            current_url = page.url
            title = await page.title()

            # -------------------------------------------------
            # Determine status
            #
            # Playwright returns None when there is no
            # forward history entry.
            # -------------------------------------------------

            if response is None:
                status = "NO_HISTORY"
                http_status = None
            else:
                status = "FORWARD_NAVIGATED"
                http_status = response.status

            # -------------------------------------------------
            # Result
            # -------------------------------------------------

            return build_result(
                True,
                data={
                    "session_id": session_id,
                    "previous_url": previous_url,
                    "current_url": current_url,
                    "title": title,
                    "wait_until": wait_until,
                    "http_status": http_status,
                    "status": status,
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to navigate forward: {exc}"
                ),
                activity_key=self.activity_key,
            )