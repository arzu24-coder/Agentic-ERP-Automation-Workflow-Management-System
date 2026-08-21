"""Input schema for the Outlook email send activity."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class OutlookEmailSendRequest(BaseModel):
    """
    Input contract for the ``outlook_email_send`` activity.

    The values may come from either:

    - node.data.input
    - node.data.config

    The activity merges both before validation.
    """

    model_config = ConfigDict(
        extra="ignore",
        str_strip_whitespace=True,
    )

    connection_id: int = Field(
        ...,
        description="ID of the Outlook email connection",
    )

    to: str | list[str] = Field(
        ...,
        description="Recipient email address or list of recipients",
    )

    subject: str = Field(
        ...,
        min_length=1,
        description="Email subject",
    )

    body: str = Field(
        default="",
        description="Email body",
    )

    body_content_type: str = Field(
        default="Text",
        description="Microsoft Graph body type: Text or HTML",
    )

    save_to_sent_items: bool = Field(
        default=True,
        description="Whether to save the sent email in Sent Items",
    )

    @field_validator("to")
    @classmethod
    def validate_recipients(
        cls,
        value: str | list[str],
    ) -> str | list[str]:
        if isinstance(value, str):
            if not value.strip():
                raise ValueError(
                    "'to' cannot be empty"
                )

            return value.strip()

        recipients = [
            str(email).strip()
            for email in value
            if str(email).strip()
        ]

        if not recipients:
            raise ValueError(
                "'to' must contain at least one recipient"
            )

        return recipients

    @field_validator("body_content_type")
    @classmethod
    def validate_body_content_type(
        cls,
        value: str,
    ) -> str:
        normalized = value.strip().lower()

        mapping = {
            "text": "Text",
            "html": "HTML",
        }

        if normalized not in mapping:
            raise ValueError(
                "body_content_type must be "
                "'Text' or 'HTML'"
            )

        return mapping[normalized]

    def recipients(self) -> list[str]:
        """Return recipients as a normalized list."""
        if isinstance(self.to, str):
            return [self.to]

        return self.to


class OutlookEmailSendResult(BaseModel):
    """Normalized successful result metadata."""

    success: bool = True
    activity: str = "outlook_email_send"
    mailbox: str
    recipients: list[str]
    subject: str
    save_to_sent_items: bool
    provider_response: dict[str, Any] = Field(
        default_factory=dict
    )