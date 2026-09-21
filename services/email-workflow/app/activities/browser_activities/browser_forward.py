from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser.manager import browser_session_manager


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
        payload = {**config, **input_data}

        session_id = payload.get("session_id")
        wait_until = payload.get("wait_until", "load")
        timeout = payload.get("timeout", 30000)

        # ---------------------------------------------------------
        # Validate session_id
        # ---------------------------------------------------------
        if not session_id or not isinstance(session_id, str):
            return build_result(
                False,
                error="session_id is required and must be a string",
                activity_key=self.activity_key,
            )

        session_id = session_id.strip()

        if not session_id:
            return build_result(
                False,
                error="session_id cannot be empty",
                activity_key=self.activity_key,
            )

        # ---------------------------------------------------------
        # Validate wait_until
        # ---------------------------------------------------------
        allowed_wait_until = {
            "commit",
            "domcontentloaded",
            "load",
            "networkidle",
        }

        if wait_until not in allowed_wait_until:
            return build_result(
                False,
                error=(
                    f"Invalid wait_until '{wait_until}'. "
                    f"Allowed values: {sorted(allowed_wait_until)}"
                ),
                activity_key=self.activity_key,
            )

        # ---------------------------------------------------------
        # Validate timeout
        # ---------------------------------------------------------
        try:
            timeout = int(timeout)
        except (TypeError, ValueError):
            return build_result(
                False,
                error="timeout must be an integer",
                activity_key=self.activity_key,
            )

        if timeout < 1000 or timeout > 300000:
            return build_result(
                False,
                error="timeout must be between 1000 and 300000 milliseconds",
                activity_key=self.activity_key,
            )

        # ---------------------------------------------------------
        # Get existing browser session
        # ---------------------------------------------------------
        try:
            session = browser_session_manager.get_session(
                session_id,
                execution_id=context.get("__execution_id"),
            )

            if not session:
                return build_result(
                    False,
                    error=f"Browser session not found: {session_id}",
                    activity_key=self.activity_key,
                )

            page = session.page

            # URL before going forward
            previous_url = page.url

            # -----------------------------------------------------
            # Navigate forward
            # -----------------------------------------------------
            response = await page.go_forward(
                wait_until=wait_until,
                timeout=timeout,
            )

            current_url = page.url
            title = await page.title()

            # Playwright returns None when there is no forward
            # history entry.
            if response is None:
                status = "NO_HISTORY"
                http_status = None
            else:
                status = "FORWARD_NAVIGATED"
                http_status = response.status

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
                error=f"Failed to navigate forward: {exc}",
                activity_key=self.activity_key,
            )