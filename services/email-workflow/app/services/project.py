"""Business logic for project workspace management."""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete as sql_delete, func, or_, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from docforensic_common.exceptions.http import (
    BadRequestException,
    ConflictException,
    InternalServerErrorException,
    NotFoundException,
)

from app.config import logger
from app.models.agentic_workflow import AgenticWorkflow
from app.models.project import Project
from app.models.published_workflow import PublishedWorkflow
from app.models.workflow import Workflow
from app.schemas.project import (
    ProjectCreate,
    ProjectDeleteResponse,
    ProjectOverviewOut,
    ProjectUpdate,
)


def _apply_project_filters(
    stmt: Any,
    search: str | None = None,
    status: str | None = None,
    user_id: int | None = None,
    created_by: str | None = None,
) -> Any:
    """Apply the list filters to a Project select statement."""
    if status:
        stmt = stmt.where(Project.status == status)
    if user_id is not None:
        stmt = stmt.where(Project.user_id == user_id)
    elif created_by:
        stmt = stmt.where(Project.created_by == created_by)
    if search:
        search_pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Project.project_name.ilike(search_pattern),
                Project.description.ilike(search_pattern),
                Project.version_name.ilike(search_pattern),
            )
        )
    return stmt


async def list_projects(
    db: AsyncSession,
    search: str | None = None,
    status: str | None = None,
    user_id: int | None = None,
    created_by: str | None = None,
    recent: bool = False,
    skip: int = 0,
    limit: int = 100,
) -> list[Project]:
    """Return all projects, filtered and ordered newest/most recent first."""
    try:
        # If recent=True, order by updated_at desc and default limit to 5
        if recent:
            stmt = select(Project).order_by(Project.updated_at.desc(), Project.created_at.desc())
            if limit == 100:
                limit = 5
        else:
            stmt = select(Project).order_by(Project.created_at.desc())

        stmt = _apply_project_filters(
            stmt, search=search, status=status, user_id=user_id, created_by=created_by
        )

        stmt = stmt.offset(skip).limit(limit)
        result = await db.execute(stmt)
        return list(result.scalars().all())

    except SQLAlchemyError:
        logger.exception("Database error while retrieving project list")
        raise InternalServerErrorException(
            message="Unable to retrieve projects",
            detail="An error occurred while retrieving projects from database.",
        )


async def get_overview_stats(
    db: AsyncSession,
    user_id: int | None = None,
    user_identity: str | None = None,
) -> dict[str, Any]:
    """Return dashboard stats: total_projects, total_workflows, active_projects, recent_projects."""
    try:
        # Total projects query
        proj_stmt = select(func.count(Project.id))
        active_proj_stmt = select(func.count(Project.id)).where(Project.status == "ACTIVE")
        if user_id is not None:
            proj_stmt = proj_stmt.where(Project.user_id == user_id)
            active_proj_stmt = active_proj_stmt.where(Project.user_id == user_id)
        elif user_identity:
            proj_stmt = proj_stmt.where(Project.created_by == user_identity)
            active_proj_stmt = active_proj_stmt.where(Project.created_by == user_identity)

        total_projects = (await db.execute(proj_stmt)).scalar() or 0
        active_projects = (await db.execute(active_proj_stmt)).scalar() or 0

        # Total workflows
        wf_stmt = select(func.count(Workflow.id))
        if user_identity:
            wf_stmt = wf_stmt.where(Workflow.created_by == user_identity)
        total_workflows = (await db.execute(wf_stmt)).scalar() or 0

        # Recent projects (limit 5)
        recent_projects = await list_projects(
            db=db,
            user_id=user_id,
            created_by=user_identity,
            recent=True,
            limit=5,
        )

        return {
            "total_projects": total_projects,
            "total_workflows": total_workflows,
            "active_projects": active_projects,
            "recent_projects": recent_projects,
        }
    except SQLAlchemyError:
        logger.exception("Database error while retrieving overview stats")
        raise InternalServerErrorException(
            message="Unable to retrieve overview statistics",
            detail="An error occurred while calculating project statistics.",
        )


