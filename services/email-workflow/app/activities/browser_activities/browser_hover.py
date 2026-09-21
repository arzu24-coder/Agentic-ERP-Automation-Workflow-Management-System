"""Hover over an element in an existing browser session."""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager


MIN_TIMEOUT_MS = 1_000
MAX_TIMEOUT_MS = 300_000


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

    if isinstance(value, int) and value in (
        0,
        1,
    ):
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


def _validate_selector(
    value: Any,
) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
    ):
        raise ValueError(
            "selector is required and must be "
            "a non-empty string"
        )

    return value.strip()


class BrowserHoverActivity(BaseActivity):
    """
    Hover over an element using a Playwright selector.

    The browser session must already exist and must have
    been created by browser_open.

    Example:

        {
            "session_id": "{{open_browser_1.data.session_id}}",
            "selector": "#username",
            "timeout": 30000,
            "force": false
        }
    """

    activity_key = "browser_hover"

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
                    "Use the session_id returned "
                    "by browser_open."
                )

            session_id = session_id.strip()

            # -------------------------------------------------
            # Selector
            # -------------------------------------------------

            selector = _validate_selector(
                payload.get("selector")
            )

            # -------------------------------------------------
            # Timeout
            # -------------------------------------------------

            timeout_value = payload.get(
                "timeout"
            )

            timeout_ms: int | None = None

            if timeout_value is not None:

                timeout_ms = _as_int(
                    timeout_value,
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
            # Force
            # -------------------------------------------------

            force = _as_bool(
                payload.get(
                    "force",
                    False,
                ),
                field_name="force",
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

            locator = session.page.locator(
                selector
            ).first

            # -------------------------------------------------
            # Hover
            # -------------------------------------------------

            hover_kwargs: dict[str, Any] = {
                "force": force,
            }

            if timeout_ms is not None:
                hover_kwargs[
                    "timeout"
                ] = timeout_ms

            await locator.hover(
                **hover_kwargs
            )

            # -------------------------------------------------
            # Result
            # -------------------------------------------------

            return build_result(
                True,
                data={
                    "session_id": session.session_id,
                    "selector": selector,
                    "force": force,
                    "url": session.page.url,
                    "title": await session.page.title(),
                    "status": "HOVERED",
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to hover over element: {exc}"
                ),
                activity_key=self.activity_key,
            )