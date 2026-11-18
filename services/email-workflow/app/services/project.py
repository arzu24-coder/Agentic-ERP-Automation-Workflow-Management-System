"""Business logic for project workspace management."""

from __future__ import annotations

from sqlalchemy import delete as sql_delete, or_, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from docforensic_common.exceptions.http import (
    BadRequestException,
    ConflictException,
    InternalServerErrorException,
    NotFoundException,
)

from app.config import logger
from app.models.project import Project
from app.models.workflow import Workflow
from app.schemas.project import (
    ProjectCreate,
    ProjectDeleteResponse,
    ProjectUpdate,
)


async def list_projects(
    db: AsyncSession,
    search: str | None = None,
    status: str | None = None,
    created_by: str | None = None,
    skip: int = 0,
    limit: int = 100,
) -> list[Project]:
    """Return all projects, filtered and ordered newest first."""
    try:
        stmt = select(Project).order_by(Project.created_at.desc())

        if status:
            stmt = stmt.where(Project.status == status)
        if created_by:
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

        stmt = stmt.offset(skip).limit(limit)
        result = await db.execute(stmt)
        return list(result.scalars().all())

    except SQLAlchemyError:
        logger.exception("Database error while retrieving project list")
        raise InternalServerErrorException(
            message="Unable to retrieve projects",
            detail="An error occurred while retrieving projects from database.",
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
    """Create a new project workspace after checking duplicate project_name & version_name."""
    try:
        # Check whether a project with the same name and version already exists
        result = await db.execute(
            select(Project).where(
                Project.project_name == payload.project_name,
                Project.version_name == payload.version_name,
            )
        )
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
            project_name=payload.project_name,
            version_name=payload.version_name,
            description=payload.description,
            project_url=payload.project_url,
            status=payload.status,
            created_by=payload.created_by,
        )

        db.add(new_project)
        await db.commit()
        await db.refresh(new_project)

        logger.info(
            "Project workspace created successfully",
            project_id=new_project.id,
            project_name=new_project.project_name,
            version_name=new_project.version_name,
        )
        return new_project

    except ConflictException:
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


async def update_project(
    db: AsyncSession,
    project_id: int,
    payload: ProjectUpdate,
) -> Project:
    """Update an existing project workspace. Only fields provided are modified."""
    project = await get_project_by_id(db, project_id)
    update_data = payload.model_dump(exclude_unset=True)

    if not update_data:
        return project

    # Check for name/version conflict if either is updated
    new_name = update_data.get("project_name", project.project_name)
    new_version = update_data.get("version_name", project.version_name)

    if "project_name" in update_data or "version_name" in update_data:
        conflict_res = await db.execute(
            select(Project).where(
                Project.project_name == new_name,
                Project.version_name == new_version,
                Project.id != project_id,
            )
        )
        if conflict_res.scalar_one_or_none():
            raise ConflictException(
                message="Project already exists",
                detail=f"Another project named '{new_name}' with version '{new_version}' already exists.",
            )

    try:
        for key, value in update_data.items():
            setattr(project, key, value)

        await db.commit()
        await db.refresh(project)
        logger.info("Project updated successfully", project_id=project.id)
        return project

    except IntegrityError as exc:
        await db.rollback()
        raise ConflictException(
            message="Project update conflict",
            detail="A conflict occurred while updating project.",
        ) from exc
    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Database error updating project %s", project_id)
        raise InternalServerErrorException(
            message="Unable to update project",
            detail="An error occurred while updating the project.",
        )


async def delete_project_by_id(
    db: AsyncSession,
    project_id: int,
) -> ProjectDeleteResponse:
    """Delete a single project by id."""
    project = await get_project_by_id(db, project_id)

    try:
        await db.delete(project)
        await db.commit()
        logger.info("Project deleted successfully", project_id=project_id)
        return ProjectDeleteResponse(
            status="success",
            message=f"Project with ID '{project_id}' deleted successfully.",
            deleted_count=1,
            deleted_ids=[project_id],
        )
    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Database error deleting project %s", project_id)
        raise InternalServerErrorException(
            message="Unable to delete project",
            detail=f"An error occurred while deleting project {project_id}.",
        )


async def delete_projects_by_ids(
    db: AsyncSession,
    ids: list[int],
) -> ProjectDeleteResponse:
    """Batch delete projects by a list of ids."""
    if not ids:
        raise BadRequestException(
            message="No project IDs provided",
            detail="The 'ids' list must contain at least one project ID.",
        )

    try:
        existing_result = await db.execute(select(Project.id).where(Project.id.in_(ids)))
        found_ids = [row[0] for row in existing_result.all()]

        if not found_ids:
            raise NotFoundException(
                message="Projects not found",
                detail="None of the specified projects were found.",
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


async def assign_workflow_to_project(
    db: AsyncSession,
    project_id: int,
    workflow_id: int,
) -> Workflow:
    """Associate an existing workflow with a project."""
    await get_project_by_id(db, project_id)
    wf_res = await db.execute(select(Workflow).where(Workflow.id == workflow_id))
    workflow = wf_res.scalar_one_or_none()
    if not workflow:
        raise NotFoundException(
            message="Workflow not found",
            detail=f"Workflow with ID '{workflow_id}' was not found.",
        )

    try:
        workflow.project_id = project_id
        await db.commit()
        await db.refresh(workflow)
        logger.info(
            "Workflow assigned to project",
            workflow_id=workflow_id,
            project_id=project_id,
        )
        return workflow
    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Error assigning workflow %s to project %s", workflow_id, project_id)
        raise InternalServerErrorException(
            message="Unable to assign workflow to project",
            detail="An error occurred while associating workflow with project.",
        )
