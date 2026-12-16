"""Download a file through an existing Playwright browser session."""

from __future__ import annotations

import os
from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager
from app.utils.input_normalizer import (
    normalize_session_id,
    normalize_selector,
    normalize_timeout,
)


MIN_TIMEOUT_MS = 1_000
MAX_TIMEOUT_MS = 300_000

DEFAULT_DOWNLOAD_DIR = "/shared/browser_files/downloads"


class BrowserDownloadFileActivity(BaseActivity):
    """
    Trigger and capture a browser download.

    The destination file path is generated internally.
    The user does not need to provide file_path.

    Example input:

        {
            "session_id": "{{open_browser_1.data.session_id}}",
            "selector": "a[href*='download']"
        }
    """

    activity_key = "browser_download_file"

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
            # Session
            # -------------------------------------------------

            session_id = normalize_session_id(
                payload.get("session_id")
            )

            # -------------------------------------------------
            # Selector
            # -------------------------------------------------

            selector = normalize_selector(
                payload.get("selector")
            )

            # -------------------------------------------------
            # Timeout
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

            # -------------------------------------------------
            # Get browser session
            # -------------------------------------------------

            session = (
                browser_session_manager.get_session(
                    session_id,
                    execution_id=execution_id,
                )
            )

            # -------------------------------------------------
            # Generate internal file path
            # -------------------------------------------------

            if not execution_id:
                raise ValueError(
                    "Execution ID is required to generate "
                    "download file path"
                )

            download_directory = os.path.join(
                DEFAULT_DOWNLOAD_DIR,
                str(execution_id),
            )

            os.makedirs(
                download_directory,
                exist_ok=True,
            )

            # -------------------------------------------------
            # Trigger download
            # -------------------------------------------------

            locator = (
                session.page
                .locator(selector)
                .first
            )

            if timeout_ms is None:

                async with (
                    session.page.expect_download()
                    as download_info
                ):
                    await locator.click()

            else:

                async with (
                    session.page.expect_download(
                        timeout=timeout_ms
                    )
                    as download_info
                ):
                    await locator.click(
                        timeout=timeout_ms
                    )

            download = await download_info.value

            # -------------------------------------------------
            # Check Playwright download failure
            # -------------------------------------------------

            failure = await download.failure()

            if failure:
                raise RuntimeError(
                    f"Browser download failed: {failure}"
                )

            # -------------------------------------------------
            # Generate filename
            # -------------------------------------------------

            suggested_filename = (
                download.suggested_filename
            )

            if not suggested_filename:
                suggested_filename = (
                    "download"
                )

            file_path = os.path.join(
                download_directory,
                suggested_filename,
            )

            # -------------------------------------------------
            # Prevent invalid path traversal
            # -------------------------------------------------

            file_path = os.path.abspath(
                file_path
            )

            download_directory = os.path.abspath(
                download_directory
            )

            if not file_path.startswith(
                download_directory + os.sep
            ):
                raise ValueError(
                    "Invalid download filename"
                )

            # -------------------------------------------------
            # Save file
            # -------------------------------------------------

            await download.save_as(
                file_path
            )

            # -------------------------------------------------
            # Verify file
            # -------------------------------------------------

            if not os.path.isfile(file_path):
                raise RuntimeError(
                    "Downloaded file was not created"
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
                    "suggested_filename": (
                        suggested_filename
                    ),
                    "url": session.page.url,
                    "title": (
                        await session.page.title()
                    ),
                    "status": "DOWNLOADED",
                },
                activity_key=self.activity_key,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to download file: "
                    f"{exc}"
                ),
                activity_key=self.activity_key,
            )