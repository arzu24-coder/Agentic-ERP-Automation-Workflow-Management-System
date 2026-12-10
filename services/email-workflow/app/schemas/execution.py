"""Pydantic schemas for workflow/activity execution tracking."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

from app.activities.http_request import mask_encrypted_values


class RunWorkflowResponse(BaseModel):
    """Response returned immediately after starting a Temporal workflow run."""

    execution_id: str
    workflow_id: int
    temporal_workflow_id: str
    status: str


class ActivityExecutionOut(BaseModel):
    """Read-model for a single node's execution within a workflow run."""

    model_config = ConfigDict(from_attributes=True)

    node_id: str
    activity_key: str
    status: str
    input_data: dict[str, Any] | None = None
    output_data: Any = None
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None

    @field_validator("input_data", "output_data", mode="after")
    @classmethod
    def mask_secrets(cls, v: Any) -> Any:
        return mask_encrypted_values(v)


class WorkflowExecutionOut(BaseModel):
    """Read-model for a workflow execution, including its per-node activities."""

    model_config = ConfigDict(from_attributes=True)

    execution_id: str
    workflow_id: int | None = None
    project_id: int | None = None
    published_workflow_id: int | None = None
    published_version: str | None = None
    workflow_version: int | None = None
    temporal_workflow_id: str | None = None
    temporal_run_id: str | None = None
    status: str
    result: Any = None
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    activities: list[ActivityExecutionOut] = []

    @field_validator("result", mode="after")
    @classmethod
    def mask_result_secrets(cls, v: Any) -> Any:
        return mask_encrypted_values(v)


class ExecutionEventOut(BaseModel):
    """Wire shape for a single SSE event pushed by GET /executions/{id}/stream.

    Reused for both per-node ("activity") and whole-run ("workflow") events —
    node_id/activity_key are None for workflow-level events.
    """

    type: str
    node_id: str | None = None
    activity_key: str | None = None
    status: str
    input_data: dict[str, Any] | None = None
    output_data: Any = None
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None

    @field_validator("input_data", "output_data", mode="after")
    @classmethod
    def mask_secrets(cls, v: Any) -> Any:
        return mask_encrypted_values(v)
