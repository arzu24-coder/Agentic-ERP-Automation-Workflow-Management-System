"""Browser Check Checkbox Activity.

Checks a checkbox in an existing browser session.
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


DEFAULT_FORCE = False


class BrowserCheckCheckboxActivity(BaseActivity):
    """Check a checkbox in the current browser session."""

    activity_key = "browser_check_checkbox"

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
            # ---------------------------------------------
            # Session ID
            # ---------------------------------------------

            session_id = normalize_session_id(
                payload.get("session_id")
            )

            # ---------------------------------------------
            # Selector
            # ---------------------------------------------

            selector = normalize_selector(
                payload.get("selector")
            )

            # ---------------------------------------------
            # Timeout
            #
            # No activity-level default.
            # If omitted, browser/session default is used.
            # ---------------------------------------------

            timeout_ms = normalize_timeout(
                payload.get("timeout"),
                field_name="timeout",
                default=None,
            )

            # ---------------------------------------------
            # Force
            # ---------------------------------------------

            force = normalize_bool(
                payload.get("force"),
                field_name="force",
                default=DEFAULT_FORCE,
            )

            # ---------------------------------------------
            # Get browser session
            # ---------------------------------------------

            execution_id = context.get(
                "__execution_id"
            )

            session = (
                browser_session_manager.get_session(
                    session_id,
                    execution_id=execution_id,
                )
            )

            locator = (
                session.page
                .locator(selector)
                .first
            )

            # ---------------------------------------------
            # Wait for checkbox
            # ---------------------------------------------

            wait_kwargs: dict[str, Any] = {}

            if timeout_ms is not None:
                wait_kwargs["timeout"] = timeout_ms

            await locator.wait_for(
                state="attached",
                **wait_kwargs,
            )

            # ---------------------------------------------
            # Check checkbox
            # ---------------------------------------------

            check_kwargs: dict[str, Any] = {
                "force": force,
            }

            if timeout_ms is not None:
                check_kwargs["timeout"] = timeout_ms

            await locator.check(
                **check_kwargs
            )

            # ---------------------------------------------
            # Verify
            # ---------------------------------------------

            checked = await locator.is_checked()

            if not checked:
                raise RuntimeError(
                    "Checkbox check operation completed, "
                    "but the checkbox is still not checked"
                )

            # ---------------------------------------------
            # Result
            # ---------------------------------------------

            return build_result(
                True,
                data={
                    "session_id": session.session_id,
                    "selector": selector,
                    "checked": checked,
                    "status": "CHECKED",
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
                    f"Failed to check checkbox: {exc}"
                ),
                activity_key=self.activity_key,
            )