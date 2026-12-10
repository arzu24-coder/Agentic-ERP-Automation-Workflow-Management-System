"""Pydantic schemas for Agentic Workflows and Published Workflows."""

from __future__ import annotations

from datetime import datetime
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.activities.http_request import mask_encrypted_values, mask_http_node_secrets


class AssignedUserSummary(BaseModel):
    """User details for workflow assignment display."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: str


class AgenticWorkflowAddRequest(BaseModel):
    """Input for Phase 1 'Add Workflow' modal dialog.

    Requires:
    1. workflow_name
    2. assigned_to
    Optional: version (defaults to 'v1.0.0')
    """

    model_config = ConfigDict(
        extra="allow",
        json_schema_extra={
            "example": {
                "workflow_name": "Invoice Extraction",
                "assigned_to": 1,
                "version": "v1.0.0",
            }
        },
    )

    workflow_name: str = Field(..., min_length=1, max_length=255, description="Name of the workflow")
    assigned_to: int = Field(..., gt=0, description="User ID from existing Users table to assign")
    version: str | None = Field(default="v1.0.0", description="Initial version tag (default: 'v1.0.0')")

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
    """Input for renaming a workflow and/or reassigning it to another user.

    Send only the fields to change; at least one is required. The canvas JSON is changed
    through ``PUT /{workflow_id}/draft``, not here.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "workflow_name": "Invoice Extraction v2",
                "assigned_to": 4,
            }
        },
    )

    workflow_name: str | None = Field(default=None, min_length=1, max_length=255, description="New workflow name")
    assigned_to: int | None = Field(default=None, gt=0, description="User ID from Users table to assign")

    @model_validator(mode="before")
    @classmethod
    def handle_aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            data = dict(data)
            if "assigned_user_id" in data and "assigned_to" not in data:
                data["assigned_to"] = data["assigned_user_id"]
            if "name" in data and "workflow_name" not in data:
                data["workflow_name"] = data["name"]
        return data

    @field_validator("workflow_name")
    @classmethod
    def strip_name(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if not v.strip():
            raise ValueError("Workflow name cannot be empty")
        return v.strip()

    @model_validator(mode="after")
    def require_a_field(self) -> AgenticWorkflowUpdate:
        if self.workflow_name is None and self.assigned_to is None:
            raise ValueError("Provide at least one of 'workflow_name' or 'assigned_to'")
        return self


class DraftSaveRequest(BaseModel):
    """Input schema for team member saving a working draft in published_workflows."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "version": "v1.0.0",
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
    version: str | None = Field(default=None, description="Optional working draft version tag from frontend")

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
    """Input schema for team member publishing a workflow matching the frontend Publish modal.

    Matches UI modal fields:
    - Version Name * (Radio: Patch / Minor / Major)
    - Release Comments (Textarea)
    - Proposed Version (Optional text, e.g. 1.0.0 / 1.1.0)
    """

    model_config = ConfigDict(
        extra="allow",
        json_schema_extra={
            "example": {
                "version_name": "minor",
                "release_comments": "Added new capabilities and bug fixes",
                "proposed_version": "1.1.0",
            }
        },
    )

    version_name: Literal["patch", "minor", "major"] | str = Field(
        default="patch",
        description="Version Name from modal radio selection: 'patch', 'minor', or 'major'",
    )
    release_comments: str | None = Field(
        default=None,
        description="Release comments from textarea",
    )
    proposed_version: str | None = Field(
        default=None,
        description="Proposed version displayed in modal (e.g. '1.0.0', '1.1.0')",
    )

    # Shorthand & backward-compatible aliases
    bump_type: Literal["patch", "minor", "major"] | None = Field(
        default=None,
        description="Alias for version_name",
    )
    version_type: str | None = Field(
        default=None,
        description="Alias for version_name",
    )
    version: str | None = Field(
        default=None,
        description="Alias for proposed_version",
    )
    custom_version: str | None = Field(
        default=None,
        description="Alias for proposed_version",
    )
    description: str | None = Field(
        default=None,
        description="Alias for release_comments",
    )
    comments: str | None = Field(
        default=None,
        description="Alias for release_comments",
    )
    notes: str | None = Field(
        default=None,
        description="Alias for release_comments",
    )

    @model_validator(mode="before")
    @classmethod
    def handle_modal_payload(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # 1. Normalize Release Comments
            desc = (
                data.get("release_comments")
                or data.get("comments")
                or data.get("description")
                or data.get("notes")
            )
            if desc is not None:
                cleaned_desc = str(desc).strip()
                data["release_comments"] = cleaned_desc
                data["description"] = cleaned_desc
                data["comments"] = cleaned_desc
                data["notes"] = cleaned_desc

            # 2. Normalize version_name / bump_type
            raw_ver_name = data.get("version_name")
            raw_bump = data.get("bump_type") or data.get("version_type")

            # Check if version_name has 'patch', 'minor', or 'major'
            bump_choice = None
            if isinstance(raw_ver_name, str):
                v_clean = raw_ver_name.lower().strip()
                if "minor" in v_clean:
                    bump_choice = "minor"
                elif "major" in v_clean:
                    bump_choice = "major"
                elif "patch" in v_clean:
                    bump_choice = "patch"

            if not bump_choice and isinstance(raw_bump, str):
                b_clean = raw_bump.lower().strip()
                if "minor" in b_clean:
                    bump_choice = "minor"
                elif "major" in b_clean:
                    bump_choice = "major"
                elif "patch" in b_clean:
                    bump_choice = "patch"

            if bump_choice:
                data["version_name"] = bump_choice
                data["bump_type"] = bump_choice

            # 3. Normalize proposed_version / version
            raw_version = (
                data.get("proposed_version")
                or data.get("version")
                or data.get("custom_version")
            )
            # If version_name was an actual semantic version like "1.0.0" or "v1.1.0"
            if not raw_version and isinstance(raw_ver_name, str) and not bump_choice:
                raw_version = raw_ver_name

            if raw_version:
                cleaned_v = str(raw_version).strip()
                data["proposed_version"] = cleaned_v
                data["version"] = cleaned_v
                data["custom_version"] = cleaned_v

        return data


class WorkflowPublishPreviewOut(BaseModel):
    """Details to populate the Publish Workflow modal in frontend."""

    workflow_id: int
    workflow_name: str
    current_published_version: str | None = None
    proposed_version: str
    proposed_versions: dict[str, str] = Field(
        default_factory=dict,
        description="Mapping of bump types ('patch', 'minor', 'major') to their proposed version strings",
    )
    is_first_publish: bool = False
    status: str


class AgenticWorkflowOut(BaseModel):
    """Read schema for an Agentic Workflow item."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    workflow_name: str
    assigned_to: int | None = None
    assigned_user: AssignedUserSummary | None = None
    workflow_json: dict[str, Any] | None = None
    status: str
    version: str
    created_by: str | None = None
    updated_by: str | None = None
    created_at: datetime
    updated_at: datetime
    # Filled by the project workflow list: the newest PUBLISHED version in published_workflows.
    latest_published_version: str | None = None
    published_at: datetime | None = None


class AgenticWorkflowDeleteResponse(BaseModel):
    """Response returned after deleting an agentic workflow."""

    status: str = "success"
    message: str
    workflow_id: int
    project_id: int
    deleted_published_versions: int = 0


class ProjectWorkflowRemoveResponse(BaseModel):
    """Response returned after removing a workflow (version) from a project version."""

    status: str = "success"
    message: str
    project_id: int
    project_version: str
    workflow_id: int
    workflow_name: str
    workflow_version: str
    deleted_published_versions: int = 0


class AgenticWorkflowVersionDeleteResponse(BaseModel):
    """Response returned after deleting a single published version of a workflow."""

    status: str = "success"
    message: str
    workflow_id: int
    project_id: int
    deleted_version: str
    remaining_versions: list[str] = Field(default_factory=list)
    current_version: str
    workflow_status: str

    @field_validator("workflow_json", mode="after")
    @classmethod
    def mask_secrets_on_read(cls, v: dict[str, Any] | None) -> dict[str, Any] | None:
        return mask_http_node_secrets(v) if v is not None else None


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
    release_comments: str | None = None
    created_by: str | None = None
    published_by: str | None = None
    published_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator("workflow_json", mode="after")
    @classmethod
    def mask_secrets_on_read(cls, v: dict[str, Any]) -> dict[str, Any]:
        return mask_http_node_secrets(v)


class PublishedWorkflowListItem(BaseModel):
    """Read schema for Project Manager's Published Workflows view (Phase 5)."""

    model_config = ConfigDict(from_attributes=True)

    workflow_id: int
    published_id: int
    workflow_name: str
    assigned_member: AssignedUserSummary | None = None
    latest_published_version: str
    release_comments: str | None = None
    published_by: str | None = None
    published_at: datetime | str | None = None
    workflow_status: str = "PUBLISHED"
    total_versions: int = 1
    published_at: datetime | str | None = None
    workflow_status: str = "PUBLISHED"
    total_versions: int = 1


class AvailablePublishedWorkflowItem(BaseModel):
    """Selectable published workflow item for Main Workflow creation (Phase 6)."""

    workflow_id: int
    workflow_name: str
    available_versions: list[dict[str, Any]]
    latest_version: str


class ImportableWorkflowVersion(BaseModel):
    """One published version of a workflow that can be imported into another project."""

    published_id: int
    version: str
    release_comments: str | None = None
    published_by: str | None = None
    published_at: datetime | None = None


class ImportableSourceProject(BaseModel):
    """A project that has at least one published agentic workflow (Import modal 'Source Project')."""

    project_id: int
    project_name: str | None = None
    workflow_count: int


class ImportableWorkflowItem(BaseModel):
    """A published agentic workflow (with all of its published versions) available for import."""

    source_project_id: int
    source_project_name: str | None = None
    source_workflow_id: int
    workflow_name: str
    assigned_member: AssignedUserSummary | None = None
    latest_version: str
    total_versions: int
    versions: list[ImportableWorkflowVersion]


class WorkflowImportRequest(BaseModel):
    """Body of ``POST /agentic-workflows/projects/{project_id}/import``.

    ``project_id`` in the path is the project to import INTO; this body describes what to import FROM:
    a specific published ``version`` of ``source_workflow_id`` in ``source_project_id``.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "source_project_id": 1,
                "source_project_name": "Finance Workspace",
                "source_workflow_id": 1,
                "version": "1.1.0",
                "workflow_name": "Invoice Extractions",
            }
        },
    )

    source_project_id: int = Field(..., gt=0, description="Project to import the workflow FROM")
    source_project_name: str | None = Field(
        default=None,
        max_length=255,
        description="Name of the source project (checked against source_project_id when given)",
    )
    source_workflow_id: int = Field(..., gt=0, description="Agentic workflow id in the source project")
    version: str = Field(..., min_length=1, max_length=50, description="Published version to import, e.g. '1.1.0'")
    workflow_name: str | None = Field(
        default=None,
        max_length=255,
        description="Workflow name in the target project (defaults to the source workflow's name)",
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_keys(cls, data: Any) -> Any:
        # Accept keys regardless of case, e.g. "Source_project_id".
        if isinstance(data, dict):
            return {k.lower() if isinstance(k, str) else k: v for k, v in data.items()}
        return data

    @field_validator("source_project_name", "workflow_name")
    @classmethod
    def strip_optional(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None

    @field_validator("version")
    @classmethod
    def strip_version(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("version cannot be empty")
        return v


class WorkflowImportOut(BaseModel):
    """Result of importing a published workflow version into a project."""

    workflow: AgenticWorkflowOut
    target_project_id: int
    source_project_id: int
    source_project_name: str | None = None
    source_workflow_id: int
    source_workflow_name: str
    source_version: str


class MainWorkflowSaveRequest(BaseModel):
    """Input schema for Project Manager saving the Main Workflow draft (Phase 6)."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "version": "v1.0.0",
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
    version: str | None = Field(default=None, description="Version tag from frontend")
    workflow_json: dict[str, Any] = Field(..., description="Canvas graph connecting published sub-workflows")
    referenced_workflows: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Pinned child workflows: [{'workflow_id': 1, 'version': 'v1.0.1'}]",
    )


