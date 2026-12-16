"""Business logic for Agentic Workflows and Published Workflows.

Implements all 8 phases:
- Phase 1: Project Manager Setup (Add workflow with workflow_name & assigned_to)
- Phase 2: Team Member Draft Editing & Assignment Isolation
- Phase 3: Draft Visibility vs Immutable Published Snapshots
- Phase 4: Git-like Semantic Versioning (v1.0.0, v1.0.1, v1.1.0, v2.0.0, restore)
- Phase 5: PM Published Workflows View (drafts strictly excluded)
- Phase 6: Main Workflow Creation (connecting published sub-workflows)
- Phase 7: Final Project Main Workflow Publishing
- Phase 8: Permissions & Security
"""

from __future__ import annotations

import asyncio
import copy
from datetime import datetime, timezone
import json
import re
from typing import Any
import uuid

from fastapi import HTTPException, status
from sqlalchemy import delete as sql_delete, desc, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from docforensic_common.exceptions.http import (
    BadRequestException,
    ConflictException,
    InternalServerErrorException,
    NotFoundException,
)

from app.activities.http_request import (
    ENC_PREFIX,
    MASK_PLACEHOLDER,
    SECRET_HTTP_FIELD_NAMES,
    encrypt_http_node_secrets,
    mask_encrypted_values,
    mask_http_node_secrets,
)
from app.config import logger, settings
from app.models.agentic_workflow import AgenticWorkflow
from app.models.execution import ActivityExecution, WorkflowExecution
from app.models.project import Project
from app.models.published_workflow import PublishedWorkflow
from app.models.users import User
from app.schemas.agentic_workflow import (
    AgenticWorkflowAddRequest,
    AgenticWorkflowDeleteResponse,
    AgenticWorkflowOut,
    AgenticWorkflowUpdate,
    AgenticWorkflowVersionDeleteResponse,
    AssignedUserSummary,
    AvailablePublishedWorkflowItem,
    DraftSaveRequest,
    ImportableSourceProject,
    ImportableWorkflowItem,
    ImportableWorkflowVersion,
    MainWorkflowPublishRequest,
    MainWorkflowSaveRequest,
    ProjectPublishedApiResponse,
    ProjectWorkflowRemoveResponse,
    PublishedApiRunRequest,
    PublishedApiRunResponse,
    PublishedWorkflowItem,
    PublishedWorkflowListItem,
    PublishedWorkflowOut,
    ReleaseHistoryItem,
    WorkflowImportRequest,
    WorkflowPublishPreviewOut,
    WorkflowPublishRequest,
)
from app.schemas.execution import ActivityExecutionOut
from app.services.graph import WorkflowValidationError, validate_workflow_definition
from app.services.project import ensure_all_project_workflows_published, get_project_by_id
from app.services.registry import registered_types

DEFAULT_INITIAL_CANVAS: dict[str, Any] = {
    "nodes": [],
    "edges": [],
}


def calculate_next_semantic_version(
    current_version: str | None,
    bump_type: str = "patch",
    custom_version: str | None = None,
) -> str:
    """Calculate next semantic version number (e.g. 1.0.0 -> 1.0.1 or v1.0.0 -> v1.0.1)."""
    if custom_version:
        return custom_version.strip()

    if not current_version:
        return "v1.0.0"

    current_str = str(current_version).strip()
    has_v_prefix = current_str.startswith("v") or current_str.startswith("V")
    prefix = "v" if has_v_prefix else ""

    clean = current_str.lstrip("vV")
    parts = clean.split(".")
    try:
        major = int(parts[0]) if len(parts) > 0 else 1
        minor = int(parts[1]) if len(parts) > 1 else 0
        patch = int(parts[2]) if len(parts) > 2 else 0
    except ValueError:
        return f"{prefix}1.0.0"

    if bump_type == "major":
        return f"{prefix}{major + 1}.0.0"
    elif bump_type == "minor":
        return f"{prefix}{major}.{minor + 1}.0"
    else:  # patch
        return f"{prefix}{major}.{minor}.{patch + 1}"


# ─────────────────────────────────────────────────────────────────────────────
# Phase 1: Project Manager Flow (Add Workflow)
# ─────────────────────────────────────────────────────────────────────────────


async def create_agentic_workflow(
    db: AsyncSession,
    project_id: int,
    payload: AgenticWorkflowAddRequest,
    creator_name: str | None = None,
) -> AgenticWorkflow:
    """Create a new workflow under a project and assign it to an existing user (Phase 1)."""
    # 1. Validate project exists and resolve project owner name ("jiska project hai jisne project create kiya hai")
    project = await get_project_by_id(db, project_id)

    # Prefer project owner / creator name
    effective_creator = (
        project.created_by
        or (project.user.full_name if getattr(project, "user", None) and project.user.full_name else None)
        or (project.user.email if getattr(project, "user", None) and project.user.email else None)
        or creator_name
    )

    # 2. Validate assigned user exists in existing Users table and is active
    await _get_active_user(db, payload.assigned_to)

    # 3. Check workflow name uniqueness within this project
    dup_res = await db.execute(
        select(AgenticWorkflow).where(
            AgenticWorkflow.project_id == project_id,
            AgenticWorkflow.workflow_name == payload.workflow_name,
        )
    )
    if dup_res.scalar_one_or_none():
        raise ConflictException(
            message="Workflow already exists",
            detail=f"A workflow named '{payload.workflow_name}' already exists in this project.",
        )

    # 4. Create record in agentic_workflows (initial workflow_json is null)
    initial_version = payload.version or "v1.0.0"
    new_workflow = AgenticWorkflow(
        project_id=project_id,
        workflow_name=payload.workflow_name,
        assigned_to=payload.assigned_to,
        workflow_json=None,
        status="DRAFT",
        version=initial_version,
        created_by=effective_creator,
    )
    db.add(new_workflow)

    try:
        await db.commit()
        await db.refresh(new_workflow)

        logger.info(
            "Agentic workflow created and assigned",
            workflow_id=new_workflow.id,
            project_id=project_id,
            assigned_to=payload.assigned_to,
        )
        return new_workflow

    except IntegrityError:
        await db.rollback()
        raise ConflictException(
            message="Workflow already exists",
            detail=f"A workflow with name '{payload.workflow_name}' already exists in this project.",
        )
    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Database error creating agentic workflow")
        raise InternalServerErrorException(
            message="Unable to create workflow",
            detail="An error occurred while creating the workflow.",
        )


async def _get_active_user(db: AsyncSession, user_id: int) -> User:
    """Return the user, or raise 404 if missing / 400 if inactive."""
    user_res = await db.execute(select(User).where(User.id == user_id))
    user = user_res.scalar_one_or_none()
    if not user:
        raise NotFoundException(
            message="User not found",
            detail=f"User with ID '{user_id}' does not exist in Users table.",
        )
    if not user.is_active:
        raise BadRequestException(
            message="Inactive user",
            detail=f"User with ID '{user_id}' is inactive.",
        )
    return user


def verify_workflow_manage_permission(
    workflow: AgenticWorkflow,
    auth_user_id: int | None,
    auth_user_name: str | None = None,
    is_admin: bool = False,
) -> None:
    """Only the Project Manager (project owner / workflow creator) may rename or reassign a workflow.

    The assigned team member can edit the canvas but not change the workflow's name or assignee.
    Like ``verify_workflow_edit_permission``, requests without an identity are not blocked.
    """
    if is_admin or (auth_user_id is None and not auth_user_name):
        return
    project = getattr(workflow, "project", None)
    if auth_user_id is not None and project is not None and project.user_id == auth_user_id:
        return
    owner_names = {workflow.created_by, getattr(project, "created_by", None)} - {None}
    if auth_user_name and auth_user_name in owner_names:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"Only the Project Manager can rename or reassign workflow '{workflow.workflow_name}'.",
    )


async def update_agentic_workflow(
    db: AsyncSession,
    workflow_id: int,
    payload: AgenticWorkflowUpdate,
    user_name: str | None = None,
) -> AgenticWorkflow:
    """Rename a workflow and/or reassign it to another active user.

    Only metadata changes: the canvas, status, version and published history are untouched.
    Published snapshots look the name up from ``agentic_workflows``, so a rename shows everywhere.
    """
    wf = await get_agentic_workflow_by_id(db, workflow_id)

    new_name = payload.workflow_name
    if new_name is not None and new_name != wf.workflow_name:
        dup_res = await db.execute(
            select(AgenticWorkflow.id).where(
                AgenticWorkflow.project_id == wf.project_id,
                AgenticWorkflow.workflow_name == new_name,
                AgenticWorkflow.id != workflow_id,
            )
        )
        if dup_res.scalar_one_or_none() is not None:
            raise ConflictException(
                message="Workflow already exists",
                detail=f"A workflow named '{new_name}' already exists in this project.",
            )
        wf.workflow_name = new_name

    if payload.assigned_to is not None and payload.assigned_to != wf.assigned_to:
        await _get_active_user(db, payload.assigned_to)
        wf.assigned_to = payload.assigned_to

    if user_name:
        wf.updated_by = user_name

    try:
        await db.commit()
        await db.refresh(wf)
    except IntegrityError as exc:
        await db.rollback()
        if _is_unique_violation(exc):
            raise ConflictException(
                message="Workflow already exists",
                detail=f"A workflow named '{new_name}' already exists in this project.",
            ) from exc
        logger.exception("Integrity error updating agentic workflow: %s", workflow_id)
        raise InternalServerErrorException(
            message="Unable to update workflow",
            detail=f"An error occurred while updating workflow {workflow_id}.",
        ) from exc
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.exception("Database error updating agentic workflow: %s", workflow_id)
        raise InternalServerErrorException(
            message="Unable to update workflow",
            detail=f"An error occurred while updating workflow {workflow_id}.",
        ) from exc

    logger.info(
        "Agentic workflow updated",
        workflow_id=workflow_id,
        workflow_name=wf.workflow_name,
        assigned_to=wf.assigned_to,
    )
    return wf


