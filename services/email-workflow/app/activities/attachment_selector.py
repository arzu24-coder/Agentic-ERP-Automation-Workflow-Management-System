"""Attachment selector activity.

Extracts one attachment from the output of an email receive activity and
normalizes it for downstream document-processing activities.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.activities.base import BaseActivity, build_result


class AttachmentSelectorActivity(BaseActivity):
    """Select a single attachment from received email messages."""

    activity_key = "attachment_selector"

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

        messages = payload.get("messages")

        if not isinstance(messages, list):
            return build_result(
                False,
                error="'messages' must be a list",
                activity_key=self.activity_key,
            )

        selection_mode = str(
            payload.get("selection_mode", "first")
        ).casefold()

        filename_contains = payload.get(
            "filename_contains"
        )

        attachment = self._select_attachment(
            messages=messages,
            selection_mode=selection_mode,
            filename_contains=filename_contains,
        )

        if attachment is None:
            return build_result(
                False,
                error="No matching attachment found",
                activity_key=self.activity_key,
            )

        file_name = attachment.get(
            "filename"
        ) or attachment.get(
            "file_name"
        )

        storage_path = (
            attachment.get("s3_uri")
            or attachment.get("storage_path")
            or attachment.get("dest_path")
        )

        if not file_name:
            return build_result(
                False,
                error=(
                    "Selected attachment does not "
                    "contain a filename"
                ),
                activity_key=self.activity_key,
            )

        return build_result(
            True,
            data={
                "file_name": file_name,
                "filename": file_name,
                "file_path": storage_path,
                "file_url": storage_path,
                "storage_path": storage_path,
                "storage_type": attachment.get("storage_type", "s3" if attachment.get("bucket") else "local"),
                "bucket": attachment.get("bucket"),
                "object_key": attachment.get("object_key"),
                "s3_uri": attachment.get("s3_uri"),
                "content_type": attachment.get(
                    "content_type"
                ),
                "attachment_id": attachment.get(
                    "attachment_id"
                ),
                "message_id": attachment.get(
                    "_message_id"
                ),
            },
            activity_key=self.activity_key,
        )

    @staticmethod
    def _select_attachment(
        *,
        messages: list[dict[str, Any]],
        selection_mode: str,
        filename_contains: str | None,
    ) -> dict[str, Any] | None:
        """Return one attachment based on the configured selection."""

        candidates: list[dict[str, Any]] = []

        for message in messages:
            message_id = message.get("message_id")

            attachments = message.get(
                "attachments",
                []
            )

            if not isinstance(
                attachments,
                list,
            ):
                continue

            for item in attachments:
                if not isinstance(
                    item,
                    dict,
                ):
                    continue

                filename = str(
                    item.get("filename", "")
                )

                if (
                    filename_contains
                    and filename_contains.casefold()
                    not in filename.casefold()
                ):
                    continue

                candidate = {
                    **item,
                    "_message_id": message_id,
                }

                candidates.append(candidate)

        if not candidates:
            return None

        if selection_mode == "first":
            return candidates[0]

        if selection_mode == "last":
            return candidates[-1]

        raise ValueError(
            "selection_mode must be "
            "'first' or 'last'"
        )