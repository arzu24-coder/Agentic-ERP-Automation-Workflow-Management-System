from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


SUPPORTED_ATTACHMENT_EXTENSIONS = frozenset(
    {
        ".pdf",
        ".xlsx",
        ".xls",
        ".csv",
        ".xml",
        ".doc",
        ".docx",
    }
)


class OutlookEmailReceiveRequest(BaseModel):
    """
    Input contract for the isolated outlook_email_receive activity.

    This schema is intentionally separate from the existing
    email_receive activity.
    """

    model_config = ConfigDict(
        populate_by_name=True,
        extra="forbid",
    )

    connection_id: int = Field(..., gt=0)

    folder: str = Field(
        default="Inbox",
        min_length=1,
        max_length=255,
    )

    from_email: str | None = Field(
        default=None,
        alias="from",
        max_length=320,
    )

    subject_contains: str | None = Field(
        default=None,
        max_length=500,
    )

    received_after: datetime | None = None

    received_before: datetime | None = None

    has_attachments: bool | None = True

    is_read: bool | None = None

    download_attachments: bool = True

    process_all_matching_messages: bool = False

    max_messages: int = Field(
        default=50,
        ge=1,
        le=500,
    )

    supported_extensions: set[str] = Field(
        default_factory=lambda: set(SUPPORTED_ATTACHMENT_EXTENSIONS)
    )

    max_attachment_size_bytes: int = Field(
        default=25 * 1024 * 1024,
        ge=1,
        le=100 * 1024 * 1024,
    )

    @field_validator("folder")
    @classmethod
    def validate_folder(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("folder cannot be empty")

        return value

    @field_validator("from_email")
    @classmethod
    def normalize_email(cls, value: str | None) -> str | None:
        if value is None:
            return None

        value = value.strip().lower()

        if not value:
            return None

        if "@" not in value:
            raise ValueError("from_email must be a valid email address")

        return value

    @field_validator("subject_contains")
    @classmethod
    def normalize_subject(cls, value: str | None) -> str | None:
        if value is None:
            return None

        value = value.strip()

        return value or None

    @field_validator("received_after", "received_before")
    @classmethod
    def ensure_timezone(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None

        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)

        return value.astimezone(timezone.utc)

    @field_validator("supported_extensions")
    @classmethod
    def normalize_extensions(cls, value: set[str]) -> set[str]:
        normalized: set[str] = set()

        for extension in value:
            extension = extension.strip().lower()

            if not extension:
                continue

            if not extension.startswith("."):
                extension = f".{extension}"

            normalized.add(extension)

        if not normalized:
            raise ValueError(
                "supported_extensions must contain at least one extension"
            )

        return normalized


class OutlookEmailReceiveResponse(BaseModel):
    activity: Literal["outlook_email_receive"]
    provider: Literal["outlook"]
    folder: str
    count: int
    downloaded_attachments: int
    skipped_attachments: int
    messages: list[dict]