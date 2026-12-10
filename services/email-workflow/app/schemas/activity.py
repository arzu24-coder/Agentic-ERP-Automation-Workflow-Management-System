"""Pydantic schemas for workflow activities (the activity catalog)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

HTTP_API_PROPERTY_ORDER: tuple[str, ...] = (
    "method",
    "url",
    "auth_type",
    "username",
    "password",
    "token",
    "api_key",
    "api_secret",
    "headers",
    "query_params",
    "body_type",
    "body",
    "files",
    "file_field_name",
    "timeout",
)


def _reorder_http_schema(schema: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(schema, dict) or not isinstance(schema.get("properties"), dict):
        return schema
    props = schema["properties"]
    ordered_props: dict[str, Any] = {}
    for key in HTTP_API_PROPERTY_ORDER:
        if key in props:
            ordered_props[key] = props[key]
    for key, val in props.items():
        if key not in ordered_props:
            ordered_props[key] = val
    return {**schema, "properties": ordered_props}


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
    created_by: str | None = None
    updated_by: str | None = None
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def ensure_http_property_sequence(self) -> "ActivityOut":
        """Restore deterministic field ordering for http_api_request after PostgreSQL JSONB reads."""
        if self.activity_key == "http_api_request":
            self.input_schema = _reorder_http_schema(self.input_schema)
            self.config_schema = _reorder_http_schema(self.config_schema)
        return self


class ActivityDeleteRequest(BaseModel):
    ids: list[StrictInt] = Field(min_length=1)

    @field_validator("ids")
    @classmethod
    def validate_ids(cls, ids):
        if any(id <= 0 for id in ids):
            raise ValueError("IDs must be positive integers")
        return ids


class ActivityDeleteResponse(BaseModel):
    status: str = "success"
    message: str
    deleted_count: int
    deleted_ids: list[int]

