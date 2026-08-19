from pathlib import Path

import pytest

from app.services.outlook_storage import (
    OutlookAttachmentStorage,
    sanitize_filename,
)


def test_sanitize_filename():
    assert (
        sanitize_filename(
            "../../invoice.pdf"
        )
        == "invoice.pdf"
    )


def test_sanitize_windows_filename():
    assert (
        sanitize_filename(
            r"..\..\invoice.pdf"
        )
        == "invoice.pdf"
    )


def test_sanitize_empty_filename():
    assert (
        sanitize_filename("")
        == "attachment"
    )


def test_storage_path_is_unique():
    storage = OutlookAttachmentStorage(
        "storage/outlook/attachments"
    )

    first = storage.path_for(
        filename="invoice.pdf",
        message_id="message-001",
        attachment_id="attachment-001",
    )

    second = storage.path_for(
        filename="invoice.pdf",
        message_id="message-002",
        attachment_id="attachment-002",
    )

    assert first != second

    assert first.name.startswith(
        "attachment-001_"
    )

    assert second.name.startswith(
        "attachment-002_"
    )


@pytest.mark.asyncio
async def test_save_stream(tmp_path):
    storage = OutlookAttachmentStorage(
        str(tmp_path)
    )

    destination = tmp_path / "invoice.pdf"

    async def chunks():
        yield b"hello "
        yield b"world"

    size = await storage.save_stream(
        chunks(),
        destination,
        max_size_bytes=100,
    )

    assert size == 11

    assert destination.exists()

    assert destination.read_bytes() == (
        b"hello world"
    )


@pytest.mark.asyncio
async def test_save_stream_rejects_large_file(
    tmp_path,
):
    storage = OutlookAttachmentStorage(
        str(tmp_path)
    )

    destination = (
        tmp_path / "invoice.pdf"
    )

    async def chunks():
        yield b"1234567890"

    with pytest.raises(
        ValueError
    ):
        await storage.save_stream(
            chunks(),
            destination,
            max_size_bytes=5,
        )

    assert not destination.exists()

    partial_files = list(
        tmp_path.glob("*.part")
    )

    assert partial_files == []