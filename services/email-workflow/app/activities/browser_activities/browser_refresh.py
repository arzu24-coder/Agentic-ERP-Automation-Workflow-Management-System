"""Refresh the current page in an existing browser session."""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager


MIN_TIMEOUT_MS = 1_000
MAX_TIMEOUT_MS = 300_000

SUPPORTED_WAIT_UNTIL = {
    "commit",
    "domcontentloaded",
    "load",
    "networkidle",
}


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


def _validate_wait_until(
    value: Any,
) -> str:
    if not isinstance(value, str):
        raise ValueError(
            "wait_until must be a string"
        )

    wait_until = value.strip().lower()

    if wait_until not in SUPPORTED_WAIT_UNTIL:
        raise ValueError(
            "wait_until must be one of: "
            + ", ".join(
                sorted(SUPPORTED_WAIT_UNTIL)
            )
        )

    return wait_until


class BrowserRefreshActivity(BaseActivity):
    """
    Refresh the current page in an existing browser session.

    Example:

        {
            "session_id": "{{open_browser_1.data.session_id}}",
            "wait_until": "load",
            "timeout": 30000
        }
    """

    activity_key = "browser_refresh"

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
            # Wait Until
            # -------------------------------------------------

            wait_until = _validate_wait_until(
                payload.get(
                    "wait_until",
                    "load",
                )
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
            # Refresh page
            # -------------------------------------------------

            if timeout_ms is None:

                response = (
                    await session.page.reload(
                        wait_until=wait_until,
                    )
                )

            else:

                response = (
                    await session.page.reload(
                        wait_until=wait_until,
                        timeout=timeout_ms,
                    )
                )

            # -------------------------------------------------
            # Result information
            # -------------------------------------------------

            final_url = session.page.url

            title = await session.page.title()

            status_code = (
                response.status
                if response is not None
                else None
            )

            return build_result(
                True,
                data={
                    "session_id": session.session_id,
                    "url": final_url,
                    "title": title,
                    "wait_until": wait_until,
                    "http_status": status_code,
                    "status": "REFRESHED",
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to refresh browser page: {exc}"
                ),
                activity_key=self.activity_key,
            )