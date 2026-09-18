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


MIN_TIMEOUT_MS = 1_000
MAX_TIMEOUT_MS = 300_000

DEFAULT_TIMEOUT_MS = 30_000


def _as_int(
    value: Any,
    *,
    field_name: str,
) -> int:
    if isinstance(value, bool):
        raise ValueError(
            f"{field_name} must be an integer"
        )

    try:
        return int(value)

    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{field_name} must be an integer"
        ) from exc


def _as_bool(
    value: Any,
    *,
    field_name: str,
) -> bool:
    if isinstance(value, bool):
        return value

    if isinstance(value, int) and value in (0, 1):
        return bool(value)

    if isinstance(value, str):
        normalized = value.strip().lower()

        if normalized in {
            "true",
            "1",
            "yes",
            "y",
            "on",
        }:
            return True

        if normalized in {
            "false",
            "0",
            "no",
            "n",
            "off",
        }:
            return False

    raise ValueError(
        f"{field_name} must be a boolean"
    )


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

            session_id = payload.get(
                "session_id"
            )

            if (
                not isinstance(session_id, str)
                or not session_id.strip()
            ):
                raise ValueError(
                    "session_id is required. "
                    "Use the session_id returned by "
                    "browser_open."
                )

            # -------------------------------------------------
            # Target
            # -------------------------------------------------

            target = payload.get(
                "target"
            )

            # Backward/simple selector support
            if target is None:
                selector = payload.get(
                    "selector"
                )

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
            # -------------------------------------------------

            timeout_ms = _as_int(
                payload.get(
                    "timeout",
                    DEFAULT_TIMEOUT_MS,
                ),
                field_name="timeout",
            )

            if (
                timeout_ms < MIN_TIMEOUT_MS
                or timeout_ms > MAX_TIMEOUT_MS
            ):
                raise ValueError(
                    "timeout must be between "
                    "1000 and 300000 milliseconds"
                )

            # -------------------------------------------------
            # Strict mode
            # -------------------------------------------------

            strict = _as_bool(
                payload.get(
                    "strict",
                    False,
                ),
                field_name="strict",
            )

            # -------------------------------------------------
            # Visibility
            # -------------------------------------------------

            require_visible = _as_bool(
                payload.get(
                    "require_visible",
                    False,
                ),
                field_name="require_visible",
            )

            # -------------------------------------------------
            # Execution ownership
            # -------------------------------------------------

            execution_id = context.get(
                "__execution_id"
            )

            session = (
                browser_session_manager.get_session(
                    session_id.strip(),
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
                    "session_id": (
                        session.session_id
                    ),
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
