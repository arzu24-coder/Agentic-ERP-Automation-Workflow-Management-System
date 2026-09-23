"""Search Email activity.

Searches a mailbox folder with IMAP criteria and returns matching message
metadata (including ``uid`` and ``folder`` so downstream reply/forward/move/
delete activities can act on the results).
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.db.session import SessionLocal
from app.models.email import EmailConnection
from app.services.email_receives import get_connector


class EmailSearchActivity(BaseActivity):

    activity_key = "email_search"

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
                error="email_search requires an email_connection",
                activity_key=self.activity_key,
            )

        if not provider:
            return build_result(
                False,
                error="Email provider was not provided by email_connection",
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
            messages = await connector.search_messages(
                payload.get("folder") or "INBOX",
                payload.get("search", {}) or {},
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to search mailbox: {exc}",
                activity_key=self.activity_key,
            )

        return build_result(
            True,
            data={"messages": messages, "count": len(messages)},
            activity_key=self.activity_key,
        )
