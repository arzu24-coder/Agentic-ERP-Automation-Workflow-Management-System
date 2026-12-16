"""API routes for Agentic Workflows & Team Member Workflow Publishing."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.agentic_workflow import AgenticWorkflow
from app.models.published_workflow import PublishedWorkflow
from app.routes.project import extract_user_identity
from app.schemas.agentic_workflow import (
    AgenticWorkflowAddRequest,
    AgenticWorkflowDeleteResponse,
    AgenticWorkflowOut,
    AgenticWorkflowUpdate,
    AgenticWorkflowVersionDeleteResponse,
    DraftSaveRequest,
    ImportableSourceProject,
    ImportableWorkflowItem,
    ProjectWorkflowRemoveResponse,
    PublishedWorkflowOut,
    WorkflowImportOut,
    WorkflowImportRequest,
    WorkflowPublishPreviewOut,
    WorkflowPublishRequest,
)
from app.services import agentic_workflow as agentic_service

router = APIRouter(tags=["Agentic Workflows"])


# ── Project-scoped workflows ──────────────────────────────────────────────────


@router.get(
    "/projects/{project_id}/workflows",
    response_model=list[AgenticWorkflowOut],
    summary="List workflows in project",
)
async def get_project_workflows(
    project_id: int,
    db: AsyncSession = Depends(get_db),
) -> list[AgenticWorkflowOut]:
    """Retrieve all agentic workflows organized within a given project workspace."""
    return await agentic_service.list_project_agentic_workflows(db, project_id)


@router.post(
    "/projects/{project_id}/workflows",
    response_model=AgenticWorkflowOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add Workflow",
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


@router.delete(
    "/projects/{project_id}/versions/{project_version}/workflows/{workflow_id}/versions/{workflow_version}",
    response_model=ProjectWorkflowRemoveResponse,
    summary="Remove workflow from project",
)
async def remove_workflow_from_project(
    project_id: int,
    project_version: str,
    workflow_id: int,
    workflow_version: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ProjectWorkflowRemoveResponse:
    """Remove a workflow from a project version.

    ``project_version`` must be the project's current version and ``workflow_version`` the
    workflow's current or a published version ('v' prefix optional). The workflow and all of its
    published versions in this project are deleted; other projects are not touched.

    Only the assigned team member or the creator (PM) may do this. Returns 404 if any of the
    ids/versions don't match, 409 if the project's published Main Workflow still references it.
    """
    auth_user_id, auth_user_name = extract_user_identity(request)
    wf = await agentic_service.get_agentic_workflow_by_id(db, workflow_id)
    agentic_service.verify_workflow_edit_permission(
        wf,
        auth_user_id=auth_user_id,
        auth_user_name=auth_user_name,
    )
    return await agentic_service.remove_workflow_from_project(
        db,
        project_id=project_id,
        project_version=project_version,
        workflow_id=workflow_id,
        workflow_version=workflow_version,
    )


@router.post(
    "/projects/{project_id}/import",
    response_model=WorkflowImportOut,
    status_code=status.HTTP_201_CREATED,
    summary="Import a published workflow version from another project",
)
async def import_published_workflow(
    project_id: int,
    payload: WorkflowImportRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Import a specific published ``version`` of ``source_workflow_id`` from ``source_project_id``
    into project ``project_id``.

    The copy is stored only in ``agentic_workflows`` (status DRAFT, same version, unassigned).
    It is written to ``published_workflows`` when someone publishes it via ``POST /{workflow_id}/publish``.
    Fails with 409 if ``project_id`` already has a workflow with the same name.
    """
    auth_user_id, auth_user_name = extract_user_identity(request)
    importer = auth_user_name or (f"User #{auth_user_id}" if auth_user_id else None)
    return await agentic_service.import_published_workflow(
        db=db,
        target_project_id=project_id,
        payload=payload,
        importer_name=importer,
    )


@router.get(
    "/projects/{project_id}/importable-workflows",
    response_model=list[ImportableWorkflowItem],
    summary="Import list: all published workflows of a project with all published versions",
)
async def list_project_importable_workflows(
    project_id: int,
    db: AsyncSession = Depends(get_db),
) -> list[ImportableWorkflowItem]:
    """Return every published workflow of ``project_id`` (the source project) with every published
    version (newest first), not only the latest one.

    Pick an item's ``source_workflow_id`` and one of its ``versions[].version`` and send them to
    ``POST /projects/{target_project_id}/import``. 404 if the project does not exist.
    """
    return await agentic_service.list_project_importable_workflows(db, project_id)


