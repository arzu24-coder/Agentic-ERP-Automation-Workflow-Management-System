"""IMAP connector shared by Gmail and Outlook providers."""

from __future__ import annotations

import asyncio
import email
import imaplib
import re
from contextlib import suppress
from datetime import date, datetime
from email import policy
from email.message import EmailMessage, Message
from email.utils import getaddresses, parseaddr
from pathlib import Path
from typing import Any

from app.clients.email_sender import send_email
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

    # ── UID-based single-message operations ──────────────────────────────
    #
    # These use ``client.uid(...)`` so the handle (folder + UID) stays stable
    # as the mailbox changes — unlike ``list_messages`` above, which works on
    # sequence numbers and is kept as-is for the existing ``email_receive``.

    @staticmethod
    def _quote(value: str) -> str:
        return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'

    @classmethod
    def _uid_search_criteria(cls, criteria: dict[str, Any]) -> list[str]:
        def as_imap_date(value: Any) -> str | None:
            if value is None:
                return None
            if isinstance(value, (date, datetime)):
                return value.strftime("%d-%b-%Y")
            return str(value)

        parts: list[str] = []
        if criteria.get("subject_contains"):
            parts += ["SUBJECT", cls._quote(criteria["subject_contains"])]
        if criteria.get("from_email"):
            parts += ["FROM", cls._quote(criteria["from_email"])]
        since = as_imap_date(criteria.get("since"))
        if since:
            parts += ["SINCE", since]
        before = as_imap_date(criteria.get("before"))
        if before:
            parts += ["BEFORE", before]
        unseen = criteria.get("unseen")
        if unseen is True:
            parts.append("UNSEEN")
        elif unseen is False:
            parts.append("SEEN")
        return parts or ["ALL"]

    @staticmethod
    def _parse_fetch_meta(meta: bytes) -> tuple[str | None, list[str], bool]:
        text = meta.decode("utf-8", "replace")
        uid_match = re.search(r"UID\s+(\d+)", text)
        flags_match = re.search(r"FLAGS\s+\(([^)]*)\)", text)
        flags = flags_match.group(1).split() if flags_match else []
        has_attachment = '"attachment"' in text.lower()
        return (uid_match.group(1) if uid_match else None), flags, has_attachment

    def _fetch_headers_sync(
        self,
        folder: str,
        criteria: dict[str, Any],
        uid: str | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        client = self._connect()
        try:
            status, _ = client.select(folder, readonly=True)
            if status != "OK":
                raise EmailConnectorError(f"Unable to select mailbox folder {folder!r}")

            if uid:
                uids = [str(uid).encode()]
            else:
                status, data = client.uid("SEARCH", None, *self._uid_search_criteria(criteria))
                if status != "OK":
                    raise EmailConnectorError("IMAP search failed")
                uids = (data[0] or b"").split()
                uids.reverse()  # newest first (UIDs increase over time)
                uids = uids[: max(1, int(limit))]

            want_attachment = criteria.get("has_attachment")
            results: list[dict[str, Any]] = []

            for raw_uid in uids:
                status, fetched = client.uid(
                    "FETCH",
                    raw_uid,
                    "(RFC822.HEADER FLAGS BODYSTRUCTURE)",
                )
                if status != "OK":
                    continue

                meta = next((item[0] for item in fetched if isinstance(item, tuple)), b"")
                header_bytes = next((item[1] for item in fetched if isinstance(item, tuple)), None)
                if not header_bytes:
                    continue

                parsed_uid, flags, has_attachment = self._parse_fetch_meta(meta)
                message = email.message_from_bytes(header_bytes, policy=policy.default)

                if want_attachment is True and not has_attachment:
                    continue
                if want_attachment is False and has_attachment:
                    continue

                effective_uid = parsed_uid or raw_uid.decode()
                results.append(
                    {
                        "folder": folder,
                        "uid": effective_uid,
                        "id": f"{folder}:{effective_uid}",
                        "message_id": message.get("Message-ID"),
                        "from": message.get("From"),
                        "to": message.get("To"),
                        "subject": message.get("Subject"),
                        "date": message.get("Date"),
                        "seen": "\\Seen" in flags,
                        "has_attachment": has_attachment,
                    }
                )
            return results
        except (imaplib.IMAP4.error, OSError) as exc:
            raise EmailConnectorError(f"Unable to read mailbox: {exc}") from exc
        finally:
            with suppress(Exception):
                client.logout()

    async def search_messages(
        self,
        folder: str,
        criteria: dict[str, Any] | None = None,
        uid: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        return await asyncio.to_thread(
            self._fetch_headers_sync, folder, criteria or {}, uid, limit
        )

    def _fetch_raw_message_sync(self, folder: str, uid: str) -> EmailMessage:
        client = self._connect()
        try:
            status, _ = client.select(folder, readonly=True)
            if status != "OK":
                raise EmailConnectorError(f"Unable to select mailbox folder {folder!r}")
            status, fetched = client.uid("FETCH", str(uid), "(RFC822)")
            if status != "OK":
                raise EmailConnectorError(f"Unable to fetch message uid {uid!r}")
            raw = next((item[1] for item in fetched if isinstance(item, tuple)), None)
            if not raw:
                raise EmailConnectorError(f"Message uid {uid!r} not found in {folder!r}")
            return email.message_from_bytes(raw, policy=policy.default)
        except (imaplib.IMAP4.error, OSError) as exc:
            raise EmailConnectorError(f"Unable to read mailbox: {exc}") from exc
        finally:
            with suppress(Exception):
                client.logout()

    def _move_message_sync(self, folder: str, uid: str, dest_folder: str) -> None:
        client = self._connect()
        try:
            status, _ = client.select(folder)
            if status != "OK":
                raise EmailConnectorError(f"Unable to select mailbox folder {folder!r}")
            status, _ = client.uid("COPY", str(uid), dest_folder)
            if status != "OK":
                raise EmailConnectorError(
                    f"Unable to copy message uid {uid!r} to {dest_folder!r}"
                )
            client.uid("STORE", str(uid), "+FLAGS", "(\\Deleted)")
            client.expunge()
        except (imaplib.IMAP4.error, OSError) as exc:
            raise EmailConnectorError(f"Unable to move message: {exc}") from exc
        finally:
            with suppress(Exception):
                client.logout()

    def _delete_message_sync(self, folder: str, uid: str) -> None:
        client = self._connect()
        try:
            status, _ = client.select(folder)
            if status != "OK":
                raise EmailConnectorError(f"Unable to select mailbox folder {folder!r}")
            client.uid("STORE", str(uid), "+FLAGS", "(\\Deleted)")
            client.expunge()
        except (imaplib.IMAP4.error, OSError) as exc:
            raise EmailConnectorError(f"Unable to delete message: {exc}") from exc
        finally:
            with suppress(Exception):
                client.logout()

    def _flag_answered_sync(self, folder: str, uid: str) -> None:
        client = self._connect()
        try:
            if client.select(folder)[0] == "OK":
                client.uid("STORE", str(uid), "+FLAGS", "(\\Answered)")
        except (imaplib.IMAP4.error, OSError):
            pass
        finally:
            with suppress(Exception):
                client.logout()

    async def move_message(self, folder: str, uid: str, dest_folder: str) -> dict[str, Any]:
        await asyncio.to_thread(self._move_message_sync, folder, uid, dest_folder)
        return {"moved": True, "folder": folder, "uid": str(uid), "dest_folder": dest_folder}

    async def delete_message(
        self, folder: str, uid: str, hard: bool = False
    ) -> dict[str, Any]:
        if hard:
            await asyncio.to_thread(self._delete_message_sync, folder, uid)
        else:
            await asyncio.to_thread(
                self._move_message_sync, folder, uid, "[Gmail]/Trash"
            )
        return {"deleted": True, "hard": bool(hard), "folder": folder, "uid": str(uid)}

    @staticmethod
    def _prefixed_subject(subject: str | None, prefix: str) -> str:
        subject = (subject or "").strip()
        if subject.lower().startswith(prefix.lower()):
            return subject
        return f"{prefix} {subject}".strip()

    @staticmethod
    def _quote_original(original: Message) -> str:
        quoted = IMAPEmailConnector._body_text(original) or ""
        lines = quoted.splitlines() or [""]
        return "\n".join(f"> {line}" for line in lines)

    async def reply_message(
        self,
        folder: str,
        uid: str,
        comment: str,
        reply_all: bool = False,
    ) -> dict[str, Any]:
        original = await asyncio.to_thread(self._fetch_raw_message_sync, folder, uid)

        reply_to = original.get("Reply-To") or original.get("From") or ""
        to_addr = parseaddr(reply_to)[1]
        if not to_addr:
            raise EmailConnectorError("Original message has no reply address")

        cc_list: list[str] = []
        if reply_all:
            own = (self.username or "").casefold()
            seen: set[str] = {to_addr.casefold(), own}
            for _, addr in getaddresses(
                original.get_all("To", []) + original.get_all("Cc", [])
            ):
                addr = addr.strip()
                if addr and addr.casefold() not in seen:
                    seen.add(addr.casefold())
                    cc_list.append(addr)

        orig_message_id = original.get("Message-ID", "")
        orig_references = original.get("References", "")
        references = " ".join(part for part in [orig_references, orig_message_id] if part).strip()

        message_id = await send_email(
            to=to_addr,
            cc=cc_list or None,
            subject=self._prefixed_subject(original.get("Subject"), "Re:"),
            body=comment or "",
            extra_headers={
                "In-Reply-To": orig_message_id,
                "References": references,
            },
        )

        await asyncio.to_thread(self._flag_answered_sync, folder, uid)

        return {
            "replied": True,
            "folder": folder,
            "uid": str(uid),
            "to": to_addr,
            "cc": cc_list,
            "message_id": message_id,
        }

    async def forward_message(
        self,
        folder: str,
        uid: str,
        to: list[str],
        comment: str = "",
    ) -> dict[str, Any]:
        original = await asyncio.to_thread(self._fetch_raw_message_sync, folder, uid)

        recipients = [str(addr).strip() for addr in to if str(addr).strip()]
        if not recipients:
            raise EmailConnectorError("forward_message requires at least one recipient")

        header_block = "\n".join(
            f"{name}: {original.get(name, '')}"
            for name in ("From", "Date", "Subject", "To")
        )
        body = (
            f"{comment}\n\n"
            "---------- Forwarded message ----------\n"
            f"{header_block}\n\n"
            f"{self._body_text(original)}"
        )

        attachments: list[dict[str, Any]] = []
        for index, part in enumerate(original.iter_attachments()):
            attachments.append(
                {
                    "filename": part.get_filename() or f"attachment-{index}",
                    "content_type": part.get_content_type(),
                    "content": part.get_payload(decode=True) or b"",
                }
            )

        message_id = await send_email(
            to=recipients,
            subject=self._prefixed_subject(original.get("Subject"), "Fwd:"),
            body=body,
            attachments=attachments or None,
        )

        return {
            "forwarded": True,
            "folder": folder,
            "uid": str(uid),
            "to": recipients,
            "attachments": len(attachments),
            "message_id": message_id,
        }
