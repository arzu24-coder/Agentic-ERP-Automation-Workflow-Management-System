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

    if not attachment.get(
        "download",
        True,
    ):
        return messages

    file_type = str(
        attachment.get(
            "file_type",
            "any",
        )
    ).lower()

    filename_contains = attachment.get(
        "filename_contains"
    )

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

            matches_type = (
                file_type == "any"
                or filename.lower().endswith(
                    f".{file_type}"
                )
            )

            matches_name = (
                not filename_contains
                or filename_contains.lower()
                in filename.lower()
            )

            if not (
                matches_type
                and matches_name
            ):
                continue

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