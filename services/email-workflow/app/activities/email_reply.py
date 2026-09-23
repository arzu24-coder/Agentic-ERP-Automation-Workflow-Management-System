"""Reply Email activity.

Replies to one or more existing messages (each resolved by its RFC822
``message_id``). Accepts ``messages`` — a single message object or a list of
them, typically bound straight from an ``email_receive`` activity's output
(e.g. ``{{email_receive_1.data.messages}}``) — plus ``reply_all`` and
``body``. No manual selection of ``to``/``cc``/``bcc``/``subject``/``folder``
is required: ``folder`` is read from each message, and
``In-Reply-To``/``References`` headers, recipients and subject are all
derived from the original message. The original body is quoted, the
original message is marked ``\\Answered`` and the sent copy is appended to
the Sent folder. A single legacy ``message_id``/``folder`` pair is still
accepted for backward compatibility.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.db.session import SessionLocal
from app.models.email import EmailConnection
from app.services.email_receives import get_connector


class EmailReplyActivity(BaseActivity):

    activity_key = "email_reply"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:

        payload = {**config, **input_data}

        connection_id = config.get("connection_id")
        provider = config.get("provider")

        if connection_id is None:
            return build_result(
                False,
                error="email_reply requires an email_connection",
                activity_key=self.activity_key,
            )

        if not provider:
            return build_result(
                False,
                error="Email provider was not provided by email_connection",
                activity_key=self.activity_key,
            )

        body = payload.get("body")
        if body is None:
            return build_result(
                False,
                error="'body' is required for email_reply",
                activity_key=self.activity_key,
            )

        messages = self._normalize_messages(payload)
        if not messages:
            return build_result(
                False,
                error=(
                    "email_reply requires an upstream email_receive "
                    "node with at least one matching message (or a "
                    "legacy 'message_id')"
                ),
                activity_key=self.activity_key,
            )

        async with SessionLocal() as db:
            connection = await db.get(EmailConnection, connection_id)

        if connection is None:
            return build_result(
                False,
                error=f"Email connection {connection_id!r} not found",
                activity_key=self.activity_key,
            )

        reply_all = payload.get("reply_all", False)
        include_attachments = payload.get("include_attachments", False)
        html = payload.get("html")

        try:
            connector = get_connector(provider, connection)
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to resolve email connector: {exc}",
                activity_key=self.activity_key,
            )

        replies: list[dict[str, Any]] = []
        success_count = 0

        for message in messages:
            message_id = message["message_id"]
            folder = message["folder"]
            attachment_filenames = message["attachment_filenames"]
            try:
                data = await connector.reply_message(
                    folder,
                    message_id,
                    body,
                    reply_all=reply_all,
                    html=html,
                    include_attachments=include_attachments,
                    attachment_filenames=attachment_filenames,
                )
            except Exception as exc:
                replies.append(
                    {
                        "message_id": message_id,
                        "success": False,
                        "error": f"Failed to reply to email: {exc}",
                    }
                )
                continue

            success_count += 1
            replies.append(
                {
                    "message_id": message_id,
                    "success": True,
                    "data": data,
                }
            )

        return build_result(
            success_count > 0,
            data={
                "replies": replies,
                "count": len(replies),
                "success_count": success_count,
            },
            error=None if success_count > 0 else "All replies failed",
            activity_key=self.activity_key,
        )

    @staticmethod
    def _normalize_messages(payload: dict[str, Any]) -> list[dict[str, Any]]:
        """Resolve 'messages' (or the legacy 'message_id'/'folder' pair) into
        a list of {"message_id", "folder", "attachment_filenames"} dicts,
        dropping entries without a message_id.

        ``attachment_filenames`` carries over the filenames an upstream
        ``email_receive`` node already filtered down to (its ``attachments``
        list), so a reply only re-attaches what matched that filter — not
        every attachment on the original message. It's ``None`` when the
        entry has no ``attachments`` field (legacy single message_id), which
        means "attach everything" when attachments are requested."""

        raw = payload.get("messages")

        if raw is None:
            message_id = payload.get("message_id")
            if not message_id:
                return []
            raw = [
                {
                    "message_id": message_id,
                    "folder": payload.get("folder") or "INBOX",
                }
            ]
        elif isinstance(raw, dict):
            raw = [raw]

        normalized: list[dict[str, Any]] = []
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            message_id = entry.get("message_id")
            if not message_id:
                continue

            attachments = entry.get("attachments")
            attachment_filenames = (
                [a.get("filename") for a in attachments if a.get("filename")]
                if isinstance(attachments, list)
                else None
            )

            normalized.append(
                {
                    "message_id": message_id,
                    "folder": entry.get("folder") or "INBOX",
                    "attachment_filenames": attachment_filenames,
                }
            )

        return normalized