async def get_agentic_workflow_by_id(db: AsyncSession, workflow_id: int) -> AgenticWorkflow:
    """Retrieve an agentic workflow by ID."""
    res = await db.execute(select(AgenticWorkflow).where(AgenticWorkflow.id == workflow_id))
    wf = res.scalar_one_or_none()
    if not wf:
        raise NotFoundException(
            message="Workflow not found",
            detail=f"Workflow with ID '{workflow_id}' was not found.",
        )
    return wf


async def delete_agentic_workflow(
    db: AsyncSession,
    workflow_id: int,
) -> AgenticWorkflowDeleteResponse:
    """Delete an agentic workflow together with its published version snapshots.

    ``published_workflows.workflow_id`` is not a foreign key, so its rows are removed explicitly.
    Executions that pointed at those snapshots keep their history (FK is ``ON DELETE SET NULL``).
    Refuses with 409 if a published Main Workflow of the project still references this workflow,
    because deleting it would silently change what the published project API runs.
    """
    wf = await get_agentic_workflow_by_id(db, workflow_id)
    project_id = wf.project_id

    referencing_versions = await _find_referencing_main_versions(db, project_id, workflow_id)
    if referencing_versions:
        raise ConflictException(
            message="Workflow is used by the published Main Workflow",
            detail=(
                f"Workflow '{wf.workflow_name}' is referenced by published Main Workflow version(s) "
                f"{', '.join(referencing_versions)} of project {project_id} and cannot be deleted."
            ),
        )

    try:
        pub_del = await db.execute(
            sql_delete(PublishedWorkflow).where(
                PublishedWorkflow.project_id == project_id,
                PublishedWorkflow.workflow_id == workflow_id,
            )
        )
        await db.execute(sql_delete(AgenticWorkflow).where(AgenticWorkflow.id == workflow_id))
        await db.commit()
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.exception("Database error deleting agentic workflow: %s", workflow_id)
        raise InternalServerErrorException(
            message="Unable to delete workflow",
            detail=f"An error occurred while deleting workflow {workflow_id}.",
        ) from exc

    deleted_versions = pub_del.rowcount or 0
    logger.info(
        "Agentic workflow deleted",
        workflow_id=workflow_id,
        project_id=project_id,
        deleted_published_versions=deleted_versions,
    )
    return AgenticWorkflowDeleteResponse(
        message=f"Workflow '{wf.workflow_name}' deleted successfully.",
        workflow_id=workflow_id,
        project_id=project_id,
        deleted_published_versions=deleted_versions,
    )


async def remove_workflow_from_project(
    db: AsyncSession,
    project_id: int,
    project_version: str,
    workflow_id: int,
    workflow_version: str,
) -> ProjectWorkflowRemoveResponse:
    """Remove a workflow from one project version.

    The caller names exactly what it sees in the project's workflow list, and every part must match:
    - ``project_version`` must be the project's current ``version_name``.
    - ``workflow_id`` must belong to ``project_id``.
    - ``workflow_version`` must be the workflow's current version or one of its published versions.
    Versions are compared ignoring a leading 'v' ('1.0.0' == 'v1.0.0').

    The workflow's ``agentic_workflows`` row and all of its ``published_workflows`` rows in this project
    are deleted. Other projects (e.g. ones it was imported from or into) are untouched.
    Refuses with 409 if the project's published Main Workflow still references the workflow.
    """
    project = await get_project_by_id(db, project_id)
    if _normalize_version(project.version_name) != _normalize_version(project_version):
        raise NotFoundException(
            message="Project version not found",
            detail=(
                f"Project {project_id} is at version '{project.version_name}', "
                f"not '{project_version}'."
            ),
        )

    wf = await get_agentic_workflow_by_id(db, workflow_id)
    if wf.project_id != project_id:
        raise NotFoundException(
            message="Workflow not found in project",
            detail=f"Workflow {workflow_id} does not belong to project {project_id}.",
        )

    wanted = _normalize_version(workflow_version)
    if _normalize_version(wf.version) != wanted:
        pub_res = await db.execute(
            select(PublishedWorkflow.version).where(
                PublishedWorkflow.project_id == project_id,
                PublishedWorkflow.workflow_id == workflow_id,
                PublishedWorkflow.status == "PUBLISHED",
            )
        )
        if not any(_normalize_version(v) == wanted for v in pub_res.scalars().all()):
            raise NotFoundException(
                message="Workflow version not found",
                detail=(
                    f"Version '{workflow_version}' of workflow '{wf.workflow_name}' "
                    f"was not found in project {project_id}."
                ),
            )

    workflow_name = wf.workflow_name
    deleted = await delete_agentic_workflow(db, workflow_id)
    return ProjectWorkflowRemoveResponse(
        message=(
            f"Workflow '{workflow_name}' ({workflow_version}) removed from project "
            f"{project_id} ({project.version_name})."
        ),
        project_id=project_id,
        project_version=project.version_name,
        workflow_id=workflow_id,
        workflow_name=workflow_name,
        workflow_version=workflow_version,
        deleted_published_versions=deleted.deleted_published_versions,
    )


async def _find_referencing_main_versions(
    db: AsyncSession,
    project_id: int,
    workflow_id: int,
    version_tag: str | None = None,
    version_is_last: bool = False,
) -> list[str]:
    """Return published Main Workflow versions of the project that depend on ``workflow_id``.

    With ``version_tag`` only references that would break by removing that one version count:
    a reference pinned to that version, or an unpinned reference when it is the last version left
    (unpinned references fall back to any remaining published version).
    """
    main_res = await db.execute(
        select(PublishedWorkflow).where(
            PublishedWorkflow.project_id == project_id,
            PublishedWorkflow.status == "PUBLISHED",
            PublishedWorkflow.workflow_id != workflow_id,
        )
    )

    def _depends(ref: Any) -> bool:
        if not isinstance(ref, dict) or str(ref.get("workflow_id")) != str(workflow_id):
            return False
        if version_tag is None:
            return True
        ref_ver = ref.get("version")
        if ref_ver is None:
            return version_is_last
        return _normalize_version(ref_ver) == _normalize_version(version_tag)

    return sorted(
        {
            row.version
            for row in main_res.scalars().all()
            if any(_depends(ref) for ref in (row.referenced_workflows or []))
        }
    )


async def delete_published_workflow_version(
    db: AsyncSession,
    workflow_id: int,
    version_tag: str,
) -> AgenticWorkflowVersionDeleteResponse:
    """Delete a single published version of a workflow, keeping the workflow and its other versions.

    - ``version_tag`` is matched ignoring a leading 'v' ('1.0.1' == 'v1.0.1').
    - Refuses with 409 if a published Main Workflow depends on that version.
    - The ``agentic_workflows`` row keeps its version and canvas.
    - If no published versions remain, the workflow's status becomes DRAFT.
    """
    wf = await get_agentic_workflow_by_id(db, workflow_id)
    project_id = wf.project_id

    res = await db.execute(
        select(PublishedWorkflow)
        .where(
            PublishedWorkflow.project_id == project_id,
            PublishedWorkflow.workflow_id == workflow_id,
            PublishedWorkflow.status == "PUBLISHED",
        )
        .order_by(PublishedWorkflow.id.desc())
    )
    all_rows = list(res.scalars().all())
    wanted = _normalize_version(version_tag)
    target_rows = [r for r in all_rows if _normalize_version(r.version) == wanted]
    remaining_rows = [r for r in all_rows if _normalize_version(r.version) != wanted]

    if not target_rows:
        raise NotFoundException(
            message="Version not found",
            detail=f"Version '{version_tag}' was not found in published history for workflow {workflow_id}.",
        )

    referencing_versions = await _find_referencing_main_versions(
        db,
        project_id,
        workflow_id,
        version_tag=version_tag,
        version_is_last=not remaining_rows,
    )
    if referencing_versions:
        raise ConflictException(
            message="Version is used by the published Main Workflow",
            detail=(
                f"Version '{target_rows[0].version}' of workflow '{wf.workflow_name}' is used by published "
                f"Main Workflow version(s) {', '.join(referencing_versions)} of project {project_id} "
                "and cannot be deleted."
            ),
        )

    deleted_version = target_rows[0].version
    # The agentic row's version/canvas are independent of published history (publish does not
    # change them), so only the published flag is reset when no published version is left.
    if not remaining_rows:
        wf.status = "DRAFT"

    try:
        await db.execute(
            sql_delete(PublishedWorkflow).where(PublishedWorkflow.id.in_([r.id for r in target_rows]))
        )
        await db.commit()
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.exception("Database error deleting version %s of workflow %s", version_tag, workflow_id)
        raise InternalServerErrorException(
            message="Unable to delete workflow version",
            detail=f"An error occurred while deleting version {version_tag} of workflow {workflow_id}.",
        ) from exc

    remaining_versions = list(dict.fromkeys(r.version for r in remaining_rows))
    logger.info(
        "Published workflow version deleted",
        workflow_id=workflow_id,
        version=deleted_version,
        remaining_versions=len(remaining_versions),
    )
    return AgenticWorkflowVersionDeleteResponse(
        message=f"Version '{deleted_version}' of workflow '{wf.workflow_name}' deleted successfully.",
        workflow_id=workflow_id,
        project_id=project_id,
        deleted_version=deleted_version,
        remaining_versions=remaining_versions,
        current_version=wf.version,
        workflow_status=wf.status,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Phase 2: Team Member Draft Editing & Permissions
# ─────────────────────────────────────────────────────────────────────────────


def verify_workflow_edit_permission(
    workflow: AgenticWorkflow,
    auth_user_id: int | None,
    auth_user_name: str | None = None,
    is_admin: bool = False,
) -> None:
    """Verify that requesting user is assigned to this workflow or creator PM."""
    if is_admin:
        return
    if auth_user_id is not None and workflow.assigned_to is not None:
        if workflow.assigned_to != auth_user_id:
            if workflow.created_by and auth_user_name and workflow.created_by == auth_user_name:
                return
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"You are not assigned to edit workflow '{workflow.workflow_name}'.",
            )


async def list_all_agentic_workflows(db: AsyncSession) -> list[AgenticWorkflow]:
    """Retrieve every agentic workflow, most recently updated first."""
    try:
        stmt = select(AgenticWorkflow).order_by(AgenticWorkflow.updated_at.desc())
        result = await db.execute(stmt)
        return list(result.scalars().all())
    except SQLAlchemyError:
        logger.exception("Error listing all agentic workflows")
        raise InternalServerErrorException(
            message="Unable to retrieve workflows",
            detail="An error occurred while retrieving agentic workflows.",
        )


