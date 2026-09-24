"""
Browser Set Attribute Activity.

Sets an HTML attribute on an element in an existing browser session.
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


class BrowserSetAttributeActivity(BaseActivity):
    """
    Set an HTML attribute on an element in the current page.

    The browser session is normally injected automatically by the
    Temporal workflow runtime. Explicit session_id values remain
    supported for backward compatibility.

    Example:

        {
            "session_id": "browser_...",
            "selector": "#username",
            "attribute": "data-test-id",
            "value": "username-field"
        }
    """

    activity_key = "browser_set_attribute"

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
            # Attribute value
            #
            # Existing behavior:
            # - missing value -> error
            # - None -> error
            # - string -> use as-is
            # - other types -> convert to string
            # -------------------------------------------------

            if (
                "value" not in payload
                or payload.get("value") is None
            ):
                raise ValueError(
                    "value is required and must not be null"
                )

            value = payload.get("value")

            if not isinstance(value, str):
                value = str(value)

            # -------------------------------------------------
            # Timeout
            #
            # Existing behavior:
            # omitted -> browser/session default
            # supplied -> validate 1000-300000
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
            # Wait for element
            # -------------------------------------------------

            wait_kwargs: dict[str, Any] = {}

            if timeout_ms is not None:
                wait_kwargs["timeout"] = timeout_ms

            await locator.wait_for(
                state="attached",
                **wait_kwargs,
            )

            # -------------------------------------------------
            # Set attribute
            # -------------------------------------------------

            await locator.evaluate(
                """(element, args) => {
                    element.setAttribute(
                        args.attribute,
                        args.value
                    );
                }""",
                {
                    "attribute": attribute,
                    "value": value,
                },
            )

            # -------------------------------------------------
            # Read back to verify
            # -------------------------------------------------

            if timeout_ms is None:
                updated_value = (
                    await locator.get_attribute(
                        attribute
                    )
                )
            else:
                updated_value = (
                    await locator.get_attribute(
                        attribute,
                        timeout=timeout_ms,
                    )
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
                    "value": updated_value,
                    "status": "ATTRIBUTE_SET",
                    "url": session.page.url,
                    "title": await session.page.title(),
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    "Failed to set browser element "
                    f"attribute: {exc}"
                ),
                activity_key=self.activity_key,
            )