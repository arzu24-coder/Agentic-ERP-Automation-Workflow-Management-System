"""Provider-neutral orchestration for the email_receive activity."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.config import settings
from app.connectors.email.base import (
    EmailConnector,
    EmailConnectorError,
)
from app.connectors.email.gmail import GmailConnector
from app.connectors.email.outlook import OutlookConnector


CONNECTORS: dict[str, type[EmailConnector]] = {
    "gmail": GmailConnector,
    "outlook": OutlookConnector,
    "office365": OutlookConnector,
}


def _as_lowercase_list(value: Any) -> list[str]:
    """Normalize a filter value into a lowercase list.

    Accepts a single string, a comma-separated string ("pdf,docx"), or an
    actual list/tuple — so a filter field works whether the frontend sends
    one value or several.
    """
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip().lower() for part in value.split(",") if part.strip()]
    if isinstance(value, (list, tuple)):
        return [str(part).strip().lower() for part in value if str(part).strip()]
    return [str(value).strip().lower()]


def get_connector(
    provider: str,
    connection: Any,
) -> EmailConnector:

    connector_type = CONNECTORS.get(
        provider.lower()
    )

    if connector_type is None:
        raise EmailConnectorError(
            f"Unsupported email provider {provider!r}"
        )

    return connector_type(connection)


async def receive_emails(
    *,
    connection: Any,
    provider: str,
    folder: str = "INBOX",
    search: dict[str, Any] | None = None,
    attachment: dict[str, Any] | None = None,
    connector: EmailConnector | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:

    search = search or {}
    attachment = attachment or {}

    mailbox = (
        connector
        or get_connector(
            provider,
            connection,
        )
    )

    messages = await mailbox.list_messages(
        folder,
        search,
    )

    if limit:
        messages = messages[: int(limit)]

    file_types = _as_lowercase_list(
        attachment.get("file_type", "any")
    ) or ["any"]

    name_filters = _as_lowercase_list(
        attachment.get("filename_contains")
    )

    should_download = attachment.get(
        "download",
        True,
    )

    # Nothing to filter and nothing to download — skip the per-message
    # attachment fetch/filter loop entirely.
    if file_types == ["any"] and not name_filters and not should_download:
        return messages

    attachment_directory = Path(
        attachment.get("download_path")
        or settings.email_attachment_storage_path
    )

    for message in messages:

        selected = []

        attachments = await mailbox.get_attachments(
            message["message_id"]
        )

        for item in attachments:

            filename = str(
                item.get(
                    "filename",
                    "",
                )
            )

            lower_filename = filename.lower()

            matches_type = (
                "any" in file_types
                or any(
                    lower_filename.endswith(f".{ft}")
                    for ft in file_types
                )
            )

            matches_name = (
                not name_filters
                or any(
                    nf in lower_filename
                    for nf in name_filters
                )
            )

            if not (
                matches_type
                and matches_name
            ):
                continue

            if should_download:

                safe_message_id = re.sub(
                    r"[^A-Za-z0-9_-]+", "_", message["message_id"]
                ).strip("_") or "unknown"

                storage_directory = (
                    attachment_directory
                    / safe_message_id
                )

                item["storage_path"] = (
                    await mailbox.download_attachment(
                        message["message_id"],
                        item["attachment_id"],
                        str(storage_directory),
                    )
                )

            selected.append(item)

        message["attachments"] = selected

    return messages