async def list_project_agentic_workflows(db: AsyncSession, project_id: int) -> list[AgenticWorkflowOut]:
    """Retrieve all agentic workflows of a project, one entry per workflow, newest created first.

    Each workflow appears once. When it has published versions, ``version`` is the latest
    published one (newest PUBLISHED row in ``published_workflows``), also given as
    ``latest_published_version`` with its ``published_at``. Workflows never published keep
    their own draft ``version`` and ``latest_published_version`` is null.

    Ordered by creation time (not ``updated_at``) so that publishing or editing a
    workflow does not change its position in the list.
    """
    await get_project_by_id(db, project_id)
    try:
        stmt = (
            select(AgenticWorkflow)
            .where(AgenticWorkflow.project_id == project_id)
            .order_by(AgenticWorkflow.created_at.desc(), AgenticWorkflow.id.desc())
        )
        result = await db.execute(stmt)
        workflows = list(result.scalars().all())
        if not workflows:
            return []

        # Newest first, so the first row seen per workflow is its latest published version.
        pub_stmt = (
            select(
                PublishedWorkflow.workflow_id,
                PublishedWorkflow.version,
                PublishedWorkflow.published_at,
            )
            .where(
                PublishedWorkflow.project_id == project_id,
                PublishedWorkflow.workflow_id.in_([wf.id for wf in workflows]),
                PublishedWorkflow.status == "PUBLISHED",
            )
            .order_by(PublishedWorkflow.id.desc())
        )
        pub_res = await db.execute(pub_stmt)
        latest: dict[int, tuple[str, datetime | None]] = {}
        for workflow_id, version, published_at in pub_res.all():
            latest.setdefault(workflow_id, (version, published_at))
    except SQLAlchemyError:
        logger.exception("Error listing agentic workflows for project %s", project_id)
        raise InternalServerErrorException(
            message="Unable to retrieve workflows for project",
            detail=f"An error occurred while retrieving workflows for project {project_id}.",
        )

    items: list[AgenticWorkflowOut] = []
    for wf in workflows:
        item = AgenticWorkflowOut.model_validate(wf)
        if wf.id in latest:
            version, published_at = latest[wf.id]
            item = item.model_copy(
                update={"version": version, "latest_published_version": version, "published_at": published_at}
            )
        items.append(item)
    return items


async def list_assigned_agentic_workflows(
    db: AsyncSession,
    user_id: int,
) -> list[AgenticWorkflow]:
    """Retrieve all workflows assigned to the team member for their dashboard."""
    try:
        stmt = (
            select(AgenticWorkflow)
            .where(AgenticWorkflow.assigned_to == user_id)
            .order_by(AgenticWorkflow.updated_at.desc())
        )
        result = await db.execute(stmt)
        return list(result.scalars().all())
    except SQLAlchemyError:
        logger.exception("Error listing assigned workflows for user: %s", user_id)
        raise InternalServerErrorException(
            message="Unable to retrieve assigned workflows",
            detail=f"An error occurred while retrieving assigned workflows for user {user_id}.",
        )


async def get_workflow_draft(db: AsyncSession, workflow_id: int) -> dict[str, Any]:
    """Get the active working draft canvas directly from agentic_workflows table."""
    wf = await get_agentic_workflow_by_id(db, workflow_id)
    canvas = wf.workflow_json if wf.workflow_json is not None else copy.deepcopy(DEFAULT_INITIAL_CANVAS)
    return {
        "id": wf.id,
        "project_id": wf.project_id,
        "workflow_id": wf.id,
        "workflow_json": mask_http_node_secrets(canvas),
        "referenced_workflows": [],
        "status": wf.status,
        "version": wf.version or "1.0.0",
        "created_by": wf.created_by,
        "published_by": None,
        "published_at": None,
        "release_comments": None,
        "created_at": wf.created_at,
        "updated_at": wf.updated_at,
    }


async def save_workflow_draft(
    db: AsyncSession,
    workflow_id: int,
    payload: DraftSaveRequest,
    user_name: str | None = None,
) -> dict[str, Any]:
    """Save the team member's working draft directly into agentic_workflows table.

    Does NOT insert or modify anything in published_workflows!
    """
    wf = await get_agentic_workflow_by_id(db, workflow_id)

    # Update active working draft in agentic_workflows ONLY
    wf.workflow_json = encrypt_http_node_secrets(
        payload.workflow_json,
        existing_workflow_json=wf.workflow_json,
    )
    wf.status = "DRAFT"
    if payload.version:
        wf.version = payload.version
    if user_name:
        wf.updated_by = user_name

    try:
        await db.commit()
        await db.refresh(wf)
        logger.info("Draft saved successfully in agentic_workflows", workflow_id=workflow_id)
        return {
            "id": wf.id,
            "project_id": wf.project_id,
            "workflow_id": wf.id,
            "workflow_json": mask_http_node_secrets(wf.workflow_json),
            "referenced_workflows": [],
            "status": wf.status,
            "version": wf.version or "1.0.0",
            "created_by": wf.created_by,
            "published_by": None,
            "published_at": None,
            "release_comments": None,
            "created_at": wf.created_at,
            "updated_at": wf.updated_at,
        }
    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Database error saving workflow draft: %s", workflow_id)
        raise InternalServerErrorException(
            message="Unable to save draft",
            detail=f"An error occurred while saving draft for workflow {workflow_id}.",
        )


# ─────────────────────────────────────────────────────────────────────────────
# Phase 3 & 4: Workflow Publishing & Version History
# ─────────────────────────────────────────────────────────────────────────────


async def get_workflow_publish_preview(
    db: AsyncSession,
    workflow_id: int,
) -> WorkflowPublishPreviewOut:
    """Retrieve details to populate the frontend 'Publish Workflow' modal."""
    wf = await get_agentic_workflow_by_id(db, workflow_id)

    # Check latest published row if any
    pub_res = await db.execute(
        select(PublishedWorkflow)
        .where(
            PublishedWorkflow.workflow_id == workflow_id,
            PublishedWorkflow.status == "PUBLISHED",
        )
        .order_by(PublishedWorkflow.id.desc())
    )
    latest_pub = pub_res.scalars().first()

    base_version = latest_pub.version if latest_pub else (wf.version or "1.0.0")
    is_first = latest_pub is None

    patch_ver = base_version if is_first else calculate_next_semantic_version(base_version, "patch")
    minor_ver = calculate_next_semantic_version(base_version, "minor")
    major_ver = calculate_next_semantic_version(base_version, "major")

    return WorkflowPublishPreviewOut(
        workflow_id=wf.id,
        workflow_name=wf.workflow_name,
        current_published_version=latest_pub.version if latest_pub else (wf.version or "1.0.0"),
        proposed_version=patch_ver,
        proposed_versions={
            "patch": patch_ver,
            "minor": minor_ver,
            "major": major_ver,
        },
        is_first_publish=is_first,
        status=wf.status,
    )


async def publish_agentic_workflow(
    db: AsyncSession,
    workflow_id: int,
    payload: WorkflowPublishRequest,
    publisher_name: str | None = None,
) -> PublishedWorkflow:
    """Validate and publish a team member's working draft into published_workflows table.

    Only ``published_workflows`` receives the new version: a new PUBLISHED row with the new
    version number and a copy of the canvas. The ``agentic_workflows`` row keeps its own
    version and canvas (e.g. it stays 'v1.1.0' while 'v1.2.0' is published). Only its
    ``status`` flag becomes 'PUBLISHED' (required by the project Main Workflow publish check)
    and ``updated_by`` records the publisher.
    """
    wf = await get_agentic_workflow_by_id(db, workflow_id)
    draft_canvas = encrypt_http_node_secrets(
        wf.workflow_json or copy.deepcopy(DEFAULT_INITIAL_CANVAS)
    )

    # 1. Validate workflow definition graph
    try:
        validate_workflow_definition(draft_canvas, registered_types())
    except WorkflowValidationError as exc:
        raise BadRequestException(
            message="Invalid workflow definition",
            detail=str(exc),
        ) from exc

    # Published history of this workflow, newest first. The agentic row's version is no longer
    # advanced on publish, so the latest published version is the base for bumps.
    pub_ver_res = await db.execute(
        select(PublishedWorkflow.version)
        .where(
            PublishedWorkflow.project_id == wf.project_id,
            PublishedWorkflow.workflow_id == workflow_id,
            PublishedWorkflow.status == "PUBLISHED",
        )
        .order_by(PublishedWorkflow.id.desc())
    )
    published_versions = [str(v) for v in pub_ver_res.scalars().all() if v is not None]

    def _already_published(ver: str) -> bool:
        return any(_normalize_version(v) == _normalize_version(ver) for v in published_versions)

    # 2. Version determination: Directly prioritize frontend proposed version if provided
    frontend_ver = payload.version or payload.proposed_version or payload.custom_version
    if frontend_ver:
        next_ver = frontend_ver.strip()
        if _already_published(next_ver):
            raise ConflictException(
                message="Version already published",
                detail=(
                    f"Version '{next_ver}' of workflow '{wf.workflow_name}' is already published. "
                    "Please select a newer version."
                ),
            )
    else:
        # Fallback to semantic bump if frontend does not provide version
        effective_bump = payload.bump_type or (
            payload.version_name.lower()
            if isinstance(payload.version_name, str) and payload.version_name.lower() in ("patch", "minor", "major")
            else "patch"
        )
        if not published_versions:
            if effective_bump != "patch":
                next_ver = calculate_next_semantic_version(
                    current_version=wf.version or "1.0.0",
                    bump_type=effective_bump,
                )
            else:
                next_ver = wf.version or "1.0.0"
        else:
            next_ver = calculate_next_semantic_version(
                current_version=published_versions[0],
                bump_type=effective_bump,
            )
            while _already_published(next_ver):
                next_ver = calculate_next_semantic_version(next_ver, bump_type="patch")

    # 3. Create an immutable published snapshot row in published_workflows ONLY on publish!
    pub_by = publisher_name or wf.updated_by or wf.created_by or "Team Member"
    published_row = PublishedWorkflow(
        project_id=wf.project_id,
        workflow_id=workflow_id,
        workflow_json=copy.deepcopy(draft_canvas),
        referenced_workflows=[],
        status="PUBLISHED",
        version=next_ver,
        release_comments=payload.release_comments,
        created_by=wf.created_by,
        published_by=pub_by,
        published_at=datetime.now(timezone.utc),
    )
    db.add(published_row)

    # 4. agentic_workflows keeps its own version and canvas; only the published flag changes.
    wf.status = "PUBLISHED"
    wf.updated_by = pub_by

    try:
        await db.commit()
        await db.refresh(published_row)
        logger.info(
            "Workflow published to published_workflows",
            workflow_id=workflow_id,
            version=next_ver,
            published_id=published_row.id,
        )
        return published_row
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.exception("Database error publishing workflow: %s", workflow_id)
        raise InternalServerErrorException(
            message="Unable to publish workflow",
            detail=f"An error occurred while publishing workflow {workflow_id}.",
        ) from exc


