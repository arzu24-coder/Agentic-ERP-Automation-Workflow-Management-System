"""Email connection workflow activity.

This activity creates a new EmailConnection record using
the existing email_connections table.

The newly created connection is returned so downstream
email activities can use its connection_id.
"""

from __future__ import annotations

from typing import Any

from app.activities.base import BaseActivity, build_result
from app.db.session import SessionLocal
from app.models.email import EmailConnection


class EmailConnectionActivity(BaseActivity):
    """Create a new email connection."""

    activity_key = "email_connection"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:

        # Input values override config values.
        payload = {
            **config,
            **input_data,
        }

        connection_name = payload.get(
            "connection_name"
        )

        email_address = payload.get(
            "email_address"
        )

        provider = payload.get(
            "provider"
        )

        # Until user authentication is implemented,
        # use email_address as owner_email when owner_email
        # is not explicitly supplied.
        owner_email = (
            payload.get("owner_email")
            or email_address
        )

        # Required fields.
        if not connection_name:
            return build_result(
                False,
                error=(
                    "'connection_name' is required "
                    "for email_connection"
                ),
                activity_key=self.activity_key,
            )

        if not email_address:
            return build_result(
                False,
                error=(
                    "'email_address' is required "
                    "for email_connection"
                ),
                activity_key=self.activity_key,
            )

        if not provider:
            return build_result(
                False,
                error=(
                    "'provider' is required "
                    "for email_connection"
                ),
                activity_key=self.activity_key,
            )

        try:
            async with SessionLocal() as db:

                connection = EmailConnection(
                    owner_email=owner_email,
                    connection_name=connection_name,
                    email_address=email_address,
                    provider=provider,
                )

                db.add(connection)

                await db.commit()

                await db.refresh(connection)

                return build_result(
                    True,
                    data={
                        "connection_id": connection.id,
                        "owner_email": connection.owner_email,
                        "connection_name": (
                            connection.connection_name
                        ),
                        "email_address": (
                            connection.email_address
                        ),
                        "provider": connection.provider,
                    },
                    activity_key=self.activity_key,
                )

        except Exception as exc:

            return build_result(
                False,
                error=(
                    f"Failed to create email connection: "
                    f"{exc}"
                ),
                activity_key=self.activity_key,
            )