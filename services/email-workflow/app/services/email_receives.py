
"""Provider-neutral email receiving and S3 attachment storage."""

from __future__ import annotations

import hashlib
import mimetypes
import re
from pathlib import Path
from typing import Any

from app.config import settings
from app.clients.s3_client import (
    get_default_s3_client,
    s3_upload,
)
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
    """Normalize a filter value into a lowercase list."""
    if value is None:
        return []

    if isinstance(value, str):
        return [
            part.strip().lower()
            for part in value.split(",")
            if part.strip()
        ]

    if isinstance(value, (list, tuple)):
        return [
            str(part).strip().lower()
            for part in value
            if str(part).strip()
        ]

    return [str(value).strip().lower()]


def get_connector(
    provider: str,
    connection: Any,
) -> EmailConnector:

    connector_type = CONNECTORS.get(provider.lower())

    if connector_type is None:
        raise EmailConnectorError(
            f"Unsupported email provider {provider!r}"
        )

    return connector_type(connection)


def _safe_filename(filename: str) -> str:
    """Remove unsafe path characters from an email filename."""
    filename = Path(filename).name

    filename = re.sub(
        r"[^A-Za-z0-9._-]+",
        "_",
        filename,
    ).strip("._")

    return filename or "attachment"


def _build_s3_key(
    message_id: str,
    attachment_id: str,
    filename: str,
) -> str:
    """Generate an object key inside the workflow prefix."""

    prefix = (
        settings.s3_email_attachment_prefix.strip("/")
        or "workflow"
    )

    message_hash = hashlib.sha256(
        message_id.encode("utf-8")
    ).hexdigest()[:20]

    attachment_index = attachment_id.rsplit(":", 1)[-1]

    safe_attachment_id = re.sub(
        r"[^A-Za-z0-9_-]+",
        "_",
        attachment_index,
    ) or "attachment"

    safe_name = _safe_filename(filename)

    return (
        f"{prefix}/"
        f"{message_hash}/"
        f"{safe_attachment_id}_{safe_name}"
    )


def upload_email_attachment(
    *,
    message_id: str,
    attachment_id: str,
    filename: str,
    content: bytes,
    content_type: str | None = None,
) -> dict[str, Any]:
    """Upload an email attachment directly to S3."""

    bucket = settings.s3_bucket_name.strip()

    if not bucket:
        raise RuntimeError(
            "S3_BUCKET_NAME is not configured"
        )

    if not isinstance(content, bytes):
        raise TypeError(
            "Attachment content must be bytes"
        )

    if not content:
        raise ValueError(
            f"Attachment {filename!r} is empty"
        )

    safe_name = _safe_filename(filename)

    object_key = _build_s3_key(
        message_id=message_id,
        attachment_id=attachment_id,
        filename=safe_name,
    )

    mime_type = (
        content_type
        or mimetypes.guess_type(safe_name)[0]
        or "application/octet-stream"
    )

    s3_client = get_default_s3_client()

    result = s3_upload(
        s3_client,
        bucket=bucket,
        object_key=object_key,
        content=content,
        content_type=mime_type,
        extra_args={
            "Metadata": {
                "source": "email_receive",
                "original-filename": safe_name,
            }
        },
    )

    return {
        "storage_type": "s3",
        "bucket": bucket,
        "object_key": object_key,
        "s3_uri": f"s3://{bucket}/{object_key}",
        "filename": safe_name,
        "content_type": mime_type,
        "size_bytes": len(content),
        "upload_status": "UPLOADED",
    }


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
        or get_connector(provider, connection)
    )

    messages = await mailbox.list_messages(
        folder,
        search,
    )

    if limit is not None:
        limit = int(limit)
        if limit < 0:
            raise ValueError("limit cannot be negative")
        messages = messages[:limit]

    file_types = _as_lowercase_list(
        attachment.get("file_type", "any")
    ) or ["any"]

    file_types = [
        ft.lstrip(".")
        for ft in file_types
    ]

    name_filters = _as_lowercase_list(
        attachment.get("filename_contains")
    )

    should_download = attachment.get(
        "download",
        True,
    )

    for message in messages:

        selected = []

        attachments = await mailbox.get_attachments(
            message["message_id"]
        )

        for item in attachments:

            filename = str(
                item.get("filename") or "attachment"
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

                message_id = str(message["message_id"])
                attachment_id = str(item["attachment_id"])

                # Get bytes directly from the email connector.
                # No local file is created.
                content = await mailbox.get_attachment_content(
                    message_id,
                    attachment_id,
                )

                # Upload directly to configured S3 bucket.
                s3_result = upload_email_attachment(
                    message_id=message_id,
                    attachment_id=attachment_id,
                    filename=filename,
                    content=content,
                    content_type=item.get("content_type"),
                )

                # Add S3 metadata to the attachment response.
                item.update(s3_result)

            selected.append(item)

        message["attachments"] = selected

    return messages
