"""Tests for receive-email orchestration and activity validation."""

from __future__ import annotations

import pytest

from app.services.email_receives import receive_emails


class FakeConnector:
    async def list_messages(self, folder, search):
        self.folder = folder
        self.search = search
        return [{"message_id": "<message-1>", "attachments": []}]

    async def get_attachments(self, message_id):
        return [
            {
                "attachment_id": f"{message_id}:0",
                "filename": "invoice.pdf",
                "content_type": "application/pdf",
                "size": 3,
            },
            {
                "attachment_id": f"{message_id}:1",
                "filename": "notes.txt",
                "content_type": "text/plain",
                "size": 2,
            },
        ]

    async def download_attachment(self, message_id, attachment_id, destination):
        return f"{destination}/downloaded"


@pytest.mark.anyio
async def test_receive_emails_passes_search_and_filters_downloads():
    connector = FakeConnector()
    messages = await receive_emails(
        connection=None,
        provider="gmail",
        folder="INBOX",
        search={"subject_contains": "invoice", "has_attachment": True},
        attachment={"download": True, "file_type": "pdf"},
        attachment_directory="./attachments",
        connector=connector,
    )

    assert connector.folder == "INBOX"
    assert connector.search["subject_contains"] == "invoice"
    assert len(messages[0]["attachments"]) == 1
    assert messages[0]["attachments"][0]["filename"] == "invoice.pdf"
    assert messages[0]["attachments"][0]["storage_path"].endswith("/downloaded")


@pytest.mark.anyio
async def test_receive_emails_can_skip_attachment_downloads():
    connector = FakeConnector()
    messages = await receive_emails(
        connection=None,
        provider="gmail",
        folder="INBOX",
        search={},
        attachment={"download": False},
        attachment_directory="./attachments",
        connector=connector,
    )

    assert messages[0]["attachments"] == []
