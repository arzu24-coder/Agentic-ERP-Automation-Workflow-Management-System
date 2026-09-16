"""Navigate an existing browser session to a URL."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager


DEFAULT_WAIT_UNTIL = "load"

SUPPORTED_WAIT_UNTIL = {
    "commit",
    "domcontentloaded",
    "load",
    "networkidle",
}

ALLOWED_SCHEMES = {
    "http",
    "https",
    "about",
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


def _validate_url(
    url: Any,
) -> str:
    if (
        not isinstance(url, str)
        or not url.strip()
    ):
        raise ValueError(
            "url is required and must be "
            "a non-empty string"
        )

    url = url.strip()

    parsed = urlparse(url)

    scheme = parsed.scheme.lower()

    if scheme not in ALLOWED_SCHEMES:
        raise ValueError(
            "url must use one of the supported "
            "schemes: http, https, or about"
        )

    if (
        scheme in {"http", "https"}
        and not parsed.netloc
    ):
        raise ValueError(
            "url must contain a valid host"
        )

    return url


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


class BrowserNavigateActivity(BaseActivity):
    """Navigate an existing browser session.

    The session must have been created by
    ``browser_open`` in the same workflow execution.

    Example:

        {{open_browser_1.data.session_id}}
    """

    activity_key = "browser_navigate"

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

            url = _validate_url(
                payload.get("url")
            )

            wait_until = _validate_wait_until(
                payload.get(
                    "wait_until",
                    DEFAULT_WAIT_UNTIL,
                )
            )

            timeout_value = payload.get(
                "timeout"
            )

            timeout_ms = None

            if timeout_value is not None:

                timeout_ms = _as_int(
                    timeout_value,
                    field_name="timeout",
                )

                if (
                    timeout_ms < 1_000
                    or timeout_ms > 300_000
                ):
                    raise ValueError(
                        "timeout must be between "
                        "1000 and 300000 milliseconds"
                    )

            execution_id = context.get(
                "__execution_id"
            )

            session = (
                browser_session_manager.get_session(
                    session_id.strip(),
                    execution_id=execution_id,
                )
            )

            if timeout_ms is None:

                response = (
                    await session.page.goto(
                        url,
                        wait_until=wait_until,
                    )
                )

            else:

                response = (
                    await session.page.goto(
                        url,
                        wait_until=wait_until,
                        timeout=timeout_ms,
                    )
                )

            final_url = session.page.url

            title = (
                await session.page.title()
            )

            status_code = (
                response.status
                if response is not None
                else None
            )

            return build_result(
                True,
                data={
                    "session_id": (
                        session.session_id
                    ),
                    "url": final_url,
                    "title": title,
                    "status": "NAVIGATED",
                    "http_status": status_code,
                    "wait_until": wait_until,
                },
                activity_key=(
                    self.activity_key
                ),
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    "Failed to navigate browser: "
                    f"{exc}"
                ),
                activity_key=(
                    self.activity_key
                ),
            )