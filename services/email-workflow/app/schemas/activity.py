"""Pydantic schemas for workflow activities (the activity catalog)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class ActivityCreate(BaseModel):
    """Input for creating an activity catalog entry."""

    model_config = ConfigDict(strict=False)

    activity_key: str
    activity_name: str
    category: str
    description: str | None = None
    version: str = "1.0"
    executor_type: str = "temporal"
    input_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None
    config_schema: dict[str, Any] | None = None
    is_active: bool = True
    created_by: str | None = None


class ActivityOut(BaseModel):
    """Read-model for an activity catalog entry."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    activity_key: str
    activity_name: str
    category: str
    description: str | None = None
    version: str
    executor_type: str
    input_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None
    config_schema: dict[str, Any] | None = None
    is_active: bool
    fields: list[str] = []
    created_by: str | None = None
    updated_by: str | None = None
    created_at: datetime
    updated_at: datetime
