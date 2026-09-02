"""IMAP connector shared by Gmail and Outlook providers."""

from __future__ import annotations

import asyncio
import email
import imaplib
import re
from contextlib import suppress
from email import policy
from email.message import Message
from pathlib import Path
from typing import Any

from app.config import settings
from app.connectors.email.base import EmailConnector, EmailConnectorError


class IMAPEmailConnector(EmailConnector):
    """Expose blocking IMAP operations through async methods."""

    default_host = ""
    default_port = 993

    def __init__(self, connection: Any) -> None:
        self.host = settings.imap_host or self.default_host
        self.port = settings.imap_port or self.default_port
        self.username = settings.imap_username or connection.email_address
        self.password = settings.imap_password
        self.use_tls = settings.imap_use_tls
        self._messages: dict[str, Message] = {}
        if not self.host or not self.username or not self.password:
            raise EmailConnectorError("IMAP host, username, and password are required")

    def _connect(self) -> imaplib.IMAP4:
        client: imaplib.IMAP4 = (
            imaplib.IMAP4_SSL(self.host, self.port) if self.use_tls else imaplib.IMAP4(self.host, self.port)
        )
        client.login(self.username, self.password)
        return client

    @staticmethod
    def _search_criteria(search: dict[str, Any]) -> list[str]:
        def quote(value: str) -> str:
            return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'

        criteria: list[str] = []
        if search.get("subject_contains"):
            criteria.append(f"SUBJECT {quote(search['subject_contains'])}")
        if search.get("from_email"):
            criteria.append(f"FROM {quote(search['from_email'])}")
        return criteria or ["ALL"]

    @staticmethod
    def _body_text(message: Message) -> str:
        parts = message.walk() if message.is_multipart() else [message]
        for part in parts:
            if part.get_content_type() == "text/plain" and not part.get_filename():
                return part.get_content()
        for part in parts:
            if part.get_content_type() == "text/html" and not part.get_filename():
                return re.sub(r"<[^>]+>", " ", part.get_content())
        return ""

    @staticmethod
    def _attachment_metadata(message_id: str, message: Message) -> list[dict[str, Any]]:
        result = []
        for index, part in enumerate(message.iter_attachments()):
            filename = part.get_filename() or f"attachment-{index}"
            result.append(
                {
                    "attachment_id": f"{message_id}:{index}",
                    "filename": filename,
                    "content_type": part.get_content_type(),
                    "size": len(part.get_payload(decode=True) or b""),
                }
            )
        return result

    def _list_messages_sync(self, folder: str, search: dict[str, Any]) -> list[dict[str, Any]]:
        client = self._connect()
        try:
            status, _ = client.select(folder, readonly=True)
            if status != "OK":
                raise EmailConnectorError(f"Unable to select mailbox folder {folder!r}")
            status, data = client.search(None, *self._search_criteria(search))
            if status != "OK":
                raise EmailConnectorError("IMAP search failed")

            result = []
            for uid in (data[0] or b"").split():
                status, fetched = client.fetch(uid, "(RFC822)")
                if status != "OK":
                    continue
                raw = next((item[1] for item in fetched if isinstance(item, tuple)), None)
                if not raw:
                    continue
                message = email.message_from_bytes(raw, policy=policy.default)
                message_id = message.get("Message-ID") or uid.decode()
                attachments = self._attachment_metadata(message_id, message)
                if search.get("has_attachment") is True and not attachments:
                    continue
                if search.get("has_attachment") is False and attachments:
                    continue
                self._messages[message_id] = message
                result.append(
                    {
                        "message_id": message_id,
                        "from": message.get("From"),
                        "to": message.get("To"),
                        "subject": message.get("Subject"),
                        "date": message.get("Date"),
                        "body_text": self._body_text(message),
                        "attachments": attachments,
                    }
                )
            return result
        except (imaplib.IMAP4.error, OSError) as exc:
            raise EmailConnectorError(f"Unable to read mailbox: {exc}") from exc
        finally:
            with suppress(Exception):
                client.logout()

    async def list_messages(self, folder: str, search: dict[str, Any]) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._list_messages_sync, folder, search)

    async def get_attachments(self, message_id: str) -> list[dict[str, Any]]:
        message = self._messages.get(message_id)
        if message is None:
            raise EmailConnectorError(f"Message {message_id!r} is not available")
        return self._attachment_metadata(message_id, message)

    def _download_attachment_sync(self, message_id: str, attachment_id: str, destination: str) -> str:
        message = self._messages.get(message_id)
        if message is None:
            raise EmailConnectorError(f"Message {message_id!r} is not available")
        try:
            index = int(attachment_id.rsplit(":", 1)[1])
        except (IndexError, ValueError) as exc:
            raise EmailConnectorError(f"Invalid attachment id {attachment_id!r}") from exc
        attachments = list(message.iter_attachments())
        if index >= len(attachments):
            raise EmailConnectorError(f"Attachment {attachment_id!r} is not available")
        part = attachments[index]
        filename = Path(part.get_filename() or f"attachment-{index}").name
        path = Path(destination) / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(part.get_payload(decode=True) or b"")
        return str(path)

    async def download_attachment(self, message_id: str, attachment_id: str, destination: str) -> str:
        return await asyncio.to_thread(self._download_attachment_sync, message_id, attachment_id, destination)
