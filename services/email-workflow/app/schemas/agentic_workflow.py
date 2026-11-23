"""Pydantic schemas for Agentic Workflows and Published Workflows."""

from __future__ import annotations

from datetime import datetime
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class AssignedUserSummary(BaseModel):
    """User details for workflow assignment display."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: str


class AgenticWorkflowAddRequest(BaseModel):
    """Input for Phase 1 'Add Workflow' modal dialog.

    Requires exactly:
    1. workflow_name
    2. assigned_to
    """

    model_config = ConfigDict(
        extra="allow",
        json_schema_extra={
            "example": {
                "workflow_name": "Invoice Extraction",
                "assigned_to": 1,
                "description": "Extract fields from invoices",
            }
        },
    )

    workflow_name: str = Field(..., min_length=1, max_length=255, description="Name of the workflow")
    assigned_to: int = Field(..., gt=0, description="User ID from existing Users table to assign")
    description: str | None = Field(default=None, description="Optional description of the workflow")

    @model_validator(mode="before")
    @classmethod
    def handle_assigned_user_id_alias(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "assigned_user_id" in data and "assigned_to" not in data:
                data["assigned_to"] = data["assigned_user_id"]
            if "name" in data and "workflow_name" not in data:
                data["workflow_name"] = data["name"]
        return data

    @field_validator("workflow_name")
    @classmethod
    def strip_and_validate(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Workflow name cannot be empty")
        return v.strip()


class AgenticWorkflowUpdate(BaseModel):
    """Input schema for updating workflow metadata."""

    workflow_name: str | None = None
    assigned_to: int | None = None
    description: str | None = None
    status: str | None = None
    updated_by: str | None = None


class DraftSaveRequest(BaseModel):
    """Input schema for team member saving a working draft in published_workflows."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "workflow_json": {
                    "nodes": [
                        {
                            "id": "start_1",
                            "type": "start",
                            "position": {"x": 250, "y": 100},
                            "data": {"label": "Start"},
                        },
                        {
                            "id": "end_1",
                            "type": "end",
                            "position": {"x": 250, "y": 300},
                            "data": {"label": "End"},
                        },
                    ],
                    "edges": [
                        {"id": "e1-2", "source": "start_1", "target": "end_1"}
                    ],
                }
            }
        }
    )

    workflow_json: dict[str, Any] = Field(..., description="Canvas graph JSON definition")

    @field_validator("workflow_json", mode="before")
    @classmethod
    def parse_workflow_json(cls, v: Any) -> Any:
        if isinstance(v, str):
            try:
                return json.loads(v)
            except Exception as exc:
                raise ValueError(f"Invalid JSON string: {exc}")
        return v


class WorkflowPublishRequest(BaseModel):
    """Input schema for team member publishing a workflow."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "bump_type": "patch",
                "release_comments": "Published initial version",
                "custom_version": None,
            }
        }
    )

    bump_type: Literal["patch", "minor", "major"] = Field(
        default="patch",
        description="Semantic version bump: patch (v1.0.0->v1.0.1), minor (->v1.1.0), major (->v2.0.0)",
    )
    release_comments: str | None = Field(default=None, description="Release comments")
    custom_version: str | None = Field(default=None, description="Explicit version (e.g. v2.0.0)")


class AgenticWorkflowOut(BaseModel):
    """Read schema for an Agentic Workflow item."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    workflow_name: str
    assigned_to: int
    assigned_user: AssignedUserSummary | None = None
    description: str | None = None
    status: str
    version: str
    created_by: str | None = None
    updated_by: str | None = None
    created_at: datetime
    updated_at: datetime


class PublishedWorkflowOut(BaseModel):
    """Read schema for a published or draft workflow canvas record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    workflow_id: int
    workflow_json: dict[str, Any]
    referenced_workflows: list[dict[str, Any]] = Field(default_factory=list)
    status: str
    version: str
    created_by: str | None = None
    published_by: str | None = None
    published_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class PublishedWorkflowListItem(BaseModel):
    """Read schema for Project Manager's Published Workflows view (Phase 5)."""

    model_config = ConfigDict(from_attributes=True)

    workflow_id: int
    published_id: int
    workflow_name: str
    assigned_member: AssignedUserSummary | None = None
    latest_published_version: str
    published_by: str | None = None
    published_at: datetime | str | None = None
    workflow_status: str = "PUBLISHED"
    total_versions: int = 1


class AvailablePublishedWorkflowItem(BaseModel):
    """Selectable published workflow item for Main Workflow creation (Phase 6)."""

    workflow_id: int
    workflow_name: str
    available_versions: list[dict[str, Any]]
    latest_version: str


class MainWorkflowSaveRequest(BaseModel):
    """Input schema for Project Manager saving the Main Workflow draft (Phase 6)."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "workflow_json": {
                    "nodes": [
                        {
                            "id": "start_1",
                            "type": "start",
                            "position": {"x": 250, "y": 100},
                            "data": {"label": "Start"},
                        }
                    ],
                    "edges": [],
                },
                "referenced_workflows": [
                    {"workflow_id": 1, "version": "v1.0.0"}
                ],
            }
        }
    )

    workflow_id: int | None = Field(default=None, description="Main workflow identifier")
    workflow_json: dict[str, Any] = Field(..., description="Canvas graph connecting published sub-workflows")
    referenced_workflows: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Pinned child workflows: [{'workflow_id': 1, 'version': 'v1.0.1'}]",
    )


class MainWorkflowPublishRequest(BaseModel):
    """Input schema for Project Manager publishing the Main Workflow (Phase 7)."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "bump_type": "patch",
                "release_comments": "Publish Master Pipeline v1.0.0",
            }
        }
    )

    bump_type: Literal["patch", "minor", "major"] = Field(
        default="patch",
        description="Version bump type: patch, minor, major",
    )
    release_comments: str | None = Field(default=None, description="Release notes for main workflow")
