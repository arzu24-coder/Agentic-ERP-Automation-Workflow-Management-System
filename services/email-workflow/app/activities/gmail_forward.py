"""Gmail Forward activity.

Forwards a single Gmail message (with its original attachments) to new
recipients. The message is selected explicitly (``folder`` + ``uid``) or by
search criteria (newest match).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.activities.base import BaseActivity, build_result
from app.activities.gmail_base import (
    GmailConnectionError,
    build_criteria,
    get_gmail_connector,
    resolve_uid,
)


class GmailForwardRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    connection_id: int = Field(..., gt=0)
    folder: str = Field(default="INBOX", min_length=1, max_length=255)
    uid: str | None = None
    from_email: str | None = Field(default=None, alias="from", max_length=320)
    subject_contains: str | None = Field(default=None, max_length=500)
    to: str | list[str] = Field(...)
    comment: str = Field(default="")

    @field_validator("folder")
    @classmethod
    def _validate_folder(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("folder cannot be empty")
        return value

    @field_validator("to")
    @classmethod
    def _validate_to(cls, value: str | list[str]) -> list[str]:
        items = [value] if isinstance(value, str) else list(value)
        recipients = [str(item).strip() for item in items if str(item).strip()]
        if not recipients:
            raise ValueError("'to' must contain at least one recipient")
        return recipients


class GmailForwardActivity(BaseActivity):
    """Forward a Gmail message to new recipients."""

    activity_key = "gmail_forward"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}

        if payload.get("connection_id") is None:
            return build_result(
                False,
                error="gmail_forward requires an upstream email_connection",
                activity_key=self.activity_key,
            )

        try:
            request = GmailForwardRequest.model_validate(payload)
        except Exception as exc:
            return build_result(
                False,
                error=f"Invalid gmail_forward input: {exc}",
                activity_key=self.activity_key,
            )

        try:
            connector = await get_gmail_connector(request.connection_id)
            uid = await resolve_uid(
                connector,
                request.folder,
                request.uid,
                build_criteria(request),
            )
            if not uid:
                return build_result(
                    False,
                    error="gmail_forward: no message matched the given criteria",
                    activity_key=self.activity_key,
                )
            data = await connector.forward_message(
                folder=request.folder,
                uid=uid,
                to=request.to,
                comment=request.comment,
            )
        except GmailConnectionError as exc:
            return build_result(False, error=str(exc), activity_key=self.activity_key)
        except Exception as exc:
            return build_result(
                False,
                error=f"Gmail forward failed: {exc}",
                activity_key=self.activity_key,
            )

        return build_result(True, data=data, activity_key=self.activity_key)
