"""Receive Email activity."""

from __future__ import annotations

from typing import Any

from app.activities.base import (
    BaseActivity,
    build_result,
)
from app.db.session import SessionLocal
from app.models.email import EmailConnection
from app.services.email_receives import (
    receive_emails,
)


class EmailReceiveActivity(BaseActivity):

    activity_key = "email_receive"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:

        # Injected from upstream email_connection.
        connection_id = config.get(
            "connection_id"
        )

        provider = config.get(
            "provider"
        )

        if connection_id is None:

            return build_result(
                False,
                error=(
                    "email_receive requires an "
                    "email_connection"
                ),
                activity_key=self.activity_key,
            )

        if not provider:

            return build_result(
                False,
                error=(
                    "Email provider was not provided "
                    "by email_connection"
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

            messages = await receive_emails(
                connection=connection,
                provider=provider,
                folder=config.get(
                    "folder",
                    "INBOX",
                ),
                search=config.get(
                    "search",
                    {},
                ),
                attachment=config.get(
                    "attachment",
                    {},
                ),
                attachment_directory=config.get(
                    "attachment_directory",
                    "./data/email-attachments",
                ),
            )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to receive email: {exc}"
                ),
                activity_key=self.activity_key,
            )

        return build_result(
            True,
            data={
                "messages": messages,
                "count": len(messages),
            },
            activity_key=self.activity_key,
        )