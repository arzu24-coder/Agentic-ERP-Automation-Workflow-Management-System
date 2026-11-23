"""Project workspace API routes for workflow-service.

Minimal, clean API surface for projects:
- GET /projects (List all, search, and recent in one API)
- POST /projects (Create project with auto-owner)
- GET /projects/{id} (Project details)
- PUT /projects/{id} (Update project)
- DELETE /projects (Unified single and batch delete)
- GET /projects/{id}/workflows (Workflows in this project)
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from docforensic_common.exceptions.http import BadRequestException

from app.db.session import get_db
from app.models.project import Project
from app.models.workflow import Workflow
from app.schemas.agentic_workflow import (
    AgenticWorkflowAddRequest,
    AgenticWorkflowOut,
    AvailablePublishedWorkflowItem,
    MainWorkflowPublishRequest,
    MainWorkflowSaveRequest,
    PublishedWorkflowListItem,
    PublishedWorkflowOut,
)
from app.schemas.project import (
    ProjectCreate,
    ProjectDeleteRequest,
    ProjectDeleteResponse,
    ProjectListResponse,
    ProjectOut,
    ProjectUpdate,
)
from app.schemas.workflow import WorkflowOut
from app.services import agentic_workflow as agentic_service
from app.services import project as project_service

router = APIRouter(tags=["Projects"])


def extract_user_identity(request: Request) -> tuple[int | None, str | None]:
    """Extract authenticated user_id (int) and user name/email (str) from headers or Bearer JWT token."""
    user_id: int | None = None
    user_name: str | None = None

    # 1. Custom gateway / frontend headers
    raw_uid = request.headers.get("x-user-id")
    if raw_uid and raw_uid.strip():
        try:
            user_id = int(raw_uid.strip())
        except ValueError:
            pass

    for hdr in (
        "x-user-name",
        "x-user-email",
        "x-username",
        "x-user",
        "x-auth-user",
    ):
        val = request.headers.get(hdr)
        if val and val.strip():
            user_name = val.strip()
            break

    # 2. Bearer JWT token in Authorization header
    auth_header = request.headers.get("authorization")
    if auth_header and auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        try:
            from docforensic_common.auth.jwt import decode_token

            secret_key = getattr(request.app.state, "jwt_secret_key", "")
            algorithm = getattr(request.app.state, "jwt_algorithm", "HS256")
            if secret_key:
                payload = decode_token(
                    token,
                    secret_key=secret_key,
                    algorithm=algorithm,
                    expected_token_type="access",
                )
                if user_id is None:
                    raw_id = payload.get("user_id") or payload.get("id") or payload.get("sub")
                    try:
                        if raw_id is not None:
                            user_id = int(raw_id)
                    except (ValueError, TypeError):
                        pass

                if not user_name:
                    user_name = (
                        payload.get("full_name")
                        or payload.get("name")
                        or payload.get("email")
                        or (str(payload.get("sub")) if not user_id else None)
                    )
        except Exception:
            pass

    return user_id, user_name


@router.get("", response_model=ProjectListResponse, summary="List projects (all, recent, and search in one API)")
@router.get("/", response_model=ProjectListResponse, include_in_schema=False)
async def list_projects(
    request: Request,
    user_id: int | None = Query(default=None, description="Filter projects by user ID (e.g. 1, 2)"),
    search: str | None = Query(default=None, description="Search by name, version, or description"),
    project_status: str | None = Query(default=None, alias="status", description="Filter by status (e.g. ACTIVE, ARCHIVED)"),
    created_by: str | None = Query(default=None, description="Filter by creator / project owner"),
    recent: bool = Query(default=False, description="If true, returns most recent projects ordered by updated_at desc"),
    skip: int = Query(default=0, ge=0, description="Offset for pagination"),
    limit: int = Query(default=100, ge=1, le=500, description="Limit for pagination (defaults to 5 if recent=true)"),
    db: AsyncSession = Depends(get_db),
) -> ProjectListResponse:
    """Retrieve projects list with the total count of matching projects.

    - Pass ``user_id=1`` or header ``X-User-Id: 1`` to view only that user's projects.
    - Pass ``recent=true`` to fetch latest projects.
    - Pass ``search=...`` to search by keyword.
    - Pass ``status=...`` to filter by status.
    - Pass ``skip`` and ``limit`` for pagination.
    """
    auth_user_id, auth_user_name = extract_user_identity(request)
    # Strict User Isolation:
    filter_user_id = user_id if user_id is not None else auth_user_id
    filter_owner = created_by if created_by is not None else (auth_user_name if filter_user_id is None else None)

    items = await project_service.list_projects(
        db=db,
        search=search,
        status=project_status,
        user_id=filter_user_id,
        created_by=filter_owner,
        recent=recent,
        skip=skip,
        limit=limit,
    )
    count = await project_service.count_projects(
        db=db,
        search=search,
        status=project_status,
        user_id=filter_user_id,
        created_by=filter_owner,
    )
    return ProjectListResponse(count=count, items=items)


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
    """Create a new project workspace.

    The project owner is automatically fetched from the database using `user_id` (or X-User-Id header / JWT).
    """
    auth_user_id, auth_user_name = extract_user_identity(request)
    if payload.user_id is None and auth_user_id is not None:
        payload.user_id = auth_user_id
    if not getattr(payload, "created_by", None) and auth_user_name:
        setattr(payload, "created_by", auth_user_name)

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
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Project:
    """Update fields of an existing project workspace."""
    auth_user_id, auth_user_name = extract_user_identity(request)
    if not payload.updated_by:
        payload.updated_by = auth_user_name or (f"User #{auth_user_id}" if auth_user_id else None)
    return await project_service.update_project(db, project_id, payload)


@router.patch(
    "/{project_id}",
    response_model=ProjectOut,
    include_in_schema=False,
)
async def patch_project(
    project_id: int,
    payload: ProjectUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Project:
    """Partially update fields of an existing project workspace (internal alias)."""
    auth_user_id, auth_user_name = extract_user_identity(request)
    if not payload.updated_by:
        payload.updated_by = auth_user_name or (f"User #{auth_user_id}" if auth_user_id else None)
    return await project_service.update_project(db, project_id, payload)


@router.delete(
    "",
    response_model=ProjectDeleteResponse,
    summary="Delete projects (single or batch)",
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
    """Delete a single project or multiple projects via JSON request body.

    Example Request Body:
    ```json
    {
      "ids": [1]
    }
    ```
    or
    ```json
    {
      "ids": [1, 2, 3]
    }
    ```
    or
    ```json
    {
      "id": 1
    }
    ```
    """
    return await project_service.delete_projects_by_ids(db, payload.ids)


@router.delete(
    "/{project_id}",
    response_model=ProjectDeleteResponse,
    summary="Delete a single project by ID",
)
async def delete_project(
    project_id: int,
    db: AsyncSession = Depends(get_db),
) -> ProjectDeleteResponse:
    """Delete a single project workspace by its ID in the URL path (e.g. DELETE /projects/1)."""
    return await project_service.delete_project_by_id(db, project_id)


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




# ── Phase 1: Project Manager Flow (Add Workflow Modal) ────────────────────────


@router.post(
    "/{project_id}/agentic-workflows",
    response_model=AgenticWorkflowOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add Workflow and Assign to Team Member (Phase 1)",
)
async def add_agentic_workflow(
    project_id: int,
    payload: AgenticWorkflowAddRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> AgenticWorkflow:
    """Create a new workflow under a project and assign it to an existing user (Phase 1).

    Accepts exactly two required fields:
    1. workflow_name
    2. assigned_to (from existing Users table)
    """
    auth_user_id, auth_user_name = extract_user_identity(request)
    creator = auth_user_name or (f"User #{auth_user_id}" if auth_user_id else None)
    return await agentic_service.create_agentic_workflow(
        db=db,
        project_id=project_id,
        payload=payload,
        creator_name=creator,
    )


# ── Phase 5: Project Manager Published Workflows View ─────────────────────────


@router.get(
    "/{project_id}/published-workflows",
    response_model=list[PublishedWorkflowListItem],
    summary="List published workflows in project (Phase 5)",
)
async def get_project_published_workflows(
    project_id: int,
    db: AsyncSession = Depends(get_db),
) -> list[PublishedWorkflowListItem]:
    """Retrieve only workflows that have at least one published version.

    Draft-only workflows are strictly excluded from this view!
    """
    return await agentic_service.list_published_workflows_for_pm(db, project_id)


@router.get(
    "/{project_id}/published-workflows/{workflow_id}",
    response_model=PublishedWorkflowOut,
    summary="View exact published workflow configuration (Phase 5)",
)
async def get_project_published_workflow(
    project_id: int,
    workflow_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Retrieve the exact immutable published snapshot of a workflow.

    Never exposes unpublished working draft changes to the Project Manager.
    """
    return await agentic_service.get_published_workflow_snapshot_for_pm(db, project_id, workflow_id)


# ── Phase 6 & 7: Main Workflow Creation & Publishing ──────────────────────────


@router.get(
    "/{project_id}/available-published-workflows",
    response_model=list[AvailablePublishedWorkflowItem],
    summary="List published workflows selectable for Main Workflow (Phase 6)",
)
async def get_available_published_workflows(
    project_id: int,
    db: AsyncSession = Depends(get_db),
) -> list[AvailablePublishedWorkflowItem]:
    """Return all published workflows and their versions selectable for the Main Workflow canvas."""
    return await agentic_service.list_available_published_for_main_wf(db, project_id)


@router.post(
    "/{project_id}/main-workflow",
    response_model=PublishedWorkflowOut,
    status_code=status.HTTP_200_OK,
    summary="Save Main Workflow canvas draft (Phase 6)",
)
async def save_project_main_workflow(
    project_id: int,
    payload: MainWorkflowSaveRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Save or update the Project Manager's Main Workflow draft."""
    auth_user_id, auth_user_name = extract_user_identity(request)
    creator = auth_user_name or (f"User #{auth_user_id}" if auth_user_id else None)
    return await agentic_service.save_main_workflow(db, project_id, payload, creator_name=creator)


@router.post(
    "/{project_id}/main-workflow/publish",
    response_model=PublishedWorkflowOut,
    summary="Publish final Main Workflow (Phase 7)",
)
async def publish_project_main_workflow(
    project_id: int,
    payload: MainWorkflowPublishRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Validate and publish the Project Manager's Main Workflow, marking the project published."""
    auth_user_id, auth_user_name = extract_user_identity(request)
    publisher = auth_user_name or (f"User #{auth_user_id}" if auth_user_id else None)
    return await agentic_service.publish_main_workflow(db, project_id, payload, publisher_name=publisher)

