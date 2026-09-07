"""Reply Email activity.

Replies to an existing message (resolved by its RFC822 ``message_id``). Sets
``In-Reply-To``/``References`` headers, quotes the original body, marks the
original ``\\Answered`` and appends the sent copy to the Sent folder.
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

        message_id = payload.get("message_id")
        body = payload.get("body")

        if not message_id or body is None:
            return build_result(
                False,
                error="'message_id' and 'body' are required for email_reply",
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

        try:
            connector = get_connector(provider, connection)
            data = await connector.reply_message(
                payload.get("folder", "INBOX"),
                message_id,
                body,
                reply_all=bool(payload.get("reply_all", False)),
                html=payload.get("html"),
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to reply to email: {exc}",
                activity_key=self.activity_key,
            )

        return build_result(True, data=data, activity_key=self.activity_key)
