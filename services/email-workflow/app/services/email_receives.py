"""Provider-neutral orchestration for the email_receive activity."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.connectors.email.base import EmailConnector, EmailConnectorError
from app.connectors.email.gmail import GmailConnector
from app.connectors.email.outlook import OutlookConnector

CONNECTORS: dict[str, type[EmailConnector]] = {
    "gmail": GmailConnector,
    "outlook": OutlookConnector,
    "office365": OutlookConnector,
}


def get_connector(provider: str, connection: Any) -> EmailConnector:
    connector_type = CONNECTORS.get(provider.lower())
    if connector_type is None:
        raise EmailConnectorError(f"Unsupported email provider {provider!r}")
    return connector_type(connection)


async def receive_emails(
    *,
    connection: Any,
    provider: str,
    folder: str,
    search: dict[str, Any],
    attachment: dict[str, Any],
    attachment_directory: str,
    connector: EmailConnector | None = None,
) -> list[dict[str, Any]]:
    mailbox = connector or get_connector(provider, connection)
    messages = await mailbox.list_messages(folder, search)
    if not attachment.get("download", True):
        return messages

    file_type = str(attachment.get("file_type", "any")).lower()
    filename_contains = attachment.get("filename_contains")
    for message in messages:
        selected = []
        for item in await mailbox.get_attachments(message["message_id"]):
            filename = str(item.get("filename", ""))
            matches_type = file_type == "any" or filename.lower().endswith(f".{file_type}")
            matches_name = not filename_contains or filename_contains.lower() in filename.lower()
            if matches_type and matches_name:
                item["storage_path"] = await mailbox.download_attachment(
                    message["message_id"],
                    item["attachment_id"],
                    str(Path(attachment_directory) / message["message_id"].strip("<>")),
                )
                selected.append(item)
        message["attachments"] = selected
    return messages
