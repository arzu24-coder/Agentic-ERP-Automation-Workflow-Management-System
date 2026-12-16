"""Pydantic schemas for workflows."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from app.activities.http_request import mask_http_node_secrets


import json


class WorkflowCreate(BaseModel):
    """Input for creating a workflow. Generic — no activity-specific fields."""

    workflow_name: str
    description: str | None = None
    workflow_json: dict[str, Any]
    status: str = "DRAFT"
    created_by: str | None = None
    project_id: int | None = None

    @field_validator("workflow_json", mode="before")
    @classmethod
    def parse_workflow_json(cls, v: Any) -> Any:
        if isinstance(v, str):
            try:
                return json.loads(v)
            except Exception as exc:
                raise ValueError(f"Invalid JSON string for workflow_json: {exc}")
        return v


class WorkflowUpdate(BaseModel):
    """Input for updating a workflow. All fields optional — only sent fields are applied."""

    workflow_name: str | None = None
    description: str | None = None
    workflow_json: dict[str, Any] | None = None
    status: str | None = None
    updated_by: str | None = None
    project_id: int | None = None

    @field_validator("workflow_json", mode="before")
    @classmethod
    def parse_workflow_json(cls, v: Any) -> Any:
        if isinstance(v, str):
            try:
                return json.loads(v)
            except Exception as exc:
                raise ValueError(f"Invalid JSON string for workflow_json: {exc}")
        return v


class WorkflowOut(BaseModel):
    """Read-model for a workflow."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int | None = None
    workflow_name: str
    description: str | None = None
    workflow_json: dict[str, Any]
    status: str
    version: int
    created_by: str | None = None
    updated_by: str | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator("workflow_json", mode="after")
    @classmethod
    def mask_secrets_on_read(cls, v: dict[str, Any]) -> dict[str, Any]:
        return mask_http_node_secrets(v)


class WorkflowDeleteRequest(BaseModel):
    ids: list[StrictInt] = Field(min_length=1)

    @field_validator("ids")
    @classmethod
    def validate_ids(cls, ids):
        if any(id <= 0 for id in ids):
            raise ValueError("IDs must be positive integers")
        return ids


class WorkflowDeleteResponse(BaseModel):
    status: str = "success"
    message: str
    deleted_count: int
    deleted_ids: list[int]