async def list_published_workflow_versions(
    db: AsyncSession,
    workflow_id: int,
) -> list[PublishedWorkflow]:
    """Retrieve all immutable published versions for a workflow from published_workflows."""
    await get_agentic_workflow_by_id(db, workflow_id)
    stmt = (
        select(PublishedWorkflow)
        .where(
            PublishedWorkflow.workflow_id == workflow_id,
            PublishedWorkflow.status == "PUBLISHED",
        )
        .order_by(PublishedWorkflow.id.desc())
    )
    res = await db.execute(stmt)
    return list(res.scalars().all())


async def restore_published_version(
    db: AsyncSession,
    workflow_id: int,
    version_tag: str,
    user_name: str | None = None,
) -> dict[str, Any]:
    """Restore a historical published version into the working draft without mutating historical versions."""
    wf = await get_agentic_workflow_by_id(db, workflow_id)

    # Find the historical published snapshot
    stmt = select(PublishedWorkflow).where(
        PublishedWorkflow.workflow_id == workflow_id,
        PublishedWorkflow.status == "PUBLISHED",
        PublishedWorkflow.version == version_tag,
    )
    res = await db.execute(stmt)
    historical_row = res.scalar_one_or_none()

    if not historical_row:
        raise NotFoundException(
            message="Version not found",
            detail=f"Version '{version_tag}' was not found in published history for workflow {workflow_id}.",
        )

    # Load directly into agentic_workflows working draft (published_workflows is NOT touched!)
    wf.status = "DRAFT"
    wf.workflow_json = copy.deepcopy(historical_row.workflow_json)
    if user_name:
        wf.updated_by = user_name

    try:
        await db.commit()
        await db.refresh(wf)
        logger.info("Restored historical version to agentic_workflows draft", workflow_id=workflow_id, version=version_tag)
        return {
            "id": wf.id,
            "project_id": wf.project_id,
            "workflow_id": wf.id,
            "workflow_json": mask_http_node_secrets(wf.workflow_json),
            "referenced_workflows": [],
            "status": wf.status,
            "version": wf.version or version_tag,
            "created_by": wf.created_by,
            "published_by": None,
            "published_at": None,
            "release_comments": None,
            "created_at": wf.created_at,
            "updated_at": wf.updated_at,
        }
    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Database error restoring workflow version: %s", workflow_id)
        raise InternalServerErrorException(
            message="Unable to restore workflow version",
            detail=f"An error occurred while restoring version {version_tag}.",
        )


# ─────────────────────────────────────────────────────────────────────────────
# Phase 5: Project Manager Published Workflows View
# ─────────────────────────────────────────────────────────────────────────────


async def list_published_workflows_for_pm(
    db: AsyncSession,
    project_id: int,
) -> list[PublishedWorkflowListItem]:
    """Retrieve only workflows that have at least one published version (Phase 5).

    Draft-only workflows are strictly excluded from this view!
    """
    await get_project_by_id(db, project_id)

    # Query only PUBLISHED rows from published_workflows table
    stmt = (
        select(PublishedWorkflow)
        .where(
            PublishedWorkflow.project_id == project_id,
            PublishedWorkflow.status == "PUBLISHED",
        )
        .order_by(PublishedWorkflow.id.desc())
    )
    res = await db.execute(stmt)
    published_rows = list(res.scalars().all())

    if not published_rows:
        return []

    # Group by workflow_id, taking the latest published version for each workflow
    seen_wf_ids: set[int] = set()
    latest_per_wf: list[PublishedWorkflow] = []
    wf_version_counts: dict[int, int] = {}

    for row in published_rows:
        wf_version_counts[row.workflow_id] = wf_version_counts.get(row.workflow_id, 0) + 1
        if row.workflow_id not in seen_wf_ids:
            seen_wf_ids.add(row.workflow_id)
            latest_per_wf.append(row)

    # Fetch agentic_workflow details to get workflow_name and assigned_user
    wf_ids = list(seen_wf_ids)
    wf_stmt = select(AgenticWorkflow).where(AgenticWorkflow.id.in_(wf_ids))
    wf_res = await db.execute(wf_stmt)
    agentic_wf_map = {w.id: w for w in wf_res.scalars().all()}

    items: list[PublishedWorkflowListItem] = []
    for pub in latest_per_wf:
        parent_wf = agentic_wf_map.get(pub.workflow_id)
        if not parent_wf:
            continue

        assigned_summary: AssignedUserSummary | None = None
        if parent_wf.assigned_user:
            assigned_summary = AssignedUserSummary(
                id=parent_wf.assigned_user.id,
                full_name=parent_wf.assigned_user.full_name,
                email=parent_wf.assigned_user.email,
            )

        items.append(
            PublishedWorkflowListItem(
                workflow_id=parent_wf.id,
                published_id=pub.id,
                workflow_name=parent_wf.workflow_name,
                assigned_member=assigned_summary,
                latest_published_version=pub.version,
                published_by=pub.published_by,
                published_at=pub.published_at,
                workflow_status="PUBLISHED",
                total_versions=wf_version_counts.get(pub.workflow_id, 1),
            )
        )

    return items


async def get_published_workflow_snapshot_for_pm(
    db: AsyncSession,
    project_id: int,
    workflow_id: int,
) -> PublishedWorkflow:
    """Retrieve the exact published snapshot configuration for the Project Manager.

    Never exposes unpublished working draft changes to the Project Manager.
    """
    await get_project_by_id(db, project_id)

    # Only return row with status == 'PUBLISHED'
    stmt = (
        select(PublishedWorkflow)
        .where(
            PublishedWorkflow.project_id == project_id,
            PublishedWorkflow.workflow_id == workflow_id,
            PublishedWorkflow.status == "PUBLISHED",
        )
        .order_by(PublishedWorkflow.id.desc())
    )
    res = await db.execute(stmt)
    pub = res.scalar_one_or_none()

    if not pub:
        raise NotFoundException(
            message="Published workflow not found",
            detail=f"Workflow with ID '{workflow_id}' has not been published yet in project {project_id}.",
        )

    return pub


# ─────────────────────────────────────────────────────────────────────────────
# Phase 6 & 7: Main Workflow Creation & Publishing
# ─────────────────────────────────────────────────────────────────────────────


async def list_available_published_for_main_wf(
    db: AsyncSession,
    project_id: int,
) -> list[AvailablePublishedWorkflowItem]:
    """Return all published workflows and their versions selectable for the Main Workflow canvas."""
    await get_project_by_id(db, project_id)

    stmt = (
        select(PublishedWorkflow)
        .where(
            PublishedWorkflow.project_id == project_id,
            PublishedWorkflow.status == "PUBLISHED",
        )
        .order_by(PublishedWorkflow.id.desc())
    )
    res = await db.execute(stmt)
    published_rows = list(res.scalars().all())

    if not published_rows:
        return []

    # Group versions by workflow_id
    versions_by_wf: dict[int, list[dict]] = {}
    latest_ver_by_wf: dict[int, str] = {}

    for row in published_rows:
        if row.workflow_id not in versions_by_wf:
            versions_by_wf[row.workflow_id] = []
            latest_ver_by_wf[row.workflow_id] = row.version

        versions_by_wf[row.workflow_id].append(
            {
                "version": row.version,
                "published_id": row.id,
                "published_at": row.published_at.isoformat() if row.published_at else None,
                "published_by": row.published_by,
            }
        )

    wf_ids = list(versions_by_wf.keys())
    wf_stmt = select(AgenticWorkflow).where(AgenticWorkflow.id.in_(wf_ids))
    wf_res = await db.execute(wf_stmt)
    agentic_wf_map = {w.id: w for w in wf_res.scalars().all()}

    items: list[AvailablePublishedWorkflowItem] = []
    for wid, v_list in versions_by_wf.items():
        awf = agentic_wf_map.get(wid)
        if not awf:
            continue
        items.append(
            AvailablePublishedWorkflowItem(
                workflow_id=wid,
                workflow_name=awf.workflow_name,
                available_versions=v_list,
                latest_version=latest_ver_by_wf[wid],
            )
        )

    return items


