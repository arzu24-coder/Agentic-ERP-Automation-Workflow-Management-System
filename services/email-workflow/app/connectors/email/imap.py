"""IMAP connector shared by Gmail and Outlook providers."""

from __future__ import annotations

import asyncio
import email
import imaplib
import re
import time
from contextlib import suppress
from datetime import date, datetime
from email import policy
from email.message import Message
from email.utils import getaddresses
from pathlib import Path
from typing import Any

from docforensic_common.security import decrypt

from app.clients.email_sender import send_email
from app.config import settings
from app.connectors.email.base import EmailConnector, EmailConnectorError


class IMAPEmailConnector(EmailConnector):
    """Expose blocking IMAP operations through async methods."""

    default_host = ""
    default_port = 993

    def __init__(self, connection: Any) -> None:
        self.connection = connection
        # Host/port come from the provider (connector subclass); connection
        # credentials win, service-wide settings are the dev fallback.
        self.host = self.default_host or settings.imap_host
        self.port = self.default_port or settings.imap_port
        self.username = getattr(connection, "email_address", None) or settings.imap_username
        self.password = (
            decrypt(connection.app_password)
            if getattr(connection, "app_password", None)
            else settings.imap_password
        )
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

    async def verify_login(self) -> tuple[bool, str | None]:
        """Attempt an IMAP login. Returns (ok, error)."""

        def _check() -> None:
            client = self._connect()
            with suppress(Exception):
                client.logout()

        try:
            await asyncio.to_thread(_check)
            return True, None
        except Exception as exc:  # noqa: BLE001 - surfaced to the caller as a message
            return False, str(exc)

    @staticmethod
    def _search_criteria(search: dict[str, Any]) -> list[str]:
        def quote(value: str) -> str:
            return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'

        criteria: list[str] = []
        if search.get("subject_contains"):
            criteria.append(f"SUBJECT {quote(search['subject_contains'])}")
        if search.get("from_email"):
            criteria.append(f"FROM {quote(search['from_email'])}")
        if search.get("to_email"):
            criteria.append(f"TO {quote(search['to_email'])}")
        if search.get("body_contains"):
            criteria.append(f"BODY {quote(search['body_contains'])}")
        if search.get("since"):
            criteria.append(f"SINCE {search['since']}")
        if search.get("before"):
            criteria.append(f"BEFORE {search['before']}")
        if search.get("unseen") is True:
            criteria.append("UNSEEN")
        if search.get("seen") is True:
            criteria.append("SEEN")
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
                has_attachment_filter = search.get("has_attachment")
                if has_attachment_filter is not None:
                    if bool(has_attachment_filter) and not attachments:
                        continue
                    if not bool(has_attachment_filter) and attachments:
                        continue
                self._messages[message_id] = message
                result.append(
                    {
                        "message_id": message_id,
                        "uid": uid.decode() if isinstance(uid, bytes) else str(uid),
                        "folder": folder,
                        "from": message.get("From"),
                        "to": message.get("To"),
                        "cc": message.get("Cc"),
                        "bcc": message.get("Bcc"),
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

    # ------------------------------------------------------------------
    # Mailbox mutation: search / reply / forward / move / delete.
    #
    # These operate on the RFC822 ``Message-ID`` header (what the workflow
    # engine passes around), not on IMAP UIDs, and never rely on
    # ``self._messages`` because a fresh connector is built per activity.
    # ------------------------------------------------------------------

    def _get_attachment_content_sync(
        self,
        message_id: str,
        attachment_id: str,
    ) -> bytes:
        """
        Read attachment bytes from the cached IMAP message.
        """

        message = self._messages.get(message_id)

        if message is None:
            raise EmailConnectorError(
                f"Message {message_id!r} is not available"
            )

        try:
            index = int(attachment_id.rsplit(":", 1)[1])
        except (IndexError, ValueError) as exc:
            raise EmailConnectorError(
                f"Invalid attachment ID: {attachment_id}"
            ) from exc

        attachments = list(message.iter_attachments())

        if index < 0 or index >= len(attachments):
            raise EmailConnectorError(
                f"Attachment {attachment_id!r} is not available"
            )

        content = attachments[index].get_payload(decode=True)

        return content or b""

    async def get_attachment_content(
        self,
        message_id: str,
        attachment_id: str,
    ) -> bytes:
        """
        Async wrapper for retrieving attachment bytes.
        """

        return await asyncio.to_thread(
            self._get_attachment_content_sync,
            message_id,
            attachment_id,
        )
    
    @property
    def _is_gmail(self) -> bool:
        return "gmail" in (self.host or "").lower()

    @staticmethod
    def _find_special_folder(client: imaplib.IMAP4, attr: bytes) -> str | None:
        """Find a mailbox advertising the given special-use attribute
        (e.g. ``b"\\\\Trash"``, ``b"\\\\Sent"``) via IMAP LIST.

        Folder names for special-use mailboxes (Trash/Sent/etc.) vary by
        provider and even by account locale/language (Gmail alone uses
        "[Gmail]/Trash", "[Gmail]/Bin", or a translated name depending on
        the account's language setting) — a hardcoded name silently fails
        on any account that doesn't match it. Discovering the real folder
        from the attributes IMAP itself reports avoids that.
        """
        status, folders = client.list()
        if status != "OK":
            return None

        for raw in folders or []:
            line = raw if isinstance(raw, bytes) else bytes(raw)
            if attr not in line:
                continue
            match = re.search(rb'"(?:/|\.)"\s+(.+)$', line)
            if not match:
                continue
            name = match.group(1).strip()
            if name.startswith(b'"') and name.endswith(b'"'):
                name = name[1:-1]
            return name.decode(errors="replace")

        return None

    def _sent_folder(self, client: imaplib.IMAP4) -> str:
        discovered = self._find_special_folder(client, b"\\Sent")
        if discovered:
            return discovered
        return "[Gmail]/Sent Mail" if self._is_gmail else "Sent"

    def _trash_folder(self, client: imaplib.IMAP4) -> str:
        discovered = self._find_special_folder(client, b"\\Trash")
        if discovered:
            return discovered
        return "[Gmail]/Trash" if self._is_gmail else "Trash"

    @staticmethod
    def _find_uid(client: imaplib.IMAP4, message_id: str) -> bytes:
        status, data = client.uid("SEARCH", None, f'HEADER Message-ID "{message_id}"')
        if status != "OK":
            raise EmailConnectorError("IMAP search failed while resolving message id")
        uids = (data[0] or b"").split()
        if not uids:
            raise EmailConnectorError(f"Message {message_id!r} not found")
        return uids[-1]

    @staticmethod
    def _fetch_message(client: imaplib.IMAP4, uid: bytes) -> Message:
        status, fetched = client.uid("FETCH", uid, "(RFC822)")
        if status != "OK":
            raise EmailConnectorError("Unable to fetch message")
        raw = next((item[1] for item in fetched if isinstance(item, tuple)), None)
        if not raw:
            raise EmailConnectorError("Message body was empty")
        return email.message_from_bytes(raw, policy=policy.default)

    @staticmethod
    def _collect_attachments(
        message: Message,
        filenames: list[str] | None = None,
    ) -> list[tuple[str, str, bytes]]:
        """Collect attachment (filename, content_type, bytes) tuples.

        When ``filenames`` is given, only attachments whose filename is in
        that list are collected — used to carry over just the attachments
        an upstream ``email_receive`` filter already selected, instead of
        every attachment on the original message.
        """
        wanted = (
            {name.lower() for name in filenames}
            if filenames is not None
            else None
        )
        items: list[tuple[str, str, bytes]] = []
        for index, part in enumerate(message.iter_attachments()):
            filename = part.get_filename() or f"attachment-{index}"
            if wanted is not None and filename.lower() not in wanted:
                continue
            items.append(
                (filename, part.get_content_type(), part.get_payload(decode=True) or b"")
            )
        return items

    def _load_original_sync(self, folder: str, message_id: str) -> Message:
        client = self._connect()
        try:
            status, _ = client.select(folder, readonly=True)
            if status != "OK":
                raise EmailConnectorError(f"Unable to select mailbox folder {folder!r}")
            return self._fetch_message(client, self._find_uid(client, message_id))
        except (imaplib.IMAP4.error, OSError) as exc:
            raise EmailConnectorError(f"Unable to read mailbox: {exc}") from exc
        finally:
            with suppress(Exception):
                client.logout()

    def _finalize_sent_sync(
        self,
        folder: str,
        message_id: str,
        raw_mime: bytes | None,
        mark_answered: bool,
    ) -> None:
        client = self._connect()
        try:
            if mark_answered:
                status, _ = client.select(folder, readonly=False)
                if status == "OK":
                    with suppress(Exception):
                        uid = self._find_uid(client, message_id)
                        client.uid("STORE", uid, "+FLAGS", "(\\Answered)")
            if raw_mime:
                with suppress(Exception):
                    client.append(
                        self._sent_folder(client),
                        "(\\Seen)",
                        imaplib.Time2Internaldate(time.time()),
                        raw_mime,
                    )
        finally:
            with suppress(Exception):
                client.logout()

    async def search_messages(self, folder: str, search: dict[str, Any]) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._list_messages_sync, folder, search)

    async def reply_message(
        self,
        folder: str,
        message_id: str,
        body: str,
        *,
        reply_all: bool = False,
        html: str | None = None,
        include_attachments: bool = False,
        attachment_filenames: list[str] | None = None,
    ) -> dict[str, Any]:
        original = await asyncio.to_thread(self._load_original_sync, folder, message_id)

        orig_msg_id = original.get("Message-ID")
        subject = (original.get("Subject") or "").strip()
        if not subject.lower().startswith("re:"):
            subject = f"Re: {subject}".strip()
        reply_to = original.get("Reply-To") or original.get("From") or ""

        references = " ".join(
            part for part in [original.get("References"), orig_msg_id] if part
        )

        cc: list[str] | None = None
        if reply_all:
            own = (self.username or "").lower()
            reply_to_addr = reply_to.lower()
            recipients = getaddresses(
                [original.get("To") or "", original.get("Cc") or ""]
            )
            cc = [
                addr
                for _, addr in recipients
                if addr and addr.lower() not in (own, reply_to_addr)
            ] or None

        quoted = "\n".join(
            f"> {line}" for line in self._body_text(original).splitlines()
        )
        full_body = f"{body}\n\n{quoted}" if quoted else body

        headers: dict[str, str] = {}
        if orig_msg_id:
            headers["In-Reply-To"] = orig_msg_id
        if references:
            headers["References"] = references

        attachments = (
            self._collect_attachments(original, attachment_filenames)
            if include_attachments
            else None
        )

        sent = await send_email(
            to=reply_to,
            subject=subject,
            body=full_body,
            cc=cc,
            headers=headers,
            html=html,
            attachments=attachments,
            return_mime=True,
            connection=self.connection,
        )
        new_id, raw_mime = sent if isinstance(sent, tuple) else (sent, None)

        await asyncio.to_thread(
            self._finalize_sent_sync, folder, message_id, raw_mime, True
        )
        return {
            "message_id": new_id,
            "in_reply_to": orig_msg_id,
            "to": reply_to,
            "cc": cc,
            "attachments": [name for name, _, _ in (attachments or [])],
        }

    async def forward_message(
        self,
        folder: str,
        message_id: str,
        to: str | list[str],
        *,
        comment: str = "",
        include_attachments: bool = True,
    ) -> dict[str, Any]:
        original = await asyncio.to_thread(self._load_original_sync, folder, message_id)

        subject = (original.get("Subject") or "").strip()
        if not subject.lower().startswith("fwd:"):
            subject = f"Fwd: {subject}".strip()

        digest = (
            f"From: {original.get('From')}\n"
            f"Date: {original.get('Date')}\n"
            f"Subject: {original.get('Subject')}\n"
            f"To: {original.get('To')}\n"
        )
        body = (
            (f"{comment}\n\n" if comment else "")
            + "---------- Forwarded message ----------\n"
            + digest
            + "\n"
            + self._body_text(original)
        )

        attachments = (
            self._collect_attachments(original) if include_attachments else None
        )
        recipients = [to] if isinstance(to, str) else list(to)

        sent = await send_email(
            to=recipients,
            subject=subject,
            body=body,
            attachments=attachments,
            return_mime=True,
            connection=self.connection,
        )
        new_id, raw_mime = sent if isinstance(sent, tuple) else (sent, None)

        await asyncio.to_thread(
            self._finalize_sent_sync, folder, message_id, raw_mime, False
        )
        return {
            "message_id": new_id,
            "to": recipients,
            "attachments": [name for name, _, _ in (attachments or [])],
        }

    def _move_message_sync(
        self, folder: str, message_id: str, dest_folder: str
    ) -> dict[str, Any]:
        client = self._connect()
        try:
            status, _ = client.select(folder, readonly=False)
            if status != "OK":
                raise EmailConnectorError(f"Unable to select mailbox folder {folder!r}")
            uid = self._find_uid(client, message_id)
            try:
                status, _ = client.uid("MOVE", uid, dest_folder)
            except imaplib.IMAP4.error:
                status = "NO"
            if status != "OK":
                status, _ = client.uid("COPY", uid, dest_folder)
                if status != "OK":
                    raise EmailConnectorError(
                        f"Unable to copy message to {dest_folder!r}"
                    )
                client.uid("STORE", uid, "+FLAGS", "(\\Deleted)")
                client.expunge()
            return {"message_id": message_id, "moved_to": dest_folder}
        except (imaplib.IMAP4.error, OSError) as exc:
            raise EmailConnectorError(f"Unable to move message: {exc}") from exc
        finally:
            with suppress(Exception):
                client.logout()

    async def move_message(
        self, folder: str, message_id: str, dest_folder: str
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._move_message_sync, folder, message_id, dest_folder
        )

    def _delete_message_sync(
        self, folder: str, message_id: str, hard: bool
    ) -> dict[str, Any]:
        client = self._connect()
        try:
            status, _ = client.select(folder, readonly=False)
            if status != "OK":
                raise EmailConnectorError(f"Unable to select mailbox folder {folder!r}")
            uid = self._find_uid(client, message_id)
            if hard:
                client.uid("STORE", uid, "+FLAGS", "(\\Deleted)")
                client.expunge()
            else:
                dest = self._trash_folder(client)
                try:
                    status, _ = client.uid("MOVE", uid, dest)
                except imaplib.IMAP4.error:
                    status = "NO"
                if status != "OK":
                    status, _ = client.uid("COPY", uid, dest)
                    if status != "OK":
                        raise EmailConnectorError(
                            f"Unable to copy message to trash folder {dest!r}"
                        )
                    client.uid("STORE", uid, "+FLAGS", "(\\Deleted)")
                    client.expunge()
            return {"message_id": message_id, "deleted": True, "hard": hard}
        except (imaplib.IMAP4.error, OSError) as exc:
            raise EmailConnectorError(f"Unable to delete message: {exc}") from exc
        finally:
            with suppress(Exception):
                client.logout()

    async def delete_message(
        self, folder: str, message_id: str, *, hard: bool = False
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._delete_message_sync, folder, message_id, hard
        )

    def _set_seen_sync(
        self, folder: str, message_id: str, read: bool
    ) -> dict[str, Any]:
        client = self._connect()
        try:
            status, _ = client.select(folder, readonly=False)
            if status != "OK":
                raise EmailConnectorError(f"Unable to select mailbox folder {folder!r}")
            uid = self._find_uid(client, message_id)
            sign = "+FLAGS" if read else "-FLAGS"
            client.uid("STORE", uid, sign, "(\\Seen)")
            return {"message_id": message_id, "read": read}
        except (imaplib.IMAP4.error, OSError) as exc:
            raise EmailConnectorError(f"Unable to update read status: {exc}") from exc
        finally:
            with suppress(Exception):
                client.logout()

    async def set_seen(
        self, folder: str, message_id: str, *, read: bool = True
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._set_seen_sync, folder, message_id, read
        )