class MainWorkflowPublishRequest(BaseModel):
    """Input schema for Project Manager publishing the Main Workflow (Phase 7)."""

    model_config = ConfigDict(
        extra="allow",
        json_schema_extra={
            "example": {
                "version_name": "minor",
                "release_comments": "Publish Master Pipeline v1.1.0",
                "proposed_version": "1.1.0",
            }
        },
    )

    version_name: Literal["patch", "minor", "major"] | str = Field(
        default="patch",
        description="Version Name from modal radio selection: 'patch', 'minor', or 'major'",
    )
    release_comments: str | None = Field(default=None, description="Release notes for main workflow")
    proposed_version: str | None = Field(default=None, description="Proposed version from frontend modal")
    workflow_json: dict[str, Any] = Field(
        default_factory=lambda: {"nodes": [], "edges": []},
        description="Master workflow canvas graph with nodes & edges directly from frontend",
    )
    referenced_workflows: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Published workflows referenced in this pipeline: [{'workflow_id': 1, 'version': '1.1.0'}]",
    )
    workflow_id: int | None = Field(
        default=None,
        description="Optional workflow_id for the main workflow (defaults to project_id * 1000 + 1)",
    )
    bump_type: Literal["patch", "minor", "major"] | None = Field(
        default=None,
        description="Alias for version_name",
    )
    version: str | None = Field(default=None, description="Alias for proposed_version")
    custom_version: str | None = Field(default=None, description="Alias for proposed_version")
    description: str | None = Field(default=None, description="Alias for release_comments")

    @model_validator(mode="before")
    @classmethod
    def handle_aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "canvas" in data and "workflow_json" not in data:
                data["workflow_json"] = data["canvas"]
            desc = (
                data.get("description")
                or data.get("release_comments")
                or data.get("comments")
                or data.get("notes")
            )
            if desc is not None:
                data["description"] = str(desc).strip()
                data["release_comments"] = str(desc).strip()

            raw_ver_name = data.get("version_name")
            raw_bump = data.get("bump_type") or data.get("version_type")

            bump_choice = None
            if isinstance(raw_ver_name, str):
                v_clean = raw_ver_name.lower().strip()
                if "minor" in v_clean:
                    bump_choice = "minor"
                elif "major" in v_clean:
                    bump_choice = "major"
                elif "patch" in v_clean:
                    bump_choice = "patch"

            if not bump_choice and isinstance(raw_bump, str):
                b_clean = raw_bump.lower().strip()
                if "minor" in b_clean:
                    bump_choice = "minor"
                elif "major" in b_clean:
                    bump_choice = "major"
                elif "patch" in b_clean:
                    bump_choice = "patch"

            if bump_choice:
                data["version_name"] = bump_choice
                data["bump_type"] = bump_choice

            raw_version = (
                data.get("proposed_version")
                or data.get("version")
                or data.get("custom_version")
            )
            if not raw_version and isinstance(raw_ver_name, str) and not bump_choice:
                raw_version = raw_ver_name

            if raw_version:
                data["proposed_version"] = str(raw_version).strip()
                data["version"] = str(raw_version).strip()
                data["custom_version"] = str(raw_version).strip()
        return data


