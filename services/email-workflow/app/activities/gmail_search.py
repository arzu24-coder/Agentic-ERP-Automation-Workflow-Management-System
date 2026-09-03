"""Gmail Search activity.

Searches a Gmail mailbox over IMAP by folder / uid / subject / from / date /
unseen / has-attachment and returns matching messages. Each result row is a
flat dict carrying the stable handle (``folder`` + ``uid``) plus the RFC822
``message_id`` so downstream activities (reply / forward / move / delete) can
act on a specific message.

The template resolver has no array indexing, so the output also exposes a flat
``first`` object for ``{{ gmail_search_x.data.first.uid }}`` style references.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.activities.base import BaseActivity, build_result
from app.activities.gmail_base import (
    GmailConnectionError,
    build_criteria,
    get_gmail_connector,
)


class GmailSearchRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    connection_id: int = Field(..., gt=0)
    folder: str = Field(default="INBOX", min_length=1, max_length=255)
    uid: str | None = None
    from_email: str | None = Field(default=None, alias="from", max_length=320)
    subject_contains: str | None = Field(default=None, max_length=500)
    since: date | None = None
    before: date | None = None
    unseen: bool | None = None
    has_attachment: bool | None = None
    max_messages: int = Field(default=50, ge=1, le=500)

    @field_validator("folder")
    @classmethod
    def _validate_folder(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("folder cannot be empty")
        return value

    @field_validator("from_email")
    @classmethod
    def _normalize_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().lower()
        if not value:
            return None
        if "@" not in value:
            raise ValueError("from must be a valid email address")
        return value

    @field_validator("subject_contains")
    @classmethod
    def _normalize_subject(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class GmailSearchActivity(BaseActivity):
    """Find messages in a Gmail mailbox."""

    activity_key = "gmail_search"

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
                error="gmail_search requires an upstream email_connection",
                activity_key=self.activity_key,
            )

        try:
            request = GmailSearchRequest.model_validate(payload)
        except Exception as exc:
            return build_result(
                False,
                error=f"Invalid gmail_search input: {exc}",
                activity_key=self.activity_key,
            )

        try:
            connector = await get_gmail_connector(request.connection_id)
            rows = await connector.search_messages(
                folder=request.folder,
                criteria=build_criteria(request),
                uid=request.uid,
                limit=request.max_messages,
            )
        except GmailConnectionError as exc:
            return build_result(False, error=str(exc), activity_key=self.activity_key)
        except Exception as exc:
            return build_result(
                False,
                error=f"Gmail search failed: {exc}",
                activity_key=self.activity_key,
            )

        return build_result(
            True,
            data={
                "messages": rows,
                "count": len(rows),
                "first": rows[0] if rows else None,
                "message_ids": [row.get("message_id") for row in rows],
            },
            activity_key=self.activity_key,
        )
