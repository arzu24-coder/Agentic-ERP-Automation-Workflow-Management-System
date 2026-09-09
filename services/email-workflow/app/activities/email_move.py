"""Move Email activity.

Moves a message (resolved by its RFC822 ``message_id``) from one folder/label
to another. Uses IMAP ``MOVE`` where supported, otherwise ``COPY`` + delete.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.db.session import SessionLocal
from app.models.email import EmailConnection
from app.services.email_receives import get_connector


class EmailMoveActivity(BaseActivity):

    activity_key = "email_move"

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
                error="email_move requires an email_connection",
                activity_key=self.activity_key,
            )

        if not provider:
            return build_result(
                False,
                error="Email provider was not provided by email_connection",
                activity_key=self.activity_key,
            )

        message_id = payload.get("message_id")
        dest_folder = payload.get("dest_folder")

        if not message_id or not dest_folder:
            return build_result(
                False,
                error="'message_id' and 'dest_folder' are required for email_move",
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
            data = await connector.move_message(
                payload.get("folder", "INBOX"),
                message_id,
                dest_folder,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to move email: {exc}",
                activity_key=self.activity_key,
            )

        return build_result(True, data=data, activity_key=self.activity_key)
