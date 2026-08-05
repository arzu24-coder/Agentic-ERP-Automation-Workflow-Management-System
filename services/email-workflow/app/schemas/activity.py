"""Pydantic schemas for workflow activities."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class ActivityCreate(BaseModel):
    """Input for creating a workflow activity."""

    model_config = ConfigDict(strict=False)

    activity_name: str
    get_url: str
    post_url: str
    fields: list[str] | None = None


class ActivityOut(BaseModel):
    """Read-model for a workflow activity."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    activity_name: str
    get_url: str
    post_url: str
    fields: list | None = None
