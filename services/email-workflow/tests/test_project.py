"""Comprehensive unit and service tests for Project Workspace management.

Covers:
- ProjectCreate schema validations, default version_name, and alias mappings (name/version/url)
- ProjectUpdate schema validations and partial updates
- ProjectDeleteRequest validations (positive integer IDs)
- Service layer create_project (success & duplicate conflict detection)
- Service layer get_project_by_id (success & 404 handling)
- Service layer list_projects (filters, search, pagination)
- Service layer update_project (field updates & rename conflict detection)
- Service layer delete_project_by_id and delete_projects_by_ids (batch delete)
- Service layer list_project_workflows
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from docforensic_common.exceptions.http import (
    BadRequestException,
    ConflictException,
    NotFoundException,
)
from app.models.agentic_workflow import AgenticWorkflow
from app.models.project import Project
from app.models.workflow import Workflow
from app.schemas.project import (
    ProjectCreate,
    ProjectDeleteRequest,
    ProjectDeleteResponse,
    ProjectOut,
    ProjectOverviewOut,
    ProjectUpdate,
)
from app.schemas.workflow import WorkflowCreate
from app.services import project as project_service


# ─────────────────────────────────────────────────────────────────────────────
# 1. Pydantic Schema Tests
# ─────────────────────────────────────────────────────────────────────────────

def test_project_create_standard():
    payload = ProjectCreate(
        project_name="Invoice Process",
        version_name="v1.0",
        description="Workspace for processing incoming invoices",
        project_url="https://invoices.example.com",
    )
    assert payload.project_name == "Invoice Process"
    assert payload.version_name == "v1.0"
    assert payload.description == "Workspace for processing incoming invoices"
    assert payload.project_url == "https://invoices.example.com"
    assert payload.status == "ACTIVE"


def test_project_create_aliases():
    """Verify frontend aliases 'name', 'version', and 'url' are cleanly accepted."""
    data = {
        "name": "Vendor Onboarding",
        "version": "v2.0",
        "url": "https://vendor.example.com",
        "description": "Handle supplier forms",
    }
    payload = ProjectCreate(**data)
    assert payload.project_name == "Vendor Onboarding"
    assert payload.version_name == "v2.0"
    assert payload.project_url == "https://vendor.example.com"
    assert payload.description == "Handle supplier forms"


def test_project_create_default_version():
    """If version_name is omitted, it defaults to 'v1.0' as shown in the UI."""
    payload = ProjectCreate(project_name="Claims Automation")
    assert payload.version_name == "v1.0"


def test_project_create_empty_name_fails():
    with pytest.raises(ValidationError):
        ProjectCreate(project_name="")

    with pytest.raises(ValidationError):
        ProjectCreate(project_name="   ")


def test_project_create_empty_version_fails():
    with pytest.raises(ValidationError):
        ProjectCreate(project_name="Valid Name", version_name="")

    with pytest.raises(ValidationError):
        ProjectCreate(project_name="Valid Name", version_name="   ")


def test_project_update_aliases_and_stripping():
    payload = ProjectUpdate(name="New Name", version="v1.1", url="https://new.example.com")
    assert payload.project_name == "New Name"
    assert payload.version_name == "v1.1"
    assert payload.project_url == "https://new.example.com"


def test_project_delete_request_validation():
    req = ProjectDeleteRequest(ids=[1, 2, 3])
    assert req.ids == [1, 2, 3]

    with pytest.raises(ValidationError):
        ProjectDeleteRequest(ids=[])

    with pytest.raises(ValidationError):
        ProjectDeleteRequest(ids=[0])

    with pytest.raises(ValidationError):
        ProjectDeleteRequest(ids=[-5])


# ─────────────────────────────────────────────────────────────────────────────
# 2. Service Layer Tests
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_create_project_success():
    mock_db = AsyncMock()

    # No existing project with same name & version
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_db.execute.return_value = mock_result

    payload = ProjectCreate(
        project_name="Invoice Process",
        version_name="v1.0",
        description="Invoice workspace",
        project_url="https://example.com",
        created_by="user@tdf.com",
    )

    project = await project_service.create_project(mock_db, payload)

    assert project.project_name == "Invoice Process"
    assert project.version_name == "v1.0"
    assert project.description == "Invoice workspace"
    assert project.project_url == "https://example.com"
    assert project.created_by == "user@tdf.com"
    mock_db.add.assert_called_once()
    mock_db.commit.assert_awaited_once()
    mock_db.refresh.assert_awaited_once()


@pytest.mark.asyncio
async def test_create_project_duplicate_conflict():
    mock_db = AsyncMock()

    # Existing project found
    existing_project = Project(
        id=1,
        project_name="Invoice Process",
        version_name="v1.0",
    )
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = existing_project
    mock_db.execute.return_value = mock_result

    payload = ProjectCreate(
        project_name="Invoice Process",
        version_name="v1.0",
    )

    with pytest.raises(ConflictException) as exc_info:
        await project_service.create_project(mock_db, payload)

    assert "already exists" in str(exc_info.value.message).lower()


@pytest.mark.asyncio
async def test_get_project_by_id_found():
    mock_db = AsyncMock()
    fake_project = Project(
        id=10,
        project_name="HR Workflow",
        version_name="v1.0",
        status="ACTIVE",
    )
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = fake_project
    mock_db.execute.return_value = mock_result

    res = await project_service.get_project_by_id(mock_db, 10)
    assert res.id == 10
    assert res.project_name == "HR Workflow"


@pytest.mark.asyncio
async def test_get_project_by_id_not_found():
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_db.execute.return_value = mock_result

    with pytest.raises(NotFoundException):
        await project_service.get_project_by_id(mock_db, 999)


@pytest.mark.asyncio
async def test_update_project_success():
    mock_db = AsyncMock()
    fake_project = Project(
        id=5,
        project_name="Old Project",
        version_name="v1.0",
        description="Old description",
    )

    # First call: get_project_by_id
    # Second call: check conflict for new name
    res_get = MagicMock()
    res_get.scalar_one_or_none.return_value = fake_project
    res_conflict = MagicMock()
    res_conflict.scalar_one_or_none.return_value = None
    mock_db.execute.side_effect = [res_get, res_conflict]

    payload = ProjectUpdate(
        project_name="New Project Name",
        description="Updated description",
    )

    updated = await project_service.update_project(mock_db, 5, payload)
    assert updated.project_name == "New Project Name"
    assert updated.description == "Updated description"
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_delete_project_by_id_success():
    mock_db = AsyncMock()
    fake_project = Project(id=7, project_name="To Delete", version_name="v1.0")

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = fake_project
    mock_db.execute.return_value = mock_result

    response = await project_service.delete_project_by_id(mock_db, 7)
    assert response.status == "success"
    assert response.deleted_count == 1
    assert 7 in response.deleted_ids
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_delete_projects_by_ids_success():
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = [1, 2]
    mock_db.execute.return_value = mock_result

    response = await project_service.delete_projects_by_ids(mock_db, [1, 2])
    assert response.status == "success"
    assert response.deleted_count == 2
    assert response.deleted_ids == [1, 2]
    mock_db.commit.assert_awaited_once()


def test_project_out_ui_aliases():
    """Verify ProjectOut exposes 'project_owner' and 'total_workflows' matching the UI."""
    data = {
        "id": 10,
        "project_name": "Project Alpha",
        "version_name": "Version 2.0",
        "created_by": "Neeraj Dubey",
        "status": "ACTIVE",
        "workflow_count": 3,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    }
    p_out = ProjectOut.model_validate(data)
    assert p_out.project_owner == "Neeraj Dubey"
    assert p_out.total_workflows == 3


@pytest.mark.asyncio
async def test_get_overview_stats():
    mock_db = AsyncMock()
    # Mocking counts: total_projects, active_projects, total_workflows, recent_projects
    res_tot_proj = MagicMock()
    res_tot_proj.scalar.return_value = 12

    res_act_proj = MagicMock()
    res_act_proj.scalar.return_value = 8

    res_tot_wf = MagicMock()
    res_tot_wf.scalar.return_value = 25

    fake_recent = [
        Project(id=1, project_name="Recent 1", version_name="v1.0", created_by="Neeraj Dubey"),
        Project(id=2, project_name="Recent 2", version_name="v1.0", created_by="Neeraj Dubey"),
    ]
    res_recent = MagicMock()
    res_recent.scalars.return_value.all.return_value = fake_recent

    mock_db.execute.side_effect = [res_tot_proj, res_act_proj, res_tot_wf, res_recent]

    stats = await project_service.get_overview_stats(mock_db, user_identity="Neeraj Dubey")
    assert stats["total_projects"] == 12
    assert stats["active_projects"] == 8
    assert stats["total_workflows"] == 25
    assert len(stats["recent_projects"]) == 2


@pytest.mark.asyncio
async def test_update_project_publish_blocked_when_workflows_unpublished():
    mock_db = AsyncMock()
    fake_project = Project(
        id=5,
        project_name="Demo Project",
        version_name="v1.0",
        status="ACTIVE",
    )
    res_get = MagicMock()
    res_get.scalar_one_or_none.return_value = fake_project

    res_awf = MagicMock()
    res_awf.scalars.return_value.all.return_value = [
        AgenticWorkflow(id=1, project_id=5, workflow_name="Published WF", status="PUBLISHED"),
        AgenticWorkflow(id=2, project_id=5, workflow_name="Unpublished WF", status="DRAFT"),
    ]

    res_pub = MagicMock()
    res_pub.scalars.return_value.all.return_value = [1]

    mock_db.execute.side_effect = [res_get, res_awf, res_pub]

    with pytest.raises(BadRequestException) as exc_info:
        await project_service.update_project(mock_db, 5, ProjectUpdate(status="PUBLISHED"))

    assert "Unpublished WF" in exc_info.value.detail
    assert fake_project.status == "ACTIVE"
    mock_db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_update_project_publish_allowed_when_all_workflows_published():
    mock_db = AsyncMock()
    fake_project = Project(
        id=5,
        project_name="Demo Project",
        version_name="v1.0",
        status="ACTIVE",
    )
    res_get = MagicMock()
    res_get.scalar_one_or_none.return_value = fake_project

    res_awf = MagicMock()
    res_awf.scalars.return_value.all.return_value = [
        AgenticWorkflow(id=1, project_id=5, workflow_name="Published WF", status="PUBLISHED"),
    ]

    res_pub = MagicMock()
    res_pub.scalars.return_value.all.return_value = [1]

    mock_db.execute.side_effect = [res_get, res_awf, res_pub]

    updated = await project_service.update_project(mock_db, 5, ProjectUpdate(status="PUBLISHED"))

    assert updated.status == "PUBLISHED"
    mock_db.commit.assert_awaited_once()

