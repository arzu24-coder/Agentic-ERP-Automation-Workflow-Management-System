"""Find an element in an existing browser session."""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager
from app.services.browser.selector import (
    get_locator_metadata,
    is_enabled,
    is_visible,
    resolve_locator,
)
from app.utils.input_normalizer import (
    normalize_bool,
    normalize_session_id,
    normalize_timeout,
)


DEFAULT_TIMEOUT_MS = 30_000
DEFAULT_STRICT = False
DEFAULT_REQUIRE_VISIBLE = False


class BrowserFindElementActivity(BaseActivity):
    """Find elements in the current browser page.

    The browser session must have been created by browser_open.

    Examples:

    CSS:

        {
            "session_id": "browser_...",
            "target": {
                "strategy": "css",
                "value": "#username"
            }
        }

    XPath:

        {
            "session_id": "browser_...",
            "target": {
                "strategy": "xpath",
                "value": "//button[text()='Login']"
            }
        }

    Label:

        {
            "session_id": "browser_...",
            "target": {
                "strategy": "label",
                "value": "Email or phone"
            }
        }

    Role:

        {
            "session_id": "browser_...",
            "target": {
                "strategy": "role",
                "role": "button",
                "name": "Next"
            }
        }

    A plain string is also accepted and is treated as CSS:

        {
            "session_id": "browser_...",
            "target": "#username"
        }
    """

    activity_key = "browser_find_element"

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
            # Target
            # -------------------------------------------------

            target = payload.get("target")

            # Backward/simple selector support
            if target is None:
                selector = payload.get("selector")

                if selector is not None:
                    target = selector

            if target is None:
                raise ValueError(
                    "target is required. "
                    "Provide a selector target such as "
                    "{'strategy': 'css', 'value': '#username'}."
                )

            # -------------------------------------------------
            # Timeout
            #
            # Existing default = 30000.
            # Preserve it.
            # -------------------------------------------------

            timeout_ms = normalize_timeout(
                payload.get("timeout"),
                field_name="timeout",
                default=DEFAULT_TIMEOUT_MS,
            )

            # -------------------------------------------------
            # Strict mode
            # -------------------------------------------------

            strict = normalize_bool(
                payload.get("strict"),
                field_name="strict",
                default=DEFAULT_STRICT,
            )

            # -------------------------------------------------
            # Visibility
            # -------------------------------------------------

            require_visible = normalize_bool(
                payload.get("require_visible"),
                field_name="require_visible",
                default=DEFAULT_REQUIRE_VISIBLE,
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

            page = session.page

            # -------------------------------------------------
            # Resolve locator
            # -------------------------------------------------

            locator = resolve_locator(
                page,
                target,
            )

            count = await locator.count()

            if count == 0:
                raise ValueError(
                    "No element found for target."
                )

            if strict and count != 1:
                raise ValueError(
                    "Strict mode requires exactly "
                    f"one matching element, but found {count}."
                )

            # -------------------------------------------------
            # Use first matching element
            # -------------------------------------------------

            element = locator.first

            # -------------------------------------------------
            # Wait for element
            # -------------------------------------------------

            await element.wait_for(
                state="attached",
                timeout=timeout_ms,
            )

            visible = await is_visible(
                element
            )

            enabled = await is_enabled(
                element
            )

            if require_visible and not visible:
                raise ValueError(
                    "Element was found but is not visible."
                )

            # -------------------------------------------------
            # Metadata
            # -------------------------------------------------

            metadata = await get_locator_metadata(
                element
            )

            # -------------------------------------------------
            # Result
            # -------------------------------------------------

            return build_result(
                True,
                data={
                    "session_id": session.session_id,
                    "target": target,
                    "matched_count": count,
                    "element": metadata,
                    "visible": visible,
                    "enabled": enabled,
                    "url": session.page.url,
                    "title": (
                        await session.page.title()
                    ),
                    "status": "FOUND",
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    "Failed to find browser element: "
                    f"{exc}"
                ),
                activity_key=self.activity_key,
            )