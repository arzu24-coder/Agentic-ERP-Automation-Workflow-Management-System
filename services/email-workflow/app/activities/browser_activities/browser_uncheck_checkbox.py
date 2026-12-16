"""Browser Uncheck Checkbox Activity.

Unchecks a checkbox in an existing browser session.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager
from app.utils.input_normalizer import (
    normalize_bool,
    normalize_selector,
    normalize_session_id,
    normalize_timeout,
)


class BrowserUncheckCheckboxActivity(BaseActivity):
    """
    Uncheck a checkbox in the current browser session.

    Example:

        {
            "session_id": "{{open_browser_1.data.session_id}}",
            "selector": "#checkbox",
            "timeout": 30000,
            "force": false
        }

    Optional fields use backend defaults:

        timeout -> None
        force   -> False
    """

    activity_key = "browser_uncheck_checkbox"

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

            timeout_ms = normalize_timeout(
                payload.get("timeout"),
                field_name="timeout",
                default=None,
            )

            # -------------------------------------------------
            # Force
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
            # Get checkbox locator
            # -------------------------------------------------

            locator = (
                session.page
                .locator(selector)
                .first
            )

            # -------------------------------------------------
            # Wait for checkbox
            # -------------------------------------------------

            if timeout_ms is None:

                await locator.wait_for(
                    state="attached"
                )

            else:

                await locator.wait_for(
                    state="attached",
                    timeout=timeout_ms,
                )

            # -------------------------------------------------
            # Uncheck checkbox
            # -------------------------------------------------

            uncheck_kwargs: dict[str, Any] = {
                "force": force,
            }

            if timeout_ms is not None:
                uncheck_kwargs["timeout"] = (
                    timeout_ms
                )

            await locator.uncheck(
                **uncheck_kwargs
            )

            # -------------------------------------------------
            # Verify
            # -------------------------------------------------

            checked = await locator.is_checked()

            if checked:
                raise RuntimeError(
                    "Checkbox uncheck operation completed, "
                    "but the checkbox is still checked"
                )

            # -------------------------------------------------
            # Result
            # -------------------------------------------------

            return build_result(
                True,
                data={
                    "session_id": session.session_id,
                    "selector": selector,
                    "checked": checked,
                    "status": "UNCHECKED",
                    "url": session.page.url,
                    "title": await session.page.title(),
                    "force": force,
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to uncheck checkbox: "
                    f"{exc}"
                ),
                activity_key=self.activity_key,
            )