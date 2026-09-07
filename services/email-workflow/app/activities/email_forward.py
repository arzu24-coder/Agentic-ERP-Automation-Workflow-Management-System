"""Forward Email activity.

Forwards an existing message (resolved by its RFC822 ``message_id``) to new
recipients, optionally carrying the original attachments and a comment.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.db.session import SessionLocal
from app.models.email import EmailConnection
from app.services.email_receives import get_connector


class EmailForwardActivity(BaseActivity):

    activity_key = "email_forward"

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
                error="email_forward requires an email_connection",
                activity_key=self.activity_key,
            )

        if not provider:
            return build_result(
                False,
                error="Email provider was not provided by email_connection",
                activity_key=self.activity_key,
            )

        message_id = payload.get("message_id")
        to = payload.get("to")

        if not message_id or not to:
            return build_result(
                False,
                error="'message_id' and 'to' are required for email_forward",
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
            data = await connector.forward_message(
                payload.get("folder", "INBOX"),
                message_id,
                to,
                comment=payload.get("comment", "") or "",
                include_attachments=bool(
                    payload.get("include_attachments", True)
                ),
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to forward email: {exc}",
                activity_key=self.activity_key,
            )

        return build_result(True, data=data, activity_key=self.activity_key)
