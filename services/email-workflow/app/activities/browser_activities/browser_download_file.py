"""Download a file through an existing Playwright browser session."""

from __future__ import annotations

import os
from typing import Any

from app.activities.base import BaseActivity, build_result
from app.services.browser import browser_session_manager
from app.utils.input_normalizer import (
    normalize_required_string,
    normalize_session_id,
    normalize_selector,
    normalize_timeout,
)


class BrowserDownloadFileActivity(BaseActivity):
    """
    Trigger and capture a browser download.

    Example:

        {
            "session_id": "{{open_browser_1.data.session_id}}",
            "selector": "#download",
            "file_path": "/shared/browser_files/file.pdf"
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
            # Destination
            # -------------------------------------------------

            file_path = normalize_required_string(
                payload.get("file_path"),
                field_name="file_path",
            )

            # -------------------------------------------------
            # Timeout
            #
            # Existing behavior:
            # timeout is optional and defaults to None.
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
            # Ensure destination directory
            # -------------------------------------------------

            directory = os.path.dirname(
                os.path.abspath(file_path)
            )

            if directory:
                os.makedirs(
                    directory,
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
            # Save file
            # -------------------------------------------------

            await download.save_as(
                file_path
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
                        download.suggested_filename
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