async def save_main_workflow(
    db: AsyncSession,
    project_id: int,
    payload: MainWorkflowSaveRequest,
    creator_name: str | None = None,
) -> PublishedWorkflow:
    """Save or update the Project Manager's Main Workflow draft in published_workflows."""
    project = await get_project_by_id(db, project_id)
    project_owner_name = (
        project.created_by
        or (project.user.full_name if getattr(project, "user", None) and project.user.full_name else None)
        or (project.user.email if getattr(project, "user", None) and project.user.email else None)
    )
    effective_creator = creator_name or project_owner_name

    # Validate that all referenced workflows are published in this project
    if payload.referenced_workflows:
        ref_ids = [item.get("workflow_id") for item in payload.referenced_workflows if item.get("workflow_id")]
        if ref_ids:
            pub_res = await db.execute(
                select(PublishedWorkflow.workflow_id).where(
                    PublishedWorkflow.project_id == project_id,
                    PublishedWorkflow.workflow_id.in_(ref_ids),
                    PublishedWorkflow.status == "PUBLISHED",
                )
            )
            found_published = set(pub_res.scalars().all())
            for item in payload.referenced_workflows:
                wid = item.get("workflow_id")
                if wid not in found_published:
                    raise BadRequestException(
                        message="Referenced workflow is not published",
                        detail=f"Workflow with ID '{wid}' has no published version in this project.",
                    )

    target_wf_id = payload.workflow_id or (project_id * 1000 + 1)

    # Find existing Main Workflow row for this project (status == 'DRAFT')
    stmt = select(PublishedWorkflow).where(
        PublishedWorkflow.project_id == project_id,
        PublishedWorkflow.workflow_id == target_wf_id,
        PublishedWorkflow.status == "DRAFT",
    )
    res = await db.execute(stmt)
    main_row = res.scalar_one_or_none()

    encrypted_main_json = encrypt_http_node_secrets(
        payload.workflow_json,
        existing_workflow_json=main_row.workflow_json if main_row is not None else None,
    )
    main_version = payload.version or "v1.0.0"
    if main_row is None:
        main_row = PublishedWorkflow(
            project_id=project_id,
            workflow_id=target_wf_id,
            workflow_json=encrypted_main_json,
            referenced_workflows=payload.referenced_workflows,
            status="DRAFT",
            version=main_version,
            created_by=effective_creator,
        )
        db.add(main_row)
    else:
        main_row.workflow_json = encrypted_main_json
        main_row.referenced_workflows = payload.referenced_workflows
        main_row.status = "DRAFT"
        if payload.version:
            main_row.version = payload.version

    try:
        await db.commit()
        await db.refresh(main_row)
        logger.info("Main workflow draft saved", project_id=project_id, main_id=main_row.id)
        return main_row
    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Error saving main workflow draft for project %s", project_id)
        raise InternalServerErrorException(
            message="Unable to save main workflow",
            detail=f"An error occurred while saving main workflow for project {project_id}.",
        )


async def publish_main_workflow(
    db: AsyncSession,
    project_id: int,
    payload: MainWorkflowPublishRequest,
    publisher_name: str | None = None,
) -> PublishedWorkflow:
    """Validate and directly publish the Project Manager's Main Workflow (Phase 7).

    Accepts workflow_json and referenced_workflows directly from the frontend request,
    storing the immutable snapshot directly into published_workflows table.
    """
    project = await get_project_by_id(db, project_id)

    # 0. Verify all workflows inside this project are already published
    await ensure_all_project_workflows_published(db, project_id)

    # 1. Canvas & References: Take directly from frontend payload (or fallback to previous draft if any)
    main_draft_stmt = (
        select(PublishedWorkflow)
        .where(
            PublishedWorkflow.project_id == project_id,
            PublishedWorkflow.status == "DRAFT",
        )
        .order_by(PublishedWorkflow.id.desc())
    )
    res = await db.execute(main_draft_stmt)
    main_draft = res.scalar_one_or_none()

    canvas = payload.workflow_json
    if not (canvas and (canvas.get("nodes") or canvas.get("edges"))) and main_draft:
        canvas = main_draft.workflow_json or DEFAULT_INITIAL_CANVAS
    canvas = encrypt_http_node_secrets(
        canvas,
        existing_workflow_json=main_draft.workflow_json if main_draft else None,
    )

    referenced = payload.referenced_workflows
    if not referenced and main_draft and main_draft.referenced_workflows:
        referenced = main_draft.referenced_workflows

    target_wf_id = payload.workflow_id or (main_draft.workflow_id if main_draft else (project_id * 1000 + 1))

    # 2. Validate Main Workflow canvas definition if nodes are provided
    if canvas and canvas.get("nodes"):
        try:
            validate_workflow_definition(canvas, registered_types())
        except WorkflowValidationError as exc:
            raise BadRequestException(
                message="Invalid Main Workflow definition",
                detail=str(exc),
            ) from exc

    # 3. Validate referenced individual workflows are published
    if referenced:
        ref_ids = [item.get("workflow_id") for item in referenced if item.get("workflow_id")]
        if ref_ids:
            pub_res = await db.execute(
                select(PublishedWorkflow.workflow_id).where(
                    PublishedWorkflow.project_id == project_id,
                    PublishedWorkflow.workflow_id.in_(ref_ids),
                    PublishedWorkflow.status == "PUBLISHED",
                )
            )
            found_published = set(pub_res.scalars().all())
            for item in referenced:
                wid = item.get("workflow_id")
                if wid and wid not in found_published:
                    raise BadRequestException(
                        message="Unpublished workflow referenced in Main Workflow",
                        detail=f"Referenced workflow with ID '{wid}' has no published version.",
                    )

    # 4. Determine published version (always bumps or rejects duplicate version if already published)
    existing_main_res = await db.execute(
        select(PublishedWorkflow.version)
        .where(
            PublishedWorkflow.project_id == project_id,
            PublishedWorkflow.workflow_id == target_wf_id,
            PublishedWorkflow.status == "PUBLISHED",
        )
        .order_by(PublishedWorkflow.id.desc())
    )
    existing_main_versions = [str(v) for v in existing_main_res.scalars().all() if v is not None]
    latest_main_ver = existing_main_versions[0] if existing_main_versions else None

    frontend_main_ver = payload.version or payload.proposed_version or payload.custom_version
    if frontend_main_ver:
        next_ver = frontend_main_ver.strip()
        if any(_normalize_version(v) == _normalize_version(next_ver) for v in existing_main_versions):
            raise ConflictException(
                message="Version already published",
                detail=(
                    f"Version '{next_ver}' is already published for project {project_id}. "
                    "Please select a newer version when re-publishing."
                ),
            )
    else:
        effective_bump = payload.bump_type or (
            payload.version_name.lower()
            if isinstance(payload.version_name, str) and payload.version_name.lower() in ("patch", "minor", "major")
            else "patch"
        )
        base_ver = latest_main_ver or (main_draft.version if main_draft else None) or project.version_name or "1.0.0"
        if latest_main_ver is None:
            if effective_bump != "patch":
                next_ver = calculate_next_semantic_version(base_ver, bump_type=effective_bump)
            else:
                next_ver = base_ver
        else:
            next_ver = calculate_next_semantic_version(latest_main_ver, bump_type=effective_bump)
            while any(_normalize_version(v) == _normalize_version(next_ver) for v in existing_main_versions):
                next_ver = calculate_next_semantic_version(next_ver, bump_type="patch")

    effective_publisher = (
        publisher_name
        or project.created_by
        or (project.user.full_name if getattr(project, "user", None) and project.user.full_name else None)
        or (project.user.email if getattr(project, "user", None) and project.user.email else None)
    )

    # 5. Create immutable published snapshot of Main Workflow
    published_main = PublishedWorkflow(
        project_id=project_id,
        workflow_id=target_wf_id,
        workflow_json=copy.deepcopy(canvas),
        referenced_workflows=copy.deepcopy(referenced),
        status="PUBLISHED",
        version=next_ver,
        release_comments=payload.release_comments,
        created_by=effective_publisher,
        published_by=effective_publisher,
        published_at=datetime.now(timezone.utc),
    )
    db.add(published_main)

    # 6. Clean up any leftover DRAFT rows for this project in published_workflows
    await db.execute(
        sql_delete(PublishedWorkflow).where(
            PublishedWorkflow.project_id == project_id,
            PublishedWorkflow.status == "DRAFT",
        )
    )

    # 7. Mark project status as PUBLISHED and sync project version_name
    project.status = "PUBLISHED"
    project.version_name = next_ver
    project.updated_by = effective_publisher

    try:
        await db.commit()
        await db.refresh(published_main)
        logger.info("Main workflow published successfully", project_id=project_id, version=next_ver)
        return published_main
    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Error publishing main workflow for project %s", project_id)
        raise InternalServerErrorException(
            message="Unable to publish main workflow",
            detail=f"An error occurred while publishing main workflow for project {project_id}.",
        )


_UI_META_KEYS = {
    "label",
    "type",
    "activity_key",
    "activitykey",
    "activityid",
    "node_name",
    "name",
    "position",
}

_TEMPLATE_REF_RE = re.compile(r"\{\{\s*(?:input|variables)\.([A-Za-z0-9_.-]+)\s*\}\}")
_ANY_TEMPLATE_RE = re.compile(r"\{\{.*?\}\}")


def _contains_template(value: Any) -> bool:
    """Return True if value (or nested dict/list) contains any {{...}} runtime template expression."""
    if isinstance(value, str):
        return bool(_ANY_TEMPLATE_RE.search(value))
    if isinstance(value, dict):
        return any(_contains_template(v) for v in value.values())
    if isinstance(value, list):
        return any(_contains_template(v) for v in value)
    return False


def _extract_input_templates(value: Any, found: dict[str, Any]) -> None:
    """Recursively collect {{input.<key>}} / {{variables.<key>}} keys from node values."""
    if isinstance(value, str):
        for match in _TEMPLATE_REF_RE.finditer(value):
            key = match.group(1).split(".", 1)[0]
            if key and key not in found:
                found[key] = ""
    elif isinstance(value, dict):
        for item in value.values():
            _extract_input_templates(item, found)
    elif isinstance(value, list):
        for item in value:
            _extract_input_templates(item, found)