from app.schemas.execution import ActivityExecutionOut


# ── Published API Response & Execution Schemas ────────────────────────────────


class ReleaseHistoryItem(BaseModel):
    """Release history item for published API modal."""

    model_config = ConfigDict(extra="allow")

    version: str = Field(description="Published version (e.g. 1.1.0)")
    comments: str = Field(default="", description="Release comments")
    publishedAt: str = Field(description="ISO 8601 UTC timestamp (e.g. 2026-11-30T08:09:29.796Z)")


class PublishedWorkflowItem(BaseModel):
    """Sub-workflow item in the published API response."""

    model_config = ConfigDict(extra="allow")

    id: str = Field(description="Workflow ID as string (e.g. '1', '2')")
    name: str = Field(description="Workflow name (e.g. Document Processing)")
    version: str = Field(description="Published version (e.g. 1.1.0)")
    status: str = Field(default="PUBLISHED", description="Workflow status")
    workflow_json: dict[str, Any] = Field(default_factory=dict, description="Canvas graph with nodes and edges")


class ProjectPublishedApiResponse(BaseModel):
    """View Published API modal response containing cURL, pre-filled input payload, and Temporal output."""

    curl: str = Field(default="", description="Ready-to-import cURL command with pre-filled input payload")
    input_payload: dict[str, Any] = Field(
        default_factory=dict,
        description="Pre-filled request body schema derived from the published workflow nodes",
    )
    output: dict[str, Any] = Field(
        default_factory=dict,
        description="Latest Temporal execution output (or expected Temporal output preview if not run yet)",
    )


