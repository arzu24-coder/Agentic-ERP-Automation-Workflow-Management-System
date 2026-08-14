"""Pydantic schemas for workflows."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class WorkflowCreate(BaseModel):
    """Input for creating a workflow. Generic — no activity-specific fields."""

    workflow_name: str
    description: str | None = None
    workflow_json: dict[str, Any]
    status: str = "DRAFT"
    created_by: str | None = None


class WorkflowOut(BaseModel):
    """Read-model for a workflow."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    workflow_name: str
    description: str | None = None
    workflow_json: dict[str, Any]
    status: str
    version: int
    created_by: str | None = None
    updated_by: str | None = None
    created_at: datetime
    updated_at: datetime