async def get_project_by_id(db: AsyncSession, project_id: int) -> Project:
    """Return a single project by id, raising 404 if not found."""
    try:
        result = await db.execute(select(Project).where(Project.id == project_id))
        project = result.scalar_one_or_none()
    except SQLAlchemyError:
        logger.exception("Database error while retrieving project: %s", project_id)
        raise InternalServerErrorException(
            message="Unable to retrieve project",
            detail=f"An error occurred while retrieving project {project_id}.",
        )

    if project is None:
        raise NotFoundException(
            message="Project not found",
            detail=f"Project with ID '{project_id}' was not found.",
        )

    return project


async def create_project(
    db: AsyncSession,
    payload: ProjectCreate,
) -> Project:
    """Create a new project workspace after resolving project owner from user_id."""
    try:
        creator_name = getattr(payload, "created_by", None)

        if payload.user_id is not None:
            from app.models.users import User

            user_res = await db.execute(select(User).where(User.id == payload.user_id))
            user = user_res.scalar_one_or_none()
            if not user:
                raise NotFoundException(
                    message="User not found",
                    detail=f"User with ID '{payload.user_id}' does not exist.",
                )
            creator_name = user.full_name

        # Check whether a project with the same name and version already exists
        stmt = select(Project).where(
            Project.project_name == payload.project_name,
            Project.version_name == payload.version_name,
        )
        if payload.user_id is not None:
            stmt = stmt.where(Project.user_id == payload.user_id)
        elif creator_name:
            stmt = stmt.where(Project.created_by == creator_name)
        result = await db.execute(stmt)
        existing = result.scalar_one_or_none()
        if existing:
            raise ConflictException(
                message="Project already exists",
                detail=(
                    f"Project '{payload.project_name}' with version "
                    f"'{payload.version_name}' already exists."
                ),
            )

        new_project = Project(
            user_id=payload.user_id,
            project_name=payload.project_name,
            version_name=payload.version_name,
            description=payload.description,
            project_url=payload.project_url,
            status=payload.status,
            created_by=creator_name,
        )

        db.add(new_project)
        await db.commit()
        await db.refresh(new_project)

        logger.info(
            "Project workspace created successfully",
            project_id=new_project.id,
            user_id=new_project.user_id,
            project_name=new_project.project_name,
            version_name=new_project.version_name,
        )
        return new_project

    except (ConflictException, NotFoundException):
        raise

    except IntegrityError as exc:
        await db.rollback()
        logger.exception("Integrity error while creating project: %s", payload.project_name)
        raise ConflictException(
            message="Project already exists",
            detail=f"Project '{payload.project_name}' already exists in database.",
        ) from exc

    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Database error while creating project: %s", payload.project_name)
        raise InternalServerErrorException(
            message="Unable to create project",
            detail="An error occurred while creating the project.",
        )


async def ensure_all_project_workflows_published(
    db: AsyncSession,
    project_id: int,
) -> list[AgenticWorkflow]:
    """Verify every workflow in ``project_id`` is already published.

    Raises BadRequestException if the project has no workflows or if any workflow
    in ``agentic_workflows`` is not published (status != 'PUBLISHED' or missing a
    PUBLISHED snapshot in ``published_workflows``).
    """
    wf_res = await db.execute(
        select(AgenticWorkflow).where(AgenticWorkflow.project_id == project_id)
    )
    project_workflows = list(wf_res.scalars().all())

    if not project_workflows:
        raise BadRequestException(
            message="Cannot publish project",
            detail=(
                f"Project '{project_id}' has no workflows. "
                "Add and publish at least one workflow before publishing the project."
            ),
        )

    pub_res = await db.execute(
        select(PublishedWorkflow.workflow_id).where(
            PublishedWorkflow.project_id == project_id,
            PublishedWorkflow.status == "PUBLISHED",
        )
    )
    published_wf_ids = set(pub_res.scalars().all())

    unpublished = [
        wf
        for wf in project_workflows
        if (wf.status or "").upper() != "PUBLISHED" or wf.id not in published_wf_ids
    ]
    if unpublished:
        details = ", ".join(
            f"'{wf.workflow_name}' (ID {wf.id}, status={wf.status})"
            for wf in unpublished
        )
        raise BadRequestException(
            message="Unpublished workflows in project",
            detail=(
                "Cannot publish project because some workflows in this project are not published yet: "
                f"{details}. Please publish all workflows in this project first."
            ),
        )

    return project_workflows


