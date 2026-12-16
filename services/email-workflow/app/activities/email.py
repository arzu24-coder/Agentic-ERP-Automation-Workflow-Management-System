"""Send Email activity."""

from __future__ import annotations

from typing import Any

from app.activities.base import (
    BaseActivity,
    build_result,
)
from app.clients.email_sender import (
    send_email,
)
from app.db.session import SessionLocal
from app.models.email import EmailConnection


class EmailActivity(BaseActivity):

    activity_key = "email_send"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:

        to = (
            input_data.get("to")
            or config.get("to")
        )

        cc = input_data.get("cc")
        if cc is None:
            cc = config.get("cc")

        bcc = input_data.get("bcc")
        if bcc is None:
            bcc = config.get("bcc")

        subject = (
            input_data.get("subject")
            or config.get("subject")
        )

        body = (
            input_data.get("body")
            or config.get("body_template")
            or config.get("body")
            or ""
        )

        # Injected by workflow executor from
        # upstream email_connection node.
        connection_id = config.get(
            "connection_id"
        )

        if not to or not subject:

            return build_result(
                False,
                error=(
                    "'to' and 'subject' are required "
                    "in email_send input/config"
                ),
                activity_key=self.activity_key,
            )

        if connection_id is None:

            return build_result(
                False,
                error=(
                    "email_send requires an "
                    "email_connection"
                ),
                activity_key=self.activity_key,
            )

        async with SessionLocal() as db:

            connection = await db.get(
                EmailConnection,
                connection_id,
            )

        if connection is None:

            return build_result(
                False,
                error=(
                    f"Email connection "
                    f"{connection_id!r} not found"
                ),
                activity_key=self.activity_key,
            )

        try:

            message_id = await send_email(
                to=to,
                cc=cc,
                bcc=bcc,
                subject=subject,
                body=body,
                connection=connection,
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to send email: {exc}"
                ),
                activity_key=self.activity_key,
            )

        return build_result(
            True,
            data={
                "message_id": message_id,
                "to": to,
                "cc": cc,
                "bcc": bcc,
            },
            activity_key=self.activity_key,
        )