class PublishedApiRunRequest(BaseModel):
    """Input payload for executing a published project workflow via POST /run/projects/{project_id}."""

    model_config = ConfigDict(
        extra="allow",
        json_schema_extra={
            "example": {
                "input_data": {
                    "file_url": "https://storage.example.com/documents/sample_invoice.pdf",
                    "file_name": "sample_invoice.pdf",
                    "url": "http://192.168.1.20:5173/",
                },
                "wait_for_result": True,
            }
        },
    )

    input_data: dict[str, Any] = Field(
        default_factory=dict,
        description="Runtime input variables/overrides passed into the published workflow pipeline",
    )
    version: str | None = Field(
        default=None,
        description="Optional published project version tag (defaults to latest published version)",
    )
    wait_for_result: bool = Field(
        default=True,
        description="If true, waits for Temporal completion and returns final output; if false, returns immediately with RUNNING status",
    )
    timeout_seconds: int = Field(
        default=120,
        ge=1,
        le=600,
        description="Maximum seconds to wait for Temporal execution result when wait_for_result=true",
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_flat_input_fields(cls, data: Any) -> Any:
        """Allow callers in Postman/cURL to pass either {'input_data': {...}} or flat keys directly."""
        if not isinstance(data, dict):
            return data
        reserved = {"input_data", "version", "wait_for_result", "timeout_seconds"}
        if "input_data" not in data:
            extra_inputs = {k: v for k, v in data.items() if k not in reserved}
            if extra_inputs:
                cleaned = {k: v for k, v in data.items() if k in reserved}
                cleaned["input_data"] = extra_inputs
                return cleaned
        return data


class PublishedApiRunResponse(BaseModel):
    """Execution response returned by POST /published-api/projects/{project_id}."""

    model_config = ConfigDict(from_attributes=True)

    execution_id: str
    project_id: str
    published_version: str
    status: str
    temporal_workflow_id: str | None = None
    temporal_run_id: str | None = None
    status_url: str | None = None
    stream_url: str | None = None
    output: Any = None
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    activities: list[ActivityExecutionOut] = Field(default_factory=list)

    @field_validator("output", mode="after")
    @classmethod
    def mask_output_secrets(cls, v: Any) -> Any:
        return mask_encrypted_values(v)



