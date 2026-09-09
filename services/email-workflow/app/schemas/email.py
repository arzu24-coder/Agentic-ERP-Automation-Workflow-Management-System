"""Pydantic schemas for email connection requests and responses."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class EmailConnectionCreate(BaseModel):
    """Input for creating (or updating) an email connection."""

    model_config = ConfigDict(strict=False)

    owner_email: str | None = None
    connection_name: str | None = None
    email_address: str
    provider: str | None = None  # e.g. "gmail", "outlook"
    app_password: str | None = None  # plaintext in; verified then stored encrypted, never returned


class EmailConnectionOut(BaseModel):
    """Read-model for an email connection."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    owner_email: str | None = None
    connection_name: str | None = None
    email_address: str
    provider: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class VerifyResult(BaseModel):
    """Result of an IMAP + SMTP login check for a connection."""

    imap_ok: bool
    smtp_ok: bool
    error: str | None = None
