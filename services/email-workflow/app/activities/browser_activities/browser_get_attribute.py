"""Browser Get Attribute Activity.

Reads an HTML attribute from an element in an existing browser session.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager
from app.utils.input_normalizer import (
    normalize_required_string,
    normalize_session_id,
    normalize_timeout,
)


class BrowserGetAttributeActivity(BaseActivity):
    """Get an HTML attribute from an element in the current page.

    The browser session must already exist and must have been
    created by ``browser_open``.

    Example:

        {
            "session_id": "browser_...",
            "selector": "a#some-link",
            "attribute": "href"
        }

    The session ID is normally injected automatically by the
    Temporal workflow runtime. Explicit session_id values remain
    supported for backward compatibility.
    """

    activity_key = "browser_get_attribute"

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
            # Attribute name
            # -------------------------------------------------

            attribute = normalize_required_string(
                payload.get("attribute"),
                field_name="attribute",
            )

            # -------------------------------------------------
            # Timeout
            #
            # No default in seed.
            # If omitted, browser session default is used.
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

            session = browser_session_manager.get_session(
                session_id,
                execution_id=execution_id,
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
            # Get attribute
            # -------------------------------------------------

            if timeout_ms is None:
                value = await locator.get_attribute(
                    attribute
                )
            else:
                value = await locator.get_attribute(
                    attribute,
                    timeout=timeout_ms,
                )

            # -------------------------------------------------
            # Result
            # -------------------------------------------------

            return build_result(
                True,
                data={
                    "session_id": session.session_id,
                    "selector": selector,
                    "attribute": attribute,
                    "value": value,
                    "status": "ATTRIBUTE_RETRIEVED",
                    "url": session.page.url,
                    "title": await session.page.title(),
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:
            return build_result(
                False,
                error=(
                    "Failed to get browser element "
                    f"attribute: {exc}"
                ),
                activity_key=self.activity_key,
            )