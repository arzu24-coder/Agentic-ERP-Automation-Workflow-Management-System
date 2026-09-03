"""Gmail Reply activity.

Replies (optionally reply-all) to a single Gmail message. The message is
selected either explicitly (``folder`` + ``uid``) or by search criteria, in
which case the newest match is used. The reply is threaded (``In-Reply-To`` /
``References``) and sent through ``app.clients.email_sender.send_email``.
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


class GmailReplyRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    connection_id: int = Field(..., gt=0)
    folder: str = Field(default="INBOX", min_length=1, max_length=255)
    uid: str | None = None
    from_email: str | None = Field(default=None, alias="from", max_length=320)
    subject_contains: str | None = Field(default=None, max_length=500)
    comment: str = Field(default="")
    reply_all: bool = False

    @field_validator("folder")
    @classmethod
    def _validate_folder(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("folder cannot be empty")
        return value


class GmailReplyActivity(BaseActivity):
    """Reply to a Gmail message."""

    activity_key = "gmail_reply"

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
                error="gmail_reply requires an upstream email_connection",
                activity_key=self.activity_key,
            )

        try:
            request = GmailReplyRequest.model_validate(payload)
        except Exception as exc:
            return build_result(
                False,
                error=f"Invalid gmail_reply input: {exc}",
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
                    error="gmail_reply: no message matched the given criteria",
                    activity_key=self.activity_key,
                )
            data = await connector.reply_message(
                folder=request.folder,
                uid=uid,
                comment=request.comment,
                reply_all=request.reply_all,
            )
        except GmailConnectionError as exc:
            return build_result(False, error=str(exc), activity_key=self.activity_key)
        except Exception as exc:
            return build_result(
                False,
                error=f"Gmail reply failed: {exc}",
                activity_key=self.activity_key,
            )

        return build_result(True, data=data, activity_key=self.activity_key)
