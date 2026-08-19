from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest

from app.services.outlook_email_receive import (
    OutlookEmailReceiveService,
)


@pytest.mark.asyncio
async def test_outlook_email_receive_downloads_attachment():
    service = OutlookEmailReceiveService()

    message = {
        "id": "message-001",
        "subject": "Invoice August 2026",
        "receivedDateTime": "2026-08-19T10:30:00Z",
        "hasAttachments": True,
        "from": {
            "emailAddress": {
                "address": "vendor@example.com"
            }
        },
        "toRecipients": [
            {
                "emailAddress": {
                    "address": "finance@example.com"
                }
            }
        ],
    }

    attachment = {
        "id": "attachment-001",
        "name": "invoice_august.pdf",
        "contentType": "application/pdf",
        "size": 100,
        "isInline": False,
        "@odata.type": "#microsoft.graph.fileAttachment",
    }

    fake_db = AsyncMock()

    fake_folder = {
        "id": "folder-001",
        "displayName": "Invoices",
    }

    fake_provider = AsyncMock()

    fake_provider.resolve_folder.return_value = (
        fake_folder
    )

    fake_provider.list_messages.return_value = [
        message
    ]

    fake_provider.attachments.return_value = [
        attachment
    ]

    async def fake_chunks():
        yield b"invoice-content"

    fake_provider.download.return_value = (
        fake_chunks()
    )

    with patch(
        "app.services.outlook_email_receive.OutlookAuthService"
    ) as auth_cls, patch(
        "app.services.outlook_email_receive.MicrosoftGraphClient"
    ) as graph_cls, patch(
        "app.services.outlook_email_receive.OutlookEmailProvider"
    ) as provider_cls, patch(
        "app.services.outlook_email_receive.OutlookAttachmentStorage"
    ) as storage_cls:

        auth_cls.return_value.get_access_token = (
            AsyncMock(
                return_value="test-token"
            )
        )

        provider_cls.return_value = (
            fake_provider
        )

        storage = storage_cls.return_value

        storage.path_for.return_value = (
            __import__("pathlib").Path(
                "storage/outlook/test/invoice.pdf"
            )
        )

        storage.save_stream = AsyncMock(
            return_value=16
        )

        result = await service.run(
            payload={
                "connection_id": 1,
                "folder": "Invoices",
                "from_email": "vendor@example.com",
                "subject_contains": "invoice",
                "download_attachments": True,
            },
            db=fake_db,
            mailbox_email="finance@example.com",
        )

    assert result["activity"] == (
        "outlook_email_receive"
    )

    assert result["provider"] == "outlook"

    assert result["count"] == 1

    assert result[
        "downloaded_attachments"
    ] == 1

    assert (
        result["messages"][0]["subject"]
        == "Invoice August 2026"
    )


@pytest.mark.asyncio
async def test_outlook_email_receive_supports_latest_only():
    service = OutlookEmailReceiveService()

    fake_db = AsyncMock()

    messages = [
        {
            "id": "message-002",
            "subject": "Latest Invoice",
            "receivedDateTime": "2026-08-19T12:00:00Z",
            "from": {
                "emailAddress": {
                    "address": "vendor@example.com"
                }
            },
            "toRecipients": [],
        },
        {
            "id": "message-001",
            "subject": "Old Invoice",
            "receivedDateTime": "2026-08-18T12:00:00Z",
            "from": {
                "emailAddress": {
                    "address": "vendor@example.com"
                }
            },
            "toRecipients": [],
        },
    ]

    fake_provider = AsyncMock()

    fake_provider.resolve_folder.return_value = {
        "id": "folder-001",
        "displayName": "Inbox",
    }

    fake_provider.list_messages.return_value = (
        messages
    )

    fake_provider.attachments.return_value = []

    with patch(
        "app.services.outlook_email_receive.OutlookAuthService"
    ) as auth_cls, patch(
        "app.services.outlook_email_receive.MicrosoftGraphClient"
    ), patch(
        "app.services.outlook_email_receive.OutlookEmailProvider"
    ) as provider_cls:

        auth_cls.return_value.get_access_token = (
            AsyncMock(
                return_value="token"
            )
        )

        provider_cls.return_value = (
            fake_provider
        )

        result = await service.run(
            payload={
                "connection_id": 1,
                "folder": "Inbox",
                "download_attachments": False,
            },
            db=fake_db,
            mailbox_email="finance@example.com",
        )

    assert result["count"] == 1

    assert (
        result["messages"][0]["message_id"]
        == "message-002"
    )