async def update_project(
    db: AsyncSession,
    project_id: int,
    payload: ProjectUpdate,
) -> Project:
    """Update fields on an existing project workspace."""
    project = await get_project_by_id(db, project_id)

    update_data = payload.model_dump(exclude_unset=True)
    if not update_data:
        return project

    if str(update_data.get("status") or "").strip().upper() == "PUBLISHED":
        await ensure_all_project_workflows_published(db, project_id)
        update_data["status"] = "PUBLISHED"

    # Check for name/version conflict if either is being updated
    new_user_id = update_data.get("user_id", project.user_id)
    new_name = update_data.get("project_name", project.project_name)
    new_version = update_data.get("version_name", project.version_name)

    if new_name != project.project_name or new_version != project.version_name or new_user_id != project.user_id:
        conflict_stmt = select(Project).where(
            Project.project_name == new_name,
            Project.version_name == new_version,
            Project.id != project_id,
        )
        if new_user_id is not None:
            conflict_stmt = conflict_stmt.where(Project.user_id == new_user_id)
        conflict_res = await db.execute(conflict_stmt)
        if conflict_res.scalar_one_or_none():
            raise ConflictException(
                message="Project version conflict",
                detail=(
                    f"Another project '{new_name}' with version "
                    f"'{new_version}' already exists."
                ),
            )

    try:
        for field, value in update_data.items():
            setattr(project, field, value)

        await db.commit()
        await db.refresh(project)

        logger.info("Project updated successfully", project_id=project_id)
        return project

    except IntegrityError as exc:
        await db.rollback()
        logger.exception("Integrity error updating project: %s", project_id)
        raise ConflictException(
            message="Project conflict",
            detail="A project with these unique attributes already exists.",
        ) from exc

    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Database error updating project: %s", project_id)
        raise InternalServerErrorException(
            message="Unable to update project",
            detail=f"An error occurred while updating project {project_id}.",
        )


async def delete_project_by_id(
    db: AsyncSession,
    project_id: int,
) -> ProjectDeleteResponse:
    """Delete a single project by id."""
    await get_project_by_id(db, project_id)
    try:
        stmt = sql_delete(Project).where(Project.id == project_id)
        await db.execute(stmt)
        await db.commit()

        logger.info("Project deleted successfully", project_id=project_id)
        return ProjectDeleteResponse(
            status="success",
            message=f"Project '{project_id}' deleted successfully.",
            deleted_count=1,
            deleted_ids=[project_id],
        )

    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Database error deleting project: %s", project_id)
        raise InternalServerErrorException(
            message="Unable to delete project",
            detail=f"An error occurred while deleting project {project_id}.",
        )


async def delete_projects_by_ids(
    db: AsyncSession,
    ids: list[int],
) -> ProjectDeleteResponse:
    """Batch delete projects by a list of IDs."""
    if not ids:
        raise BadRequestException(
            message="No project IDs provided",
            detail="A non-empty list of IDs is required for batch deletion.",
        )

    try:
        res = await db.execute(select(Project.id).where(Project.id.in_(ids)))
        found_ids = list(res.scalars().all())

        if not found_ids:
            raise NotFoundException(
                message="Projects not found",
                detail=f"None of the provided project IDs {ids} exist.",
            )

        stmt = sql_delete(Project).where(Project.id.in_(found_ids))
        await db.execute(stmt)
        await db.commit()

        logger.info("Projects batch deleted", deleted_ids=found_ids)
        return ProjectDeleteResponse(
            status="success",
            message=f"Successfully deleted {len(found_ids)} project(s).",
            deleted_count=len(found_ids),
            deleted_ids=found_ids,
        )
    except (NotFoundException, BadRequestException):
        raise
    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Database error batch deleting projects: %s", ids)
        raise InternalServerErrorException(
            message="Unable to delete projects",
            detail="An error occurred while deleting projects.",
        )


async def list_project_workflows(
    db: AsyncSession,
    project_id: int,
) -> list[Workflow]:
    """Retrieve all workflows belonging to a project."""
    await get_project_by_id(db, project_id)
    try:
        result = await db.execute(
            select(Workflow)
            .where(Workflow.project_id == project_id)
            .order_by(Workflow.created_at.desc())
        )
        return list(result.scalars().all())
    except SQLAlchemyError:
        logger.exception("Error listing workflows for project %s", project_id)
        raise InternalServerErrorException(
            message="Unable to retrieve workflows for project",
            detail=f"An error occurred while retrieving workflows for project {project_id}.",
        )


