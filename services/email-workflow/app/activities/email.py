"""Send Email activity adapter.

Reuses the existing ``EmailConnection`` model (email connection storage)
instead of creating a second email implementation. Template variables
(``{{node_id.data.field}}``) referencing previous activity outputs are
resolved by the generic dispatcher before ``run`` is called — this class
never hardcodes invoice (or any other activity's) field names.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.clients.email_sender import send_email
from app.db.session import SessionLocal
from app.models.email import EmailConnection


class EmailActivity(BaseActivity):
    """Adapter: EmailActivity -> (optional) EmailConnection lookup -> SMTP send."""

    activity_key = "email_send"

    async def run(
    self,
    input_data: dict[str, Any],
    config: dict[str, Any],
    context: dict[str, Any],
) -> dict[str, Any]:

        to = input_data.get("to") or config.get("to")
        subject = input_data.get("subject") or config.get("subject")
        body = (
        input_data.get("body")
        or config.get("body_template")
        or config.get("body")
        or ""
        )

        connection_id = config.get("connection_id") or input_data.get("connection_id")

        if not to or not subject:
            return build_result(
                False,
                error="'to' and 'subject' are required in email_send input/config",
                activity_key=self.activity_key,
            )

        connection: EmailConnection | None = None

        if connection_id is not None:
            async with SessionLocal() as db:
                connection = await db.get(EmailConnection, connection_id)

            if connection is None:
                return build_result(
                    False,
                    error=f"Email connection {connection_id!r} not found",
                    activity_key=self.activity_key,
                )

        try:
            message_id = await send_email(
                to=to,
                subject=subject,
                body=body,
                connection=connection,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to send email: {exc}",
                activity_key=self.activity_key,
            )

        return build_result(
            True,
            data={
                "message_id": message_id,
                "to": to,
            },
            activity_key=self.activity_key,
        )
