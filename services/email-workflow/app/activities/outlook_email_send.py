"""Outlook email send workflow activity."""

from __future__ import annotations

from typing import Any

from app.activities.base import (
    BaseActivity,
    build_result,
)
from app.config import settings
from app.db.session import SessionLocal
from app.models.email import EmailConnection
from app.schemas.outlook_email_send import (
    OutlookEmailSendRequest,
)
from app.services.outlook_email_send import (
    OutlookEmailSendService,
)


class OutlookEmailSendActivity(
    BaseActivity
):
    """
    Send an Outlook email through Microsoft Graph.

    This activity is completely separate from:

    - email_send
    - email_receive
    - outlook_email_receive
    """

    activity_key = "outlook_email_send"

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

        connection_id = payload.get(
            "connection_id"
        )

        if connection_id is None:
            return build_result(
                False,
                error=(
                    "'connection_id' is required "
                    "for outlook_email_send"
                ),
                activity_key=self.activity_key,
            )

        try:
            request = (
                OutlookEmailSendRequest
                .model_validate(payload)
            )

        except Exception as exc:
            return build_result(
                False,
                error=(
                    "Invalid Outlook email send input: "
                    f"{exc}"
                ),
                activity_key=self.activity_key,
            )

        try:
            async with SessionLocal() as db:

                connection = await db.get(
                    EmailConnection,
                    request.connection_id,
                )

                if connection is None:
                    return build_result(
                        False,
                        error=(
                            f"Email connection "
                            f"{request.connection_id!r} "
                            "not found"
                        ),
                        activity_key=self.activity_key,
                    )

                provider = (
                    connection.provider
                    or ""
                ).casefold()

                if provider != "outlook":
                    return build_result(
                        False,
                        error=(
                            "The selected email connection "
                            "is not an Outlook connection"
                        ),
                        activity_key=self.activity_key,
                    )

                service = (
                    OutlookEmailSendService(
                        settings
                    )
                )

                data = await service.run(
                    mailbox_email=(
                        connection.email_address
                    ),
                    recipients=(
                        request.recipients()
                    ),
                    subject=request.subject,
                    body=request.body,
                    body_content_type=(
                        request.body_content_type
                    ),
                    save_to_sent_items=(
                        request.save_to_sent_items
                    ),
                )

        except Exception as exc:
            return build_result(
                False,
                error=(
                    "Failed to send Outlook email: "
                    f"{exc}"
                ),
                activity_key=self.activity_key,
            )

        return build_result(
            True,
            data=data,
            activity_key=self.activity_key,
        )