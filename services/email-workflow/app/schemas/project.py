"""Pydantic schemas for projects.

Supports project workspace creation matching the UI:
- Project Name *
- Version Name * (default 'v1.0')
- Description
- Project URL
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
    """

    project_name: str = Field(..., min_length=1, max_length=255, description="Name of the project workspace")
    version_name: str = Field(default="v1.0", min_length=1, max_length=100, description="Version tag of the project")
    description: str | None = Field(default=None, description="What this project workspace is for")
    project_url: str | None = Field(default=None, max_length=1024, description="Reference application or API endpoint URL")
    status: str = Field(default="ACTIVE", max_length=50, description="Project status (e.g. ACTIVE, ARCHIVED)")
    created_by: str | None = Field(default=None, max_length=255, description="Creator user or email")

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
        return data

    @field_validator("project_name", "version_name")
    @classmethod
    def strip_and_validate_non_empty(cls, v: str) -> str:
        if v is None or not v.strip():
            raise ValueError("Field cannot be empty or whitespace only")
        return v.strip()


class ProjectUpdate(BaseModel):
    """Input schema for updating an existing project workspace."""

    project_name: str | None = Field(default=None, min_length=1, max_length=255)
    version_name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = None
    project_url: str | None = Field(default=None, max_length=1024)
    status: str | None = Field(default=None, max_length=50)
    updated_by: str | None = Field(default=None, max_length=255)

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
    """Read schema for a project workspace."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_name: str
    version_name: str
    description: str | None = None
    project_url: str | None = None
    status: str
    created_by: str | None = None
    updated_by: str | None = None
    workflow_count: int = 0
    created_at: datetime
    updated_at: datetime


class ProjectDeleteRequest(BaseModel):
    """Input schema for batch deleting projects."""

    ids: list[StrictInt] = Field(min_length=1)

    @field_validator("ids")
    @classmethod
    def validate_ids(cls, ids: list[int]) -> list[int]:
        if any(i <= 0 for i in ids):
            raise ValueError("IDs must be positive integers")
        return ids


class ProjectDeleteResponse(BaseModel):
    """Response returned upon deleting projects."""

    status: str = "success"
    message: str
    deleted_count: int
    deleted_ids: list[int]
