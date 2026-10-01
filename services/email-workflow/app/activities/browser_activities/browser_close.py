
"""Close an existing Playwright browser session."""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager
from app.utils.input_normalizer import normalize_session_id


class BrowserCloseActivity(BaseActivity):
    """
    Close an existing browser session.

    The session_id is injected by the workflow runtime.

    Example:

        {
            "session_id": "{{open_browser_1.data.session_id}}"
        }
    """

    activity_key = "browser_close"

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
            # Execution ownership
            # -------------------------------------------------

            execution_id = context.get(
                "__execution_id"
            )

            # -------------------------------------------------
            # Get existing browser session
            # -------------------------------------------------

            session = (
                browser_session_manager.get_session(
                    session_id,
                    execution_id=execution_id,
                )
            )

            # -------------------------------------------------
            # Capture information before closing
            # -------------------------------------------------

            page = session.page

            current_url = page.url

            try:
                title = await page.title()
            except Exception:
                title = ""

            # -------------------------------------------------
            # Close browser session
            # -------------------------------------------------

            await browser_session_manager.close_session(
                session_id,
                execution_id=execution_id,
            )

            # -------------------------------------------------
            # Result
            # -------------------------------------------------

            return build_result(
                True,
                data={
                    "session_id": session_id,
                    "url": current_url,
                    "title": title,
                    "status": "CLOSED",
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to close browser: {exc}"
                ),
                activity_key=self.activity_key,
            )

