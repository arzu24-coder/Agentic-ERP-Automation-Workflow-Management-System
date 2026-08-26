"""Email connection workflow activity.

This activity selects and validates an existing EmailConnection record.

It does not expose credentials and does not create a second connection table.
Its output is used by downstream email-related activities.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.db.session import SessionLocal
from app.models.email import EmailConnection


class EmailConnectionActivity(BaseActivity):
    """Select an existing stored email connection."""

    activity_key = "email_connection"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        connection_id = (
            config.get("connection_id")
            or input_data.get("connection_id")
        )

        if connection_id is None:
            return build_result(
                False,
                error=(
                    "'connection_id' is required for "
                    "email_connection"
                ),
                activity_key=self.activity_key,
            )

        try:
            connection_id = int(connection_id)
        except (TypeError, ValueError):
            return build_result(
                False,
                error="'connection_id' must be a valid integer",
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

        return build_result(
            True,
            data={
                "connection_id": connection.id,
                "connection_name": connection.connection_name,
                "email_address": connection.email_address,
                "provider": connection.provider,
            },
            activity_key=self.activity_key,
        )