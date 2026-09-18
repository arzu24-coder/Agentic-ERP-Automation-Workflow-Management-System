"""Upload a local file through an existing Playwright browser session."""

from __future__ import annotations

import os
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


def _validate_required_string(
    value: Any,
    *,
    field_name: str,
) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
    ):
        raise ValueError(
            f"{field_name} is required and must be "
            "a non-empty string"
        )

    return value.strip()


class BrowserUploadFileActivity(BaseActivity):
    """
    Upload a local file to an input[type=file] element.

    Example:

        {
            "session_id": "{{open_browser_1.data.session_id}}",
            "selector": "input[type='file']",
            "file_path": "/shared/browser_files/invoice.pdf"
        }
    """

    activity_key = "browser_upload_file"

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

            session_id = _validate_required_string(
                payload.get("session_id"),
                field_name="session_id",
            )

            # -------------------------------------------------
            # Selector
            # -------------------------------------------------

            selector = _validate_required_string(
                payload.get("selector"),
                field_name="selector",
            )

            # -------------------------------------------------
            # File path
            # -------------------------------------------------

            file_path = _validate_required_string(
                payload.get("file_path"),
                field_name="file_path",
            )

            # -------------------------------------------------
            # Verify file exists
            # -------------------------------------------------

            if not os.path.isfile(file_path):
                raise ValueError(
                    f"File does not exist: {file_path}"
                )

            # -------------------------------------------------
            # Timeout
            # -------------------------------------------------

            timeout_value = payload.get("timeout")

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
            # File upload
            # -------------------------------------------------

            locator = session.page.locator(
                selector
            ).first

            if timeout_ms is None:
                await locator.set_input_files(
                    file_path
                )
            else:
                await locator.set_input_files(
                    file_path,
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
                    "file_path": file_path,
                    "file_name": os.path.basename(
                        file_path
                    ),
                    "file_size": os.path.getsize(
                        file_path
                    ),
                    "url": session.page.url,
                    "title": await session.page.title(),
                    "status": "UPLOADED",
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to upload file: {exc}"
                ),
                activity_key=self.activity_key,
            )