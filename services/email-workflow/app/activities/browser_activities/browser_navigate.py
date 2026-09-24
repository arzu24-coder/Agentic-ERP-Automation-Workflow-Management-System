"""Navigate an existing browser session to a URL."""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager
from app.utils.input_normalizer import normalize_int


MIN_TIMEOUT_MS = 1_000
MAX_TIMEOUT_MS = 300_000

SUPPORTED_WAIT_UNTIL = {
    "load",
    "domcontentloaded",
    "networkidle",
    "commit",
}


def _validate_required_string(
    value: Any,
    *,
    field_name: str,
) -> str:
    """
    Validate a required non-empty string.
    """

    if (
        not isinstance(value, str)
        or not value.strip()
    ):
        raise ValueError(
            f"{field_name} is required and must be "
            "a non-empty string"
        )

    return value.strip()


class BrowserNavigateActivity(BaseActivity):
    """
    Navigate an existing browser session.

    Example:

    {
        "session_id": "{{open_browser_1.data.session_id}}",
        "url": "https://the-internet.herokuapp.com/login",
        "timeout": 30000,
        "wait_until": "load"
    }
    """

    activity_key = "browser_navigate"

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
            # =================================================
            # Session ID
            # =================================================

            session_id = _validate_required_string(
                payload.get("session_id"),
                field_name="session_id",
            )

            # =================================================
            # URL
            # =================================================

            url = _validate_required_string(
                payload.get("url"),
                field_name="url",
            )

            # =================================================
            # Timeout
            # =================================================

            timeout = normalize_int(
                payload.get("timeout"),
                field_name="timeout",
                default=30_000,
                minimum=MIN_TIMEOUT_MS,
                maximum=MAX_TIMEOUT_MS,
            )

            # =================================================
            # Wait Until
            # =================================================

            wait_until = payload.get(
                "wait_until",
                "load",
            )

            # Handle frontend null
            if wait_until is None:
                wait_until = "load"

            if not isinstance(wait_until, str):
                raise ValueError(
                    "wait_until must be a string"
                )

            wait_until = (
                wait_until
                .strip()
                .lower()
            )

            if wait_until not in SUPPORTED_WAIT_UNTIL:
                raise ValueError(
                    "wait_until must be one of: "
                    "load, domcontentloaded, "
                    "networkidle, commit"
                )

            # =================================================
            # Execution ownership
            # =================================================

            execution_id = context.get(
                "__execution_id"
            )

            # =================================================
            # Get browser session
            # =================================================

            session = (
                browser_session_manager.get_session(
                    session_id,
                    execution_id=execution_id,
                )
            )

            # =================================================
            # Navigate
            # =================================================

            response = await session.page.goto(
                url,
                timeout=timeout,
                wait_until=wait_until,
            )

            # =================================================
            # HTTP status
            # =================================================

            http_status = None

            if response is not None:
                http_status = response.status

            # =================================================
            # Result
            # =================================================

            return build_result(
                True,
                data={
                    "url": session.page.url,
                    "title": await session.page.title(),
                    "status": "NAVIGATED",
                    "session_id": session.session_id,
                    "wait_until": wait_until,
                    "http_status": http_status,
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to navigate browser page: "
                    f"{exc}"
                ),
                activity_key=self.activity_key,
            )