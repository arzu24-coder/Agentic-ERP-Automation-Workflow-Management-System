"""Project workspace API routes for workflow-service.

Allows users to create, list, retrieve, update, and delete project workspaces,
as well as organize workflows within them.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.project import Project
from app.models.workflow import Workflow
from app.schemas.project import (
    ProjectCreate,
    ProjectDeleteRequest,
    ProjectDeleteResponse,
    ProjectOut,
    ProjectUpdate,
)
from app.schemas.workflow import WorkflowOut
from app.services import project as project_service

router = APIRouter(tags=["Projects"])


@router.get("", response_model=list[ProjectOut], summary="List all projects")
@router.get("/", response_model=list[ProjectOut], include_in_schema=False)
async def list_projects(
    search: str | None = Query(default=None, description="Search by name, version, or description"),
    project_status: str | None = Query(default=None, alias="status", description="Filter by status (e.g. ACTIVE, ARCHIVED)"),
    created_by: str | None = Query(default=None, description="Filter by creator"),
    skip: int = Query(default=0, ge=0, description="Offset for pagination"),
    limit: int = Query(default=100, ge=1, le=500, description="Limit for pagination"),
    db: AsyncSession = Depends(get_db),
) -> list[Project]:
    """Retrieve all projects workspace entries, sorted newest first."""
    return await project_service.list_projects(
        db=db,
        search=search,
        status=project_status,
        created_by=created_by,
        skip=skip,
        limit=limit,
    )


@router.post(
    "",
    response_model=ProjectOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new project workspace",
)
@router.post(
    "/",
    response_model=ProjectOut,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
async def create_project(
    payload: ProjectCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Project:
    """Create a new project workspace to organize workflows and collaborate.

    Accepts:
    - project_name (or name): Required name for the project workspace
    - version_name (or version): Required version tag (default 'v1.0')
    - description: Optional description of the project workspace
    - project_url (or url): Optional application reference or API URL
    - status: Optional project status (default 'ACTIVE')
    - created_by: Optional creator identifier
    """
    if not payload.created_by:
        payload.created_by = (
            request.headers.get("x-user-email")
            or request.headers.get("x-user-id")
            or request.headers.get("x-user-name")
        )
    return await project_service.create_project(db, payload)


@router.get(
    "/{project_id}",
    response_model=ProjectOut,
    summary="Get project details by ID",
)
async def get_project(
    project_id: int,
    db: AsyncSession = Depends(get_db),
) -> Project:
    """Retrieve details of a single project workspace by its ID."""
    return await project_service.get_project_by_id(db, project_id)


@router.put(
    "/{project_id}",
    response_model=ProjectOut,
    summary="Update project details",
)
async def update_project(
    project_id: int,
    payload: ProjectUpdate,
    db: AsyncSession = Depends(get_db),
) -> Project:
    """Update fields of an existing project workspace."""
    return await project_service.update_project(db, project_id, payload)


@router.patch(
    "/{project_id}",
    response_model=ProjectOut,
    summary="Partially update project details",
)
async def patch_project(
    project_id: int,
    payload: ProjectUpdate,
    db: AsyncSession = Depends(get_db),
) -> Project:
    """Partially update fields of an existing project workspace."""
    return await project_service.update_project(db, project_id, payload)


@router.delete(
    "/{project_id}",
    response_model=ProjectDeleteResponse,
    summary="Delete a project by ID",
)
async def delete_project(
    project_id: int,
    db: AsyncSession = Depends(get_db),
) -> ProjectDeleteResponse:
    """Delete a single project workspace by its ID."""
    return await project_service.delete_project_by_id(db, project_id)


@router.delete(
    "",
    response_model=ProjectDeleteResponse,
    summary="Batch delete projects",
)
@router.delete(
    "/",
    response_model=ProjectDeleteResponse,
    include_in_schema=False,
)
async def delete_projects(
    payload: ProjectDeleteRequest,
    db: AsyncSession = Depends(get_db),
) -> ProjectDeleteResponse:
    """Batch delete multiple projects by providing a list of project IDs."""
    return await project_service.delete_projects_by_ids(db, payload.ids)


@router.get(
    "/{project_id}/workflows",
    response_model=list[WorkflowOut],
    summary="List workflows in project",
)
async def get_project_workflows(
    project_id: int,
    db: AsyncSession = Depends(get_db),
) -> list[Workflow]:
    """Retrieve all workflows organized within a given project workspace."""
    return await project_service.list_project_workflows(db, project_id)


@router.post(
    "/{project_id}/workflows/{workflow_id}",
    response_model=WorkflowOut,
    summary="Assign workflow to project",
)
async def assign_workflow_to_project(
    project_id: int,
    workflow_id: int,
    db: AsyncSession = Depends(get_db),
) -> Workflow:
    """Assign an existing workflow to this project workspace."""
    return await project_service.assign_workflow_to_project(db, project_id, workflow_id)