def _extract_prefilled_inputs(
    workflows_list: list[PublishedWorkflowItem],
    main_canvas: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract and pre-fill runtime input fields (including filled credentials) from published workflow nodes."""
    input_fields: dict[str, Any] = {}
    graphs = [wf.workflow_json for wf in workflows_list if wf.workflow_json]
    if main_canvas and (main_canvas.get("nodes") or main_canvas.get("edges")):
        graphs.append(main_canvas)

    for graph in graphs:
        for node in graph.get("nodes") or []:
            if not isinstance(node, dict):
                continue
            data = node.get("data") if isinstance(node.get("data"), dict) else {}
            _extract_input_templates(data, input_fields)
            _extract_input_templates(node.get("input"), input_fields)
            _extract_input_templates(node.get("config"), input_fields)

            node_type = str(
                node.get("type")
                or data.get("type")
                or data.get("activity_key")
                or data.get("activityKey")
                or ""
            ).lower().strip()
            if node_type in ("start", "end", "comment"):
                continue

            if node_type == "declared_variable":
                var_name = data.get("variable_name") or data.get("name")
                var_val = data.get("default_value") if "default_value" in data else data.get("value")
                if isinstance(var_name, str) and var_name.strip() and var_name.strip() not in input_fields:
                    clean_name = var_name.strip()
                    if clean_name.lower() in SECRET_HTTP_FIELD_NAMES or (
                        isinstance(var_val, str) and var_val.startswith(ENC_PREFIX)
                    ):
                        input_fields[clean_name] = ""
                    else:
                        input_fields[clean_name] = "" if var_val is None else var_val
                continue

            for source in (data.get("input"), data.get("config"), node.get("input"), node.get("config")):
                if not isinstance(source, dict):
                    continue
                for k, v in source.items():
                    if not isinstance(k, str):
                        continue
                    k_lower = k.lower().strip()
                    if k_lower in _UI_META_KEYS:
                        continue
                    if (
                        k_lower in SECRET_HTTP_FIELD_NAMES
                        or (node_type == "http_api_request" and k_lower in ("credentials", "auth") and isinstance(v, dict))
                        or (isinstance(v, str) and (v.startswith(ENC_PREFIX) or v.strip() == MASK_PLACEHOLDER))
                    ):
                        continue
                    if _contains_template(v) or v is None:
                        continue
                    if k not in input_fields or input_fields[k] == "":
                        input_fields[k] = copy.deepcopy(v)

            for k, v in data.items():
                if not isinstance(k, str):
                    continue
                k_lower = k.lower().strip()
                if k_lower in _UI_META_KEYS or k in ("config", "input"):
                    continue
                if (
                    k_lower in SECRET_HTTP_FIELD_NAMES
                    or (node_type == "http_api_request" and k_lower in ("credentials", "auth") and isinstance(v, dict))
                    or (isinstance(v, str) and (v.startswith(ENC_PREFIX) or v.strip() == MASK_PLACEHOLDER))
                ):
                    continue
                if _contains_template(v) or v is None:
                    continue
                if k not in input_fields or input_fields[k] == "":
                    input_fields[k] = copy.deepcopy(v)

    return {"input_data": input_fields}


def _should_skip_secret_override(key: Any, existing_v: Any, new_v: Any) -> bool:
    """Keep stored secrets intact when runtime input supplies a masked placeholder or blank override."""
    if isinstance(new_v, str) and new_v.strip() == MASK_PLACEHOLDER:
        return True
    is_secret_field = (
        (isinstance(existing_v, str) and existing_v.startswith(ENC_PREFIX))
        or (isinstance(key, str) and key.lower().strip() in SECRET_HTTP_FIELD_NAMES)
    )
    if is_secret_field and new_v in (None, ""):
        return True
    return False


def _strip_masked_runtime_inputs(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove top-level or nested MASK_PLACEHOLDER ('****') entries so masked View API cURL payloads do not clobber stored secrets."""
    cleaned: dict[str, Any] = {}
    for k, v in (payload or {}).items():
        if isinstance(v, str) and v.strip() == MASK_PLACEHOLDER:
            continue
        if isinstance(v, dict):
            cleaned[k] = _strip_masked_runtime_inputs(v)
        else:
            cleaned[k] = v
    return cleaned


def _mask_secret_dict_values(payload: dict[str, Any]) -> dict[str, Any]:
    """Mask known secret keys inside flat or scoped dicts before persisting execution snapshots."""
    masked = mask_encrypted_values(payload or {})
    return masked if isinstance(masked, dict) else {}


def _apply_runtime_input_overrides(
    workflow_json: dict[str, Any],
    runtime_inputs: dict[str, Any],
) -> dict[str, Any]:
    """Deep-copy workflow_json and apply caller-supplied flat or activity-scoped input overrides onto matching node params."""
    cloned = copy.deepcopy(workflow_json or DEFAULT_INITIAL_CANVAS)
    if not runtime_inputs:
        return cloned

    for node in cloned.get("nodes") or []:
        if not isinstance(node, dict):
            continue
        data = node.get("data") if isinstance(node.get("data"), dict) else {}
        raw_node_type = str(node.get("type") or "").lower().strip()
        node_type = str(
            data.get("activity_key")
            or data.get("activityKey")
            or data.get("type")
            or ("" if raw_node_type == "activity" else raw_node_type)
        ).lower().strip()
        if raw_node_type == "declared_variable" or node_type == "declared_variable":
            var_name = data.get("variable_name") or data.get("name")
            if isinstance(var_name, str) and var_name in runtime_inputs:
                if "default_value" in data:
                    data["default_value"] = runtime_inputs[var_name]
                else:
                    data["value"] = runtime_inputs[var_name]
            continue

        # Merge optional activity-scoped overrides (e.g. input_data["email_connection"] = {...})
        # or node-id scoped overrides (e.g. input_data["node_overrides"][node_id] = {...}).
        scoped_inputs: dict[str, Any] = {}
        if node_type and isinstance(runtime_inputs.get(node_type), dict):
            scoped_inputs.update(runtime_inputs[node_type])
        node_id = node.get("id")
        node_overrides = runtime_inputs.get("node_overrides")
        if node_id and isinstance(node_overrides, dict) and isinstance(node_overrides.get(node_id), dict):
            scoped_inputs.update(node_overrides[node_id])

        effective_inputs = {**runtime_inputs, **scoped_inputs}

        for source in (data.get("input"), data.get("config"), node.get("input"), node.get("config")):
            if not isinstance(source, dict):
                continue
            old_email = source.get("email_address") if node_type == "email_connection" else None
            for k, existing_v in list(source.items()):
                if k in effective_inputs and not (isinstance(existing_v, str) and _ANY_TEMPLATE_RE.search(existing_v)):
                    if _should_skip_secret_override(k, existing_v, effective_inputs[k]):
                        continue
                    source[k] = copy.deepcopy(effective_inputs[k])
            if (
                node_type == "email_connection"
                and "email_address" in effective_inputs
                and "owner_email" not in effective_inputs
                and old_email
                and source.get("owner_email") == old_email
            ):
                source["owner_email"] = copy.deepcopy(effective_inputs["email_address"])

        if scoped_inputs:
            target_cfg = data.get("config") if isinstance(data.get("config"), dict) else node.get("config")
            if isinstance(target_cfg, dict):
                for k, v in scoped_inputs.items():
                    existing_v = target_cfg.get(k)
                    if not (isinstance(existing_v, str) and _ANY_TEMPLATE_RE.search(existing_v)):
                        if _should_skip_secret_override(k, existing_v, v):
                            continue
                        target_cfg[k] = copy.deepcopy(v)

        for k, existing_v in list(data.items()):
            if k in ("config", "input"):
                continue
            if k in effective_inputs and not (isinstance(existing_v, str) and _ANY_TEMPLATE_RE.search(existing_v)):
                if _should_skip_secret_override(k, existing_v, effective_inputs[k]):
                    continue
                data[k] = copy.deepcopy(effective_inputs[k])

    return cloned


async def _load_published_project_context(
    db: AsyncSession,
    project_id: int,
    version: str | None = None,
) -> tuple[Project, PublishedWorkflow, list[PublishedWorkflow], list[PublishedWorkflowItem]]:
    """Fetch project, published Main Workflow snapshot (optionally pinned to version), and sub-workflows."""
    project = await get_project_by_id(db, project_id)

    stmt = (
        select(PublishedWorkflow)
        .where(
            PublishedWorkflow.project_id == project_id,
            PublishedWorkflow.status == "PUBLISHED",
        )
        .order_by(PublishedWorkflow.id.desc())
    )
    res = await db.execute(stmt)
    published_rows = list(res.scalars().all())

    if not published_rows:
        raise NotFoundException(
            message="No published workflows found",
            detail=f"Project with ID '{project_id}' does not have any published workflows.",
        )

    main_rows = [
        r
        for r in published_rows
        if (r.referenced_workflows and len(r.referenced_workflows) > 0)
        or r.workflow_id >= project_id * 1000
    ]
    if not main_rows:
        raise NotFoundException(
            message="Main workflow not published",
            detail=f"Main workflow for project '{project_id}' has not been published yet.",
        )

    if version:
        wanted = _normalize_version(version)
        target_main = next((r for r in main_rows if _normalize_version(r.version) == wanted), None)
        if not target_main:
            raise NotFoundException(
                message="Published project version not found",
                detail=f"Version '{version}' was not found for project '{project_id}'.",
            )
    else:
        target_main = main_rows[0]

    awf_stmt = select(AgenticWorkflow).where(AgenticWorkflow.project_id == project_id)
    awf_res = await db.execute(awf_stmt)
    awf_map = {w.id: w for w in awf_res.scalars().all()}

    workflows_list: list[PublishedWorkflowItem] = []
    included_wf_ids: set[int] = set()

    if target_main.referenced_workflows:
        for ref in target_main.referenced_workflows:
            ref_wid = ref.get("workflow_id")
            ref_ver = ref.get("version")
            if not ref_wid or ref_wid in included_wf_ids:
                continue

            matched_snap = None
            for p in published_rows:
                if p.workflow_id == ref_wid and (
                    ref_ver is None or _normalize_version(p.version) == _normalize_version(ref_ver)
                ):
                    matched_snap = p
                    break
            if not matched_snap:
                for p in published_rows:
                    if p.workflow_id == ref_wid:
                        matched_snap = p
                        break

            if matched_snap:
                included_wf_ids.add(ref_wid)
                wf_name = awf_map[ref_wid].workflow_name if ref_wid in awf_map else f"Workflow {ref_wid}"
                workflows_list.append(
                    PublishedWorkflowItem(
                        id=str(ref_wid),
                        name=wf_name,
                        version=matched_snap.version,
                        status="PUBLISHED",
                        workflow_json=matched_snap.workflow_json or {},
                    )
                )

    for p in published_rows:
        if p.workflow_id not in included_wf_ids and p.workflow_id < project_id * 1000:
            included_wf_ids.add(p.workflow_id)
            wf_name = awf_map[p.workflow_id].workflow_name if p.workflow_id in awf_map else f"Workflow {p.workflow_id}"
            workflows_list.append(
                PublishedWorkflowItem(
                    id=str(p.workflow_id),
                    name=wf_name,
                    version=p.version,
                    status="PUBLISHED",
                    workflow_json=p.workflow_json or {},
                )
            )

    return project, target_main, main_rows, workflows_list


async def get_project_published_api_details(
    db: AsyncSession,
    project_id: int,
    base_url: str | None = None,
) -> ProjectPublishedApiResponse:
    """Retrieve Published API cURL, pre-filled input payload, and Temporal execution output."""
    _, latest_main, _, workflows_list = await _load_published_project_context(db, project_id)

    cleaned_base = base_url.rstrip("/") if base_url else ""
    api_url = f"{cleaned_base}/run/projects/{project_id}" if cleaned_base else f"/run/projects/{project_id}"

    input_payload = _extract_prefilled_inputs(workflows_list, latest_main.workflow_json)
    payload_compact = json.dumps(input_payload, separators=(",", ": "))
    curl_cmd = (
        f"curl --location '{api_url}' "
        "--header 'Content-Type: application/json' "
        f"--data '{payload_compact}'"
    )

    latest_exec_res = await db.execute(
        select(WorkflowExecution)
        .where(WorkflowExecution.project_id == project_id)
        .order_by(WorkflowExecution.id.desc())
    )
    latest_exec = latest_exec_res.scalars().first()

    if isinstance(latest_exec, WorkflowExecution):
        act_res = await db.execute(
            select(ActivityExecution)
            .where(ActivityExecution.execution_id == latest_exec.id)
            .order_by(ActivityExecution.id)
        )
        exec_activities = list(act_res.scalars().all())
        output_data = {
            "execution_id": latest_exec.execution_key,
            "project_id": str(project_id),
            "published_version": latest_exec.published_version or latest_main.version,
            "status": latest_exec.status,
            "temporal_workflow_id": latest_exec.temporal_workflow_id,
            "temporal_run_id": latest_exec.temporal_run_id,
            "status_url": (
                f"{cleaned_base}/executions/{latest_exec.execution_key}"
                if cleaned_base
                else f"/executions/{latest_exec.execution_key}"
            ),
            "stream_url": (
                f"{cleaned_base}/executions/{latest_exec.execution_key}/stream"
                if cleaned_base
                else f"/executions/{latest_exec.execution_key}/stream"
            ),
            "output": mask_encrypted_values(latest_exec.output_data),
            "error": latest_exec.error,
            "activities": [
                {
                    "node_id": a.node_id,
                    "activity_key": a.activity_key,
                    "status": a.status,
                    "output_data": mask_encrypted_values(a.output_data),
                    "error": a.error,
                }
                for a in exec_activities
            ],
        }
    else:
        output_data = {
            "execution_id": "exec_sample123456",
            "project_id": str(project_id),
            "published_version": latest_main.version,
            "status": "COMPLETED",
            "temporal_workflow_id": f"published_project_{project_id}_exec_sample123456",
            "temporal_run_id": "...",
            "status_url": (
                f"{cleaned_base}/executions/exec_sample123456"
                if cleaned_base
                else "/executions/exec_sample123456"
            ),
            "stream_url": (
                f"{cleaned_base}/executions/exec_sample123456/stream"
                if cleaned_base
                else "/executions/exec_sample123456/stream"
            ),
            "output": {"variables": mask_encrypted_values(input_payload.get("input_data", {}))},
            "error": None,
            "activities": [],
        }

    return ProjectPublishedApiResponse(
        curl=curl_cmd,
        input_payload=input_payload,
        output=output_data,
    )


def _build_master_execution_definition(
    project_id: int,
    main_row: PublishedWorkflow,
    workflows_list: list[PublishedWorkflowItem],
    runtime_inputs: dict[str, Any],
) -> dict[str, Any]:
    """Build a single DynamicWorkflow orchestration definition from published sub-workflows."""
    executable_subs: list[tuple[int, str, dict[str, Any]]] = []
    known = registered_types()

    for item in workflows_list:
        raw_graph = item.workflow_json or {}
        if not raw_graph.get("nodes"):
            continue
        prepared_graph = _apply_runtime_input_overrides(raw_graph, runtime_inputs)
        validate_workflow_definition(prepared_graph, known)
        executable_subs.append((int(item.id), item.name, prepared_graph))

    if executable_subs:
        nodes: list[dict[str, Any]] = [
            {
                "id": "start_master",
                "type": "start",
                "position": {"x": 250, "y": 40},
                "data": {"label": "Start Published Project"},
            }
        ]
        edges: list[dict[str, Any]] = []
        prev_id = "start_master"

        for idx, (sub_id, sub_name, sub_graph) in enumerate(executable_subs):
            stage_id = f"stage_{idx}_wf_{sub_id}"
            nodes.append(
                {
                    "id": stage_id,
                    "type": "invoke_workflow",
                    "position": {"x": 250, "y": 160 + idx * 140},
                    "data": {
                        "label": sub_name,
                        "workflow_name": "DynamicWorkflow",
                        "workflow_id": sub_id,
                        "workflow_definition": sub_graph,
                        "input_data": copy.deepcopy(runtime_inputs),
                    },
                }
            )
            edges.append({"id": f"e_{prev_id}_to_{stage_id}", "source": prev_id, "target": stage_id})
            prev_id = stage_id

        end_y = 160 + len(executable_subs) * 140
        nodes.append(
            {
                "id": "end_master",
                "type": "end",
                "position": {"x": 250, "y": end_y},
                "data": {"label": "End Published Project"},
            }
        )
        edges.append({"id": f"e_{prev_id}_to_end", "source": prev_id, "target": "end_master"})
        return {"nodes": nodes, "edges": edges}

    # Fallback: Main Workflow itself holds direct activity nodes
    main_graph = _apply_runtime_input_overrides(main_row.workflow_json or DEFAULT_INITIAL_CANVAS, runtime_inputs)
    validate_workflow_definition(main_graph, known)
    return main_graph


async def run_published_project_api(
    db: AsyncSession,
    project_id: int,
    payload: PublishedApiRunRequest,
    base_url: str | None = None,
) -> PublishedApiRunResponse:
    """Execute a published project's Main Workflow pipeline on Temporal DynamicWorkflow."""
    from app.temporal.client import get_temporal_client

    _, target_main, _, workflows_list = await _load_published_project_context(
        db, project_id, version=payload.version
    )
    runtime_inputs = _strip_masked_runtime_inputs(dict(payload.input_data or {}))

    try:
        master_definition = _build_master_execution_definition(
            project_id=project_id,
            main_row=target_main,
            workflows_list=workflows_list,
            runtime_inputs=runtime_inputs,
        )
    except WorkflowValidationError as exc:
        raise BadRequestException(
            message="Invalid published workflow definition",
            detail=str(exc),
        ) from exc

    execution_key = f"exec_{uuid.uuid4().hex[:12]}"
    temporal_workflow_id = f"published_project_{project_id}_{execution_key}"

    stored_input_data = mask_encrypted_values(
        {
            "input_data": _mask_secret_dict_values(runtime_inputs),
            "workflow_definition": mask_http_node_secrets(master_definition),
        }
    )

    execution = WorkflowExecution(
        execution_key=execution_key,
        workflow_id=None,
        project_id=project_id,
        published_workflow_id=target_main.id,
        published_version=target_main.version,
        workflow_version=None,
        temporal_workflow_id=temporal_workflow_id,
        status="PENDING",
        input_data=stored_input_data,
    )

    try:
        db.add(execution)
        await db.commit()
        await db.refresh(execution)
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.exception("Database error creating execution for published project %s", project_id)
        raise InternalServerErrorException(
            message="Unable to create workflow execution",
            detail="An error occurred while creating the published project execution.",
        ) from exc

    cleaned_base = base_url.rstrip("/") if base_url else ""
    status_url = f"{cleaned_base}/executions/{execution_key}" if cleaned_base else f"/executions/{execution_key}"
    stream_url = f"{cleaned_base}/executions/{execution_key}/stream" if cleaned_base else f"/executions/{execution_key}/stream"

    try:
        client = await get_temporal_client()
        handle = await client.start_workflow(
            "DynamicWorkflow",
            {
                "execution_id": execution.id,
                "workflow_id": target_main.workflow_id,
                "workflow_definition": master_definition,
                "input_data": runtime_inputs,
                "is_child_workflow": False,
            },
            id=temporal_workflow_id,
            task_queue=settings.temporal_task_queue,
        )
    except Exception as exc:
        logger.exception("Failed to start Temporal workflow for published project: %s", temporal_workflow_id)
        execution.status = "FAILED"
        execution.error = f"Failed to start Temporal workflow: {exc}"
        try:
            await db.commit()
        except SQLAlchemyError:
            await db.rollback()
        raise InternalServerErrorException(
            message="Unable to start published project workflow",
            detail=f"The workflow execution could not be started on Temporal: {exc}",
        ) from exc

    execution.status = "RUNNING"
    execution.temporal_run_id = handle.first_execution_run_id
    try:
        await db.commit()
        await db.refresh(execution)
    except SQLAlchemyError:
        await db.rollback()

    wf_result: Any = None
    if payload.wait_for_result:
        try:
            wf_result = await asyncio.wait_for(
                handle.result(),
                timeout=float(payload.timeout_seconds),
            )
        except asyncio.TimeoutError:
            logger.info(
                "Published project workflow still running after wait timeout",
                project_id=project_id,
                execution_id=execution_key,
                timeout_seconds=payload.timeout_seconds,
            )
        except Exception as exc:
            logger.warning(
                "Published project execution finished with error",
                project_id=project_id,
                execution_id=execution_key,
                error=str(exc),
            )

        # Refresh durable DB state & activity logs populated by Temporal worker
        await db.refresh(execution)

    act_res = await db.execute(
        select(ActivityExecution)
        .where(ActivityExecution.execution_id == execution.id)
        .order_by(ActivityExecution.id)
    )
    activities = list(act_res.scalars().all())

    final_output = execution.output_data if execution.output_data is not None else wf_result

    return PublishedApiRunResponse(
        execution_id=execution.execution_key,
        project_id=str(project_id),
        published_version=target_main.version,
        status=execution.status,
        temporal_workflow_id=execution.temporal_workflow_id,
        temporal_run_id=execution.temporal_run_id,
        status_url=status_url,
        stream_url=stream_url,
        output=final_output,
        error=execution.error,
        started_at=execution.started_at,
        completed_at=execution.completed_at,
        activities=[ActivityExecutionOut.model_validate(a) for a in activities],
    )


# ─────────────────────────────────────────────────────────────────────────────
# Import published workflows from another project
# ─────────────────────────────────────────────────────────────────────────────


async def list_importable_published_workflows(
    db: AsyncSession,
    exclude_project_id: int | None = None,
    source_project_id: int | None = None,
) -> list[ImportableWorkflowItem]:
    """Return every published agentic workflow with all of its published versions.

    Only rows belonging to a real agentic workflow of the same project are returned,
    so Main Workflow snapshots (which have no agentic_workflows row) are excluded.
    ``exclude_project_id`` hides the target project's own workflows;
    ``source_project_id`` limits the list to one source project.
    """
    try:
        stmt = select(PublishedWorkflow).where(PublishedWorkflow.status == "PUBLISHED")
        if source_project_id is not None:
            stmt = stmt.where(PublishedWorkflow.project_id == source_project_id)
        if exclude_project_id is not None:
            stmt = stmt.where(PublishedWorkflow.project_id != exclude_project_id)
        res = await db.execute(stmt.order_by(PublishedWorkflow.id.desc()))
        published_rows = list(res.scalars().all())
        if not published_rows:
            return []

        wf_ids = {row.workflow_id for row in published_rows}
        wf_res = await db.execute(select(AgenticWorkflow).where(AgenticWorkflow.id.in_(wf_ids)))
        agentic_wf_map = {w.id: w for w in wf_res.scalars().all()}
    except SQLAlchemyError as exc:
        logger.exception("Error listing importable published workflows")
        raise InternalServerErrorException(
            message="Unable to retrieve importable workflows",
            detail="An error occurred while retrieving published workflows for import.",
        ) from exc

    # Rows are newest first, so the first row seen per workflow is its latest version.
    versions_by_wf: dict[int, list[ImportableWorkflowVersion]] = {}
    for row in published_rows:
        awf = agentic_wf_map.get(row.workflow_id)
        if awf is None or awf.project_id != row.project_id:
            continue
        versions_by_wf.setdefault(row.workflow_id, []).append(
            ImportableWorkflowVersion(
                published_id=row.id,
                version=row.version,
                release_comments=row.release_comments,
                published_by=row.published_by,
                published_at=row.published_at,
            )
        )

    items: list[ImportableWorkflowItem] = []
    for wid, versions in versions_by_wf.items():
        awf = agentic_wf_map[wid]
        assigned_summary: AssignedUserSummary | None = None
        if awf.assigned_user:
            assigned_summary = AssignedUserSummary(
                id=awf.assigned_user.id,
                full_name=awf.assigned_user.full_name,
                email=awf.assigned_user.email,
            )
        project = getattr(awf, "project", None)
        items.append(
            ImportableWorkflowItem(
                source_project_id=awf.project_id,
                source_project_name=project.project_name if project else None,
                source_workflow_id=wid,
                workflow_name=awf.workflow_name,
                assigned_member=assigned_summary,
                latest_version=versions[0].version,
                total_versions=len(versions),
                versions=versions,
            )
        )
    return items


async def list_project_importable_workflows(
    db: AsyncSession,
    project_id: int,
) -> list[ImportableWorkflowItem]:
    """Every published agentic workflow of ``project_id`` with ALL of its published versions.

    Unlike the project's workflow list (one row per workflow, latest version only), each item
    here carries the full ``versions`` list (newest first), so the Import modal can offer any
    published version. Raises 404 if the project does not exist; returns ``[]`` if it has
    nothing published.
    """
    await get_project_by_id(db, project_id)
    return await list_importable_published_workflows(db, source_project_id=project_id)


async def list_importable_source_projects(
    db: AsyncSession,
    exclude_project_id: int | None = None,
) -> list[ImportableSourceProject]:
    """Projects that have at least one published agentic workflow (Import modal 'Source Project')."""
    items = await list_importable_published_workflows(db, exclude_project_id=exclude_project_id)
    projects: dict[int, ImportableSourceProject] = {}
    for item in items:
        entry = projects.get(item.source_project_id)
        if entry is None:
            projects[item.source_project_id] = ImportableSourceProject(
                project_id=item.source_project_id,
                project_name=item.source_project_name,
                workflow_count=1,
            )
        else:
            entry.workflow_count += 1
    return sorted(projects.values(), key=lambda p: (p.project_name or "").lower())


def _is_unique_violation(exc: IntegrityError) -> bool:
    """True if the IntegrityError is a unique-constraint violation (Postgres SQLSTATE 23505)."""
    orig = getattr(exc, "orig", None)
    code = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    if code:
        return code == "23505"
    return "unique" in str(orig or exc).lower()


def _normalize_version(version: str | None) -> str:
    """Compare versions ignoring case and a leading 'v' ('1.1.0' == 'v1.1.0')."""
    return str(version or "").strip().lstrip("vV").lower()


async def import_published_workflow(
    db: AsyncSession,
    target_project_id: int,
    payload: WorkflowImportRequest,
    importer_name: str | None = None,
) -> dict[str, Any]:
    """Import one published version of a workflow from another project into ``target_project_id``.

    - The source must be a PUBLISHED version (``payload.version``) of ``payload.source_workflow_id``
      in ``payload.source_project_id``.
    - The target project must not already have a workflow with the same name.
    - Only a new row in ``agentic_workflows`` is created (status DRAFT, same version, no assignee,
      canvas deep-copied from that published version). Nothing is written to ``published_workflows``;
      that happens when someone publishes the imported workflow via ``POST /{workflow_id}/publish``.
    - The source workflow and its published history are never modified.
    """
    source_project_id = payload.source_project_id
    if source_project_id == target_project_id:
        raise BadRequestException(
            message="Invalid import target",
            detail="Source project and target project must be different.",
        )

    target_project = await get_project_by_id(db, target_project_id)
    source_project = await get_project_by_id(db, source_project_id)

    if payload.source_project_name and (
        (source_project.project_name or "").strip().lower() != payload.source_project_name.lower()
    ):
        raise BadRequestException(
            message="Source project mismatch",
            detail=(
                f"Project {source_project_id} is named '{source_project.project_name}', "
                f"not '{payload.source_project_name}'."
            ),
        )

    source_wf = await get_agentic_workflow_by_id(db, payload.source_workflow_id)
    if source_wf.project_id != source_project_id:
        raise BadRequestException(
            message="Workflow not in source project",
            detail=(
                f"Workflow {payload.source_workflow_id} does not belong to source project {source_project_id}."
            ),
        )

    # Find the requested published version ('1.1.0' matches 'v1.1.0').
    pub_res = await db.execute(
        select(PublishedWorkflow)
        .where(
            PublishedWorkflow.project_id == source_project_id,
            PublishedWorkflow.workflow_id == source_wf.id,
            PublishedWorkflow.status == "PUBLISHED",
        )
        .order_by(PublishedWorkflow.id.desc())
    )
    wanted = _normalize_version(payload.version)
    source_pub = next(
        (row for row in pub_res.scalars().all() if _normalize_version(row.version) == wanted),
        None,
    )
    if source_pub is None:
        raise NotFoundException(
            message="Version not found",
            detail=(
                f"Version '{payload.version}' of workflow '{source_wf.workflow_name}' has not been published "
                f"in project {source_project_id}."
            ),
        )

    # The target project must not already contain a workflow with this name.
    workflow_name = payload.workflow_name or source_wf.workflow_name
    dup_res = await db.execute(
        select(AgenticWorkflow).where(
            AgenticWorkflow.project_id == target_project_id,
            AgenticWorkflow.workflow_name == workflow_name,
        )
    )
    if dup_res.scalar_one_or_none():
        raise ConflictException(
            message="Workflow already exists",
            detail=f"A workflow named '{workflow_name}' already exists in project {target_project_id}.",
        )

    creator = (
        importer_name
        or target_project.created_by
        or (target_project.user.full_name if getattr(target_project, "user", None) else None)
    )
    new_wf = AgenticWorkflow(
        project_id=target_project_id,
        workflow_name=workflow_name,
        assigned_to=None,
        workflow_json=copy.deepcopy(source_pub.workflow_json) or copy.deepcopy(DEFAULT_INITIAL_CANVAS),
        status="DRAFT",  # becomes PUBLISHED (and lands in published_workflows) when someone publishes it
        version=source_pub.version,
        created_by=creator,
        updated_by=creator,
    )
    db.add(new_wf)

    try:
        await db.commit()
        await db.refresh(new_wf)
    except IntegrityError as exc:
        await db.rollback()
        # Only a unique violation means the name is taken (race with the check above).
        # Anything else (e.g. NOT NULL on assigned_to when migration 012 is missing) is a real error.
        if _is_unique_violation(exc):
            raise ConflictException(
                message="Workflow already exists",
                detail=f"A workflow named '{workflow_name}' already exists in project {target_project_id}.",
            ) from exc
        logger.exception("Integrity error importing workflow into project %s", target_project_id)
        raise InternalServerErrorException(
            message="Unable to import workflow",
            detail=f"Database rejected the imported workflow: {getattr(exc, 'orig', exc)}",
        ) from exc
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.exception("Database error importing workflow into project %s", target_project_id)
        raise InternalServerErrorException(
            message="Unable to import workflow",
            detail=f"An error occurred while importing the workflow into project {target_project_id}.",
        ) from exc

    logger.info(
        "Workflow imported",
        source_project_id=source_project_id,
        source_workflow_id=source_wf.id,
        source_published_id=source_pub.id,
        version=source_pub.version,
        target_project_id=target_project_id,
        new_workflow_id=new_wf.id,
    )
    return {
        "workflow": new_wf,
        "target_project_id": target_project_id,
        "source_project_id": source_project_id,
        "source_project_name": source_project.project_name,
        "source_workflow_id": source_wf.id,
        "source_workflow_name": source_wf.workflow_name,
        "source_version": source_pub.version,
    }
