from __future__ import annotations

from typing import Any

from app.activities.base import (
    BaseActivity,
    build_result,
)
from app.db.session import SessionLocal
from app.models.email import EmailConnection
from app.schemas.outlook_email_receive import (
    OutlookEmailReceiveRequest,
)
from app.services.outlook_email_receive import (
    OutlookEmailReceiveService,
)


class OutlookEmailReceiveActivity(
    BaseActivity
):
    """
    Isolated Outlook email receive activity.

    IMPORTANT:
    This activity does not modify or call the existing
    email_receive activity.
    """

    activity_key = "outlook_email_receive"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:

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
                    "for outlook_email_receive"
                ),
                activity_key=self.activity_key,
            )

        try:
            request = (
                OutlookEmailReceiveRequest
                .model_validate(payload)
            )

        except Exception as exc:
            return build_result(
                False,
                error=f"Invalid Outlook email input: {exc}",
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
                    OutlookEmailReceiveService()
                )

                data = await service.run(
                    payload=request.model_dump(
                        by_alias=False
                    ),
                    db=db,
                    mailbox_email=connection.email_address,
                )

        except Exception as exc:
            return build_result(
                False,
                error=(
                    "Failed to receive Outlook email: "
                    f"{exc}"
                ),
                activity_key=self.activity_key,
            )

        return build_result(
            True,
            data=data,
            activity_key=self.activity_key,
        )