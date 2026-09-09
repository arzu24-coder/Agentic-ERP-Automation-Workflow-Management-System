"""Delete Email activity.

Deletes a message (resolved by its RFC822 ``message_id``). By default this is
a soft delete (move to Trash); ``hard=True`` expunges it permanently.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.db.session import SessionLocal
from app.models.email import EmailConnection
from app.services.email_receives import get_connector


class EmailDeleteActivity(BaseActivity):

    activity_key = "email_delete"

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
                error="email_delete requires an email_connection",
                activity_key=self.activity_key,
            )

        if not provider:
            return build_result(
                False,
                error="Email provider was not provided by email_connection",
                activity_key=self.activity_key,
            )

        message_id = payload.get("message_id")

        if not message_id:
            return build_result(
                False,
                error="'message_id' is required for email_delete",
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
            data = await connector.delete_message(
                payload.get("folder", "INBOX"),
                message_id,
                hard=bool(payload.get("hard", False)),
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to delete email: {exc}",
                activity_key=self.activity_key,
            )

        return build_result(True, data=data, activity_key=self.activity_key)
