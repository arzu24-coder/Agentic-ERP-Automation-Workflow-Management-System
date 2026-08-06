"""Pydantic schemas for workflows."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict


class WorkflowCreate(BaseModel):
    """Input for creating a workflow."""

    workflow_name: str
    email_connection_id: int
    workflow_json: dict[str, Any]
    status: str = "INACTIVE"
    created_by: Optional[str] = None


class WorkflowOut(BaseModel):
    """Read-model for a workflow."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    workflow_name: str
    email_connection_id: int
    workflow_json: dict[str, Any]
    status: str
    created_by: Optional[str] = None
    updated_by: Optional[str] = None
    created_at: datetime
    updated_at: datetime