@router.get(
    "/importable/projects",
    response_model=list[ImportableSourceProject],
    summary="Import modal: list source projects that have published workflows",
)
async def list_importable_source_projects(
    target_project_id: int | None = Query(
        default=None,
        description="Project being imported INTO (current project); it is left out of the list",
    ),
    db: AsyncSession = Depends(get_db),
) -> list[ImportableSourceProject]:
    """Options for the Import modal's 'Source Project' dropdown."""
    return await agentic_service.list_importable_source_projects(db, exclude_project_id=target_project_id)


@router.get(
    "/importable",
    response_model=list[ImportableWorkflowItem],
    summary="Import modal: list published workflows (all versions) available for import",
)
async def list_importable_workflows(
    source_project_id: int | None = Query(
        default=None,
        description="Source project selected in the Import modal; only its workflows are returned",
    ),
    target_project_id: int | None = Query(
        default=None,
        description="Project being imported INTO (current project); its own workflows are left out",
    ),
    db: AsyncSession = Depends(get_db),
) -> list[ImportableWorkflowItem]:
    """Options for the Import modal's 'Workflow Name' dropdown: each workflow with all published versions."""
    return await agentic_service.list_importable_published_workflows(
        db,
        exclude_project_id=target_project_id,
        source_project_id=source_project_id,
    )


@router.get(
    "",
    response_model=list[AgenticWorkflowOut],
    summary="List all agentic workflows",
)
async def list_all_agentic_workflows(
    db: AsyncSession = Depends(get_db),
) -> list[AgenticWorkflow]:
    """Retrieve every workflow from the agentic_workflows table."""
    return await agentic_service.list_all_agentic_workflows(db)


@router.get(
    "/assigned",
    response_model=list[AgenticWorkflowOut],
    summary="List workflows",
)
async def get_assigned_workflows(
    request: Request,
    user_id: int | None = Query(default=None, description="Optional user ID filter (defaults to auth user)"),
    db: AsyncSession = Depends(get_db),
) -> list[AgenticWorkflow]:
    """Retrieve workflows assigned to the team member for their dashboard."""
    auth_user_id, _ = extract_user_identity(request)
    target_id = user_id if user_id is not None else auth_user_id
    if target_id is None:
        return []
    return await agentic_service.list_assigned_agentic_workflows(db, target_id)


@router.get(
    "/{workflow_id}",
    response_model=AgenticWorkflowOut,
    summary="Get workflow metadata by ID (Phase 2)",
)
async def get_agentic_workflow(
    workflow_id: int,
    db: AsyncSession = Depends(get_db),
) -> AgenticWorkflow:
    """Retrieve metadata of a single agentic workflow."""
    return await agentic_service.get_agentic_workflow_by_id(db, workflow_id)


@router.patch(
    "/{workflow_id}",
    response_model=AgenticWorkflowOut,
    summary="Rename / reassign workflow",
)
async def update_agentic_workflow(
    workflow_id: int,
    payload: AgenticWorkflowUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> AgenticWorkflow:
    """Change the workflow name and/or the assigned user. Send only the fields to change.

    Only the Project Manager may do this. The canvas JSON is saved via ``PUT /{workflow_id}/draft``.
    Returns 409 if the new name is already used in the project, 404/400 if the user is missing/inactive.
    """
    auth_user_id, auth_user_name = extract_user_identity(request)
    wf = await agentic_service.get_agentic_workflow_by_id(db, workflow_id)
    agentic_service.verify_workflow_manage_permission(
        wf,
        auth_user_id=auth_user_id,
        auth_user_name=auth_user_name,
    )
    user_name = auth_user_name or (f"User #{auth_user_id}" if auth_user_id else None)
    return await agentic_service.update_agentic_workflow(
        db=db,
        workflow_id=workflow_id,
        payload=payload,
        user_name=user_name,
    )


@router.delete(
    "/{workflow_id}",
    response_model=AgenticWorkflowDeleteResponse,
    summary="Delete workflow",
)
async def delete_agentic_workflow(
    workflow_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> AgenticWorkflowDeleteResponse:
    """Delete a workflow and all of its published versions.

    Only the assigned team member or the creator (PM) may delete it. Returns 409 if the
    project's published Main Workflow still references this workflow.
    """
    auth_user_id, auth_user_name = extract_user_identity(request)
    wf = await agentic_service.get_agentic_workflow_by_id(db, workflow_id)
    agentic_service.verify_workflow_edit_permission(
        wf,
        auth_user_id=auth_user_id,
        auth_user_name=auth_user_name,
    )
    return await agentic_service.delete_agentic_workflow(db, workflow_id)


@router.get(
    "/{workflow_id}/draft",
    response_model=PublishedWorkflowOut,
    summary="get workflow by id",
)
async def get_workflow_draft(
    workflow_id: int,
    db: AsyncSession = Depends(get_db),
) -> PublishedWorkflow:
    """Retrieve the working draft canvas graph for visual editing."""
    return await agentic_service.get_workflow_draft(db, workflow_id)


@router.put(
    "/{workflow_id}/draft",
    response_model=PublishedWorkflowOut,
    summary="Agentic workflow",
)
async def save_workflow_draft(
    workflow_id: int,
    payload: DraftSaveRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> PublishedWorkflow:
    """Save the team member's working draft.

    These draft changes remain isolated and are NOT visible to the Project Manager
    until explicitly published.
    """
    auth_user_id, auth_user_name = extract_user_identity(request)
    wf = await agentic_service.get_agentic_workflow_by_id(db, workflow_id)
    agentic_service.verify_workflow_edit_permission(
        wf,
        auth_user_id=auth_user_id,
        auth_user_name=auth_user_name,
    )
    user_name = auth_user_name or (f"User #{auth_user_id}" if auth_user_id else None)
    return await agentic_service.save_workflow_draft(
        db=db,
        workflow_id=workflow_id,
        payload=payload,
        user_name=user_name,
    )


@router.get(
    "/{workflow_id}/publish",
    response_model=WorkflowPublishPreviewOut,
    summary="Get Preview Publish",
)
async def get_workflow_publish_preview(
    workflow_id: int,
    db: AsyncSession = Depends(get_db),
) -> WorkflowPublishPreviewOut:
    """Retrieve details for frontend 'Publish Workflow' modal (current version & proposed versions)."""
    return await agentic_service.get_workflow_publish_preview(db, workflow_id)


@router.post(
    "/{workflow_id}/publish",
    response_model=PublishedWorkflowOut,
    summary="Publish workflow",
)
async def publish_workflow(
    workflow_id: int,
    payload: WorkflowPublishRequest | None = None,
    request: Request = None,
    db: AsyncSession = Depends(get_db),
) -> PublishedWorkflow:
    """Validate and publish a team member's working draft into published_workflows table.

    Creates an immutable published snapshot and makes it visible to the Project Manager.
    """
    req_payload = payload or WorkflowPublishRequest()
    auth_user_id, auth_user_name = extract_user_identity(request) if request else (None, None)
    publisher = auth_user_name or (f"User #{auth_user_id}" if auth_user_id else None)
    return await agentic_service.publish_agentic_workflow(
        db=db,
        workflow_id=workflow_id,
        payload=req_payload,
        publisher_name=publisher,
    )


@router.get(
    "/{workflow_id}/versions",
    response_model=list[PublishedWorkflowOut],
    summary="published workflow list",
)
async def get_workflow_versions(
    workflow_id: int,
    db: AsyncSession = Depends(get_db),
) -> list[PublishedWorkflow]:
    """Retrieve immutable version history from published_workflows table."""
    return await agentic_service.list_published_workflow_versions(db, workflow_id)


@router.delete(
    "/{workflow_id}/versions/{version_tag}",
    response_model=AgenticWorkflowVersionDeleteResponse,
    summary="Delete one published version",
)
async def delete_workflow_version(
    workflow_id: int,
    version_tag: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> AgenticWorkflowVersionDeleteResponse:
    """Delete only one published version; the workflow and its other versions are kept.

    To delete the workflow with all of its versions use ``DELETE /{workflow_id}``.
    Returns 409 if the project's published Main Workflow uses this version.
    """
    auth_user_id, auth_user_name = extract_user_identity(request)
    wf = await agentic_service.get_agentic_workflow_by_id(db, workflow_id)
    agentic_service.verify_workflow_edit_permission(
        wf,
        auth_user_id=auth_user_id,
        auth_user_name=auth_user_name,
    )
    return await agentic_service.delete_published_workflow_version(db, workflow_id, version_tag)


@router.post(
    "/{workflow_id}/versions/{version_tag}/restore",
    response_model=PublishedWorkflowOut,
    summary="Restore",
)
async def restore_workflow_version(
    workflow_id: int,
    version_tag: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> PublishedWorkflow:
    """Restore a historical published version into the working draft without mutating historical versions."""
    auth_user_id, auth_user_name = extract_user_identity(request)
    wf = await agentic_service.get_agentic_workflow_by_id(db, workflow_id)
    agentic_service.verify_workflow_edit_permission(
        wf,
        auth_user_id=auth_user_id,
        auth_user_name=auth_user_name,
    )
    user_name = auth_user_name or (f"User #{auth_user_id}" if auth_user_id else None)
    return await agentic_service.restore_published_version(
        db=db,
        workflow_id=workflow_id,
        version_tag=version_tag,
        user_name=user_name,
    )
