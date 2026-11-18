"""Pydantic schemas for projects.

Supports project workspace creation matching the UI:
- Project Name *
- Version Name * (default 'v1.0')
- Description
- Project URL
- Project Owner / Recent projects overview
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator


class ProjectCreate(BaseModel):
    """Input schema for creating a new project workspace.

    Handles standard field names as well as shorthand aliases:
    - project_name / name
    - version_name / version
    - project_url / url
    - user_id / userId
    """

    model_config = ConfigDict(extra="allow")

    user_id: int | None = Field(default=None, description="User ID of the project creator (e.g. 1, 2)")
    project_name: str = Field(..., min_length=1, max_length=255, description="Name of the project workspace")
    version_name: str = Field(default="v1.0", min_length=1, max_length=100, description="Version tag of the project")
    description: str | None = Field(default=None, description="What this project workspace is for")
    project_url: str | None = Field(default=None, max_length=1024, description="Reference application or API endpoint URL")
    status: str = Field(default="ACTIVE", max_length=50, description="Project status (default ACTIVE)")

    @model_validator(mode="before")
    @classmethod
    def handle_aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # Accept 'name' if 'project_name' is not provided
            if "name" in data and "project_name" not in data:
                data["project_name"] = data["name"]
            # Accept 'version' if 'version_name' is not provided
            if "version" in data and "version_name" not in data:
                data["version_name"] = str(data["version"])
            # Accept 'url' if 'project_url' is not provided
            if "url" in data and "project_url" not in data:
                data["project_url"] = data["url"]
            # Accept 'userId' as 'user_id'
            if "userId" in data and "user_id" not in data:
                data["user_id"] = data["userId"]
        return data

    @field_validator("project_name", "version_name")
    @classmethod
    def strip_and_validate_non_empty(cls, v: str) -> str:
        if v is None or not v.strip():
            raise ValueError("Field cannot be empty or whitespace only")
        return v.strip()


class ProjectUpdate(BaseModel):
    """Input schema for updating an existing project workspace."""

    user_id: int | None = None
    project_name: str | None = Field(default=None, min_length=1, max_length=255)
    version_name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = None
    project_url: str | None = Field(default=None, max_length=1024)
    status: str | None = Field(default=None, max_length=50)
    updated_by: str | None = Field(default=None, max_length=255)
    created_by: str | None = Field(default=None, max_length=255)

    @model_validator(mode="before")
    @classmethod
    def handle_aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "name" in data and "project_name" not in data:
                data["project_name"] = data["name"]
            if "version" in data and "version_name" not in data:
                data["version_name"] = str(data["version"])
            if "url" in data and "project_url" not in data:
                data["project_url"] = data["url"]
            if "project_owner" in data and "created_by" not in data:
                data["created_by"] = data["project_owner"]
            elif "owner" in data and "created_by" not in data:
                data["created_by"] = data["owner"]
            if "userId" in data and "user_id" not in data:
                data["user_id"] = data["userId"]
        return data

    @field_validator("project_name", "version_name")
    @classmethod
    def strip_and_validate(cls, v: str | None) -> str | None:
        if v is not None:
            if not v.strip():
                raise ValueError("Field cannot be empty or whitespace only")
            return v.strip()
        return v


class ProjectOut(BaseModel):
    """Read schema for a project workspace matching UI."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int | None = None
    project_name: str
    version_name: str
    description: str | None = None
    project_url: str | None = None
    status: str
    created_by: str | None = None
    project_owner: str | None = None
    updated_by: str | None = None
    workflow_count: int = 0
    total_workflows: int = 0
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="before")
    @classmethod
    def populate_computed_aliases(cls, data: Any) -> Any:
        if hasattr(data, "__dict__"):
            c_by = getattr(data, "created_by", None)
            w_count = getattr(data, "workflow_count", 0)
            return {
                "id": data.id,
                "user_id": getattr(data, "user_id", None),
                "project_name": data.project_name,
                "version_name": data.version_name,
                "description": data.description,
                "project_url": data.project_url,
                "status": data.status,
                "created_by": c_by,
                "project_owner": getattr(data, "project_owner", c_by),
                "updated_by": getattr(data, "updated_by", None),
                "workflow_count": w_count,
                "total_workflows": getattr(data, "total_workflows", w_count),
                "created_at": data.created_at,
                "updated_at": data.updated_at,
            }
        elif isinstance(data, dict):
            if "project_owner" not in data and "created_by" in data:
                data["project_owner"] = data["created_by"]
            if "total_workflows" not in data and "workflow_count" in data:
                data["total_workflows"] = data["workflow_count"]
        return data


class ProjectOverviewOut(BaseModel):
    """Overview statistics and recent projects for the Dashboard."""

    total_projects: int = 0
    total_workflows: int = 0
    active_projects: int = 0
    recent_projects: list[ProjectOut] = []


class ProjectDeleteRequest(BaseModel):
    """Input schema for deleting one or multiple projects."""

    ids: list[int] = Field(default_factory=list, description="List of project IDs to delete")

    @model_validator(mode="before")
    @classmethod
    def handle_single_or_multi_id(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # Accept single 'id' e.g. {"id": 1}
            if "id" in data and "ids" not in data:
                data["ids"] = [data["id"]]
            elif "ids" in data and isinstance(data["ids"], int):
                data["ids"] = [data["ids"]]
        elif isinstance(data, (list, tuple)):
            data = {"ids": list(data)}
        elif isinstance(data, int):
            data = {"ids": [data]}
        return data

    @field_validator("ids")
    @classmethod
    def validate_ids(cls, ids: list[int]) -> list[int]:
        if not ids:
            raise ValueError("At least one project ID must be provided")
        if any(i <= 0 for i in ids):
            raise ValueError("IDs must be positive integers")
        return list(dict.fromkeys(ids))


class ProjectDeleteResponse(BaseModel):
    """Response returned upon deleting projects."""

    status: str = "success"
    message: str
    deleted_count: int
    deleted_ids: list[int]
