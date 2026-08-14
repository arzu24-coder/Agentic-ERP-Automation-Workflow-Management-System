"""Pydantic schemas for email connection requests and responses."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class EmailConnectionCreate(BaseModel):
    """Input for creating (or updating) an email connection."""

    model_config = ConfigDict(strict=False)

    owner_email: str
    connection_name: str | None = None
    email_address: str
    provider: str | None = None  # e.g. "gmail", "outlook"

    # Optional SMTP overrides used by the email_send activity to actually deliver mail.
    smtp_host: str | None = None
    smtp_port: int | None = None
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_use_tls: bool | None = None


class EmailConnectionOut(BaseModel):
    """Read-model for an email connection."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    owner_email: str
    connection_name: str | None = None
    email_address: str
    provider: str | None = None
    smtp_host: str | None = None
    smtp_port: int | None = None
    smtp_username: str | None = None
    smtp_use_tls: bool | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
