"""Pydantic schemas for S3 connection requests and responses."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class S3ConnectionCreate(BaseModel):
    """Input for creating an S3 connection."""

    model_config = ConfigDict(strict=False)

    bucket_name: str
    region: str
    access_key_id: str
    secret_access_key: str


class S3ConnectionOut(BaseModel):
    """Read-model for an S3 connection (secrets are masked/omitted)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    bucket_name: str
    region: str
    access_key_id_masked: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class S3ConnectionUpdate(BaseModel):
    """Input for updating an existing S3 connection."""

    model_config = ConfigDict(strict=False)

    bucket_name: str | None = None
    region: str | None = None
    access_key_id: str | None = None
    secret_access_key: str | None = None
