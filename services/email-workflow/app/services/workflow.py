"""Business logic for workflow-service workflows."""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from sqlalchemy import delete as sql_delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import SQLAlchemyError, IntegrityError

from docforensic_common.exceptions.http import (
    InternalServerErrorException,
    NotFoundException,
    BadRequestException,
    ConflictException,
)

from app.activities.http_request import (
    encrypt_http_node_secrets,
    mask_encrypted_values,
    mask_http_node_secrets,
)
from app.config import logger, settings
from app.models.execution import ActivityExecution, WorkflowExecution
from app.models.project import Project
from app.models.workflow import Workflow
from app.schemas.execution import RunWorkflowResponse
from app.schemas.workflow import (
    WorkflowCreate,
    WorkflowDeleteRequest,
    WorkflowDeleteResponse,
    WorkflowUpdate,
)
from app.services.graph import WorkflowValidationError, validate_workflow_definition
from app.services.registry import registered_types
from app.services.uploaded_file_processor import process_workflow_uploaded_files


async def list_workflows(db: AsyncSession) -> list[Workflow]:
    """Return all workflows, newest first."""
    try:
        result = await db.execute(select(Workflow).order_by(Workflow.created_at.desc()))

        return list(result.scalars().all())

    except SQLAlchemyError:
        logger.exception(
            "Database error while retrieving workflow list"
        )

        raise InternalServerErrorException(
            message="Unable to retrieve workflows",
            detail="An error occurred while retrieving workflows.",
        )


async def get_workflow_by_id(db: AsyncSession, workflow_id: int) -> Workflow:
    """Return a single workflow, raising 404 if it doesn't exist."""
    try:
        result = await db.execute(select(Workflow).where(Workflow.id == workflow_id))
        workflow = result.scalar_one_or_none()

    except SQLAlchemyError:
        logger.exception(
            "Database error while retrieving workflow: %s",
            workflow_id,
        )

        raise InternalServerErrorException(
            message="Unable to retrieve workflow",
            detail="An error occurred while retrieving the workflow.",
        )

    if workflow is None:
        raise NotFoundException(
            message="Workflow not found",
            detail=f"Workflow with ID '{workflow_id}' was not found.",
        )

    return workflow


def _validate_or_400(workflow_json: dict) -> list[str]:
    try:
        return validate_workflow_definition(
            workflow_json,
            registered_types(),
        )   

    except WorkflowValidationError as exc:
        raise BadRequestException(
            message="Invalid workflow definition",
            detail=str(exc),
        ) from exc


async def create_workflow(
    db: AsyncSession,
    workflow: WorkflowCreate,
) -> Workflow:
    """Create a generic workflow after validating name uniqueness and graph."""

    try:
        # Check whether workflow with the same name already exists.
        result = await db.execute(
            select(Workflow).where(
                Workflow.workflow_name == workflow.workflow_name
            )
        )

        existing_workflow = result.scalar_one_or_none()

        if existing_workflow:
            raise ConflictException(
                message="Workflow already exists",
                detail=(
                    f"Workflow with name "
                    f"'{workflow.workflow_name}' already exists."
                ),
            )

        # Validate workflow definition.
        try:
            validate_workflow_definition(
                workflow.workflow_json,
                registered_types(),
            )
        except WorkflowValidationError as exc:
            raise BadRequestException(
                message="Invalid workflow definition",
                detail=str(exc),
            ) from exc

        # Process and upload any UploadedFileItem in workflow_json to S3
        cleaned_workflow_json = await process_workflow_uploaded_files(
            db=db,
            workflow_json=workflow.workflow_json,
        )
        cleaned_workflow_json = encrypt_http_node_secrets(cleaned_workflow_json)

        # Validate project exists if project_id is provided
        if workflow.project_id is not None:
            proj_res = await db.execute(
                select(Project.id).where(Project.id == workflow.project_id)
            )
            if not proj_res.scalar_one_or_none():
                raise NotFoundException(
                    message="Project not found",
                    detail=f"Project with ID '{workflow.project_id}' was not found.",
                )

        # Create workflow object.
        new_workflow = Workflow(
            workflow_name=workflow.workflow_name,
            description=workflow.description,
            workflow_json=cleaned_workflow_json,
            status=workflow.status,
            version=1,
            created_by=workflow.created_by,
            project_id=workflow.project_id,
        )

        db.add(new_workflow)

        # Save workflow.
        await db.commit()

        # Load generated fields such as ID and timestamps.
        await db.refresh(new_workflow)

        return new_workflow

    except ConflictException:
        # Business-level duplicate error.
        raise

    except BadRequestException:
        # Workflow definition validation error.
        raise

    except IntegrityError:
        # Handles DB-level unique/foreign-key constraint violations.
        await db.rollback()

        logger.exception(
            "Integrity error while creating workflow: %s",
            workflow.workflow_name,
        )

        raise ConflictException(
            message="Workflow already exists",
            detail=(
                f"Workflow with name "
                f"'{workflow.workflow_name}' "
                f"already exists."
            ),
        )

    except SQLAlchemyError:
        # Handles other database errors.
        await db.rollback()

        logger.exception(
            "Database error while creating workflow: %s",
            workflow.workflow_name,
        )

        raise InternalServerErrorException(
            message="Unable to create workflow",
            detail="An error occurred while creating the workflow.",
        )


async def update_workflow(
    db: AsyncSession,
    workflow_id: int,
    payload: WorkflowUpdate,
) -> Workflow:
    """Update an existing workflow. Only fields present in payload are changed."""

    result = await db.execute(select(Workflow).where(Workflow.id == workflow_id))
    existing_workflow = result.scalar_one_or_none()

    if existing_workflow is None:
        raise NotFoundException(
            message="Workflow not found",
            detail=f"Workflow with ID '{workflow_id}' was not found.",
        )

    update_data = payload.model_dump(exclude_unset=True)

    try:
        # If renaming, ensure the new name isn't already taken by another workflow.
        if "workflow_name" in update_data:
            name_result = await db.execute(
                select(Workflow).where(
                    Workflow.workflow_name == update_data["workflow_name"],
                    Workflow.id != workflow_id,
                )
            )

            if name_result.scalar_one_or_none():
                raise ConflictException(
                    message="Workflow already exists",
                    detail=(
                        f"Workflow with name "
                        f"'{update_data['workflow_name']}' already exists."
                    ),
                )

        # If the graph is changing, re-validate and process files before saving.
        if "workflow_json" in update_data:
            _validate_or_400(update_data["workflow_json"])
            cleaned_json = await process_workflow_uploaded_files(
                db=db,
                workflow_json=update_data["workflow_json"],
            )
            cleaned_json = encrypt_http_node_secrets(
                cleaned_json,
                existing_workflow_json=existing_workflow.workflow_json,
            )
            update_data["workflow_json"] = cleaned_json

        # If project_id is being updated, ensure target project exists
        if "project_id" in update_data and update_data["project_id"] is not None:
            proj_res = await db.execute(
                select(Project.id).where(Project.id == update_data["project_id"])
            )
            if not proj_res.scalar_one_or_none():
                raise NotFoundException(
                    message="Project not found",
                    detail=f"Project with ID '{update_data['project_id']}' was not found.",
                )

        for field, value in update_data.items():
            setattr(existing_workflow, field, value)

        if update_data:
            existing_workflow.version += 1

        await db.commit()
        await db.refresh(existing_workflow)

        return existing_workflow

    except ConflictException:
        raise

    except BadRequestException:
        raise

    except IntegrityError:
        await db.rollback()

        logger.exception(
            "Integrity error while updating workflow: %s",
            workflow_id,
        )

        raise ConflictException(
            message="Workflow already exists",
            detail="A workflow with this name already exists.",
        )

    except SQLAlchemyError:
        await db.rollback()

        logger.exception(
            "Database error while updating workflow: %s",
            workflow_id,
        )

        raise InternalServerErrorException(
            message="Unable to update workflow",
            detail="An error occurred while updating the workflow.",
        )


async def run_workflow(
    db: AsyncSession,
    workflow_id: int,
) -> RunWorkflowResponse:
    """Validate, persist an execution record, and start Temporal workflow."""

    # Imported lazily so importing this module never requires
    # a Temporal connection.
    from app.temporal.client import get_temporal_client

    # ---------------------------------------------------------
    # Get workflow
    # ---------------------------------------------------------
    try:
        result = await db.execute(
            select(Workflow).where(
                Workflow.id == workflow_id
            )
        )

        workflow = result.scalar_one_or_none()

    except SQLAlchemyError:
        logger.exception(
            "Database error while retrieving workflow for run: %s",
            workflow_id,
        )

        raise InternalServerErrorException(
            message="Unable to retrieve workflow",
            detail="An error occurred while retrieving the workflow.",
        )

    if workflow is None:
        raise NotFoundException(
            message="Workflow not found",
            detail=f"Workflow with ID '{workflow_id}' was not found.",
        )

    # ---------------------------------------------------------
    # Validate workflow definition
    # ---------------------------------------------------------
    try:
        validate_workflow_definition(
            workflow.workflow_json,
            registered_types(),
        )
    except WorkflowValidationError as exc:
        raise BadRequestException(
            message="Invalid workflow definition",
            detail=str(exc),
        ) from exc

    # ---------------------------------------------------------
    # Create execution
    # ---------------------------------------------------------
    execution_key = f"exec_{uuid.uuid4().hex[:12]}"
    temporal_workflow_id = (
        f"workflow_{workflow_id}_{execution_key}"
    )

    execution = WorkflowExecution(
        execution_key=execution_key,
        workflow_id=workflow_id,
        workflow_version=workflow.version,
        temporal_workflow_id=temporal_workflow_id,
        status="PENDING",
        input_data=mask_encrypted_values(mask_http_node_secrets(workflow.workflow_json)),
    )

    try:
        db.add(execution)

        await db.commit()
        await db.refresh(execution)

    except IntegrityError:
        await db.rollback()

        logger.exception(
            "Integrity error while creating execution "
            "for workflow: %s",
            workflow_id,
        )

        raise ConflictException(
            message="Execution already exists",
            detail="Unable to create a duplicate workflow execution.",
        )

    except SQLAlchemyError:
        await db.rollback()

        logger.exception(
            "Database error while creating execution "
            "for workflow: %s",
            workflow_id,
        )

        raise InternalServerErrorException(
            message="Unable to create workflow execution",
            detail=(
                "An error occurred while creating "
                "the workflow execution."
            ),
        )

    logger.info(
        "[WORKFLOW] starting workflow",
        workflow_id=workflow_id,
        execution_id=execution_key,
    )

    # ---------------------------------------------------------
    # Start Temporal workflow
    # ---------------------------------------------------------
    try:
        client = await get_temporal_client()

        handle = await client.start_workflow(
            "DynamicWorkflow",
            {
                "execution_id": execution.id,
                "workflow_id": workflow_id,
                "workflow_definition": workflow.workflow_json,
            },
            id=temporal_workflow_id,
            task_queue=settings.temporal_task_queue,
        )

    except Exception as exc:
        logger.exception(
            "Failed to start Temporal workflow: %s",
            temporal_workflow_id,
        )

        execution.status = "FAILED"
        execution.error = (
            f"Failed to start Temporal workflow: {exc}"
        )

        try:
            await db.commit()

        except SQLAlchemyError:
            await db.rollback()

            logger.exception(
                "Failed to update execution status to FAILED: %s",
                execution_key,
            )

        raise InternalServerErrorException(
            message="Unable to start workflow",
            detail="The workflow execution could not be started.",
        ) from exc

    # ---------------------------------------------------------
    # Update execution to RUNNING
    # ---------------------------------------------------------
    execution.status = "RUNNING"
    execution.temporal_run_id = handle.first_execution_run_id

    try:
        await db.commit()

    except SQLAlchemyError:
        await db.rollback()

        logger.exception(
            "Database error while updating execution to RUNNING: %s",
            execution_key,
        )

        raise InternalServerErrorException(
            message="Unable to update workflow execution",
            detail=(
                "The workflow started, but its execution "
                "status could not be updated."
            ),
        )

    return RunWorkflowResponse(
        execution_id=execution_key,
        workflow_id=workflow_id,
        temporal_workflow_id=temporal_workflow_id,
        status="RUNNING",
    )


async def _delete_workflow_cascade(db: AsyncSession, workflow_ids: list[int]) -> None:
    """Cleanly delete child execution records before deleting workflows."""
    if not workflow_ids:
        return
    exec_res = await db.execute(
        select(WorkflowExecution.id).where(WorkflowExecution.workflow_id.in_(workflow_ids))
    )
    exec_ids = list(exec_res.scalars().all())

    if exec_ids:
        await db.execute(
            sql_delete(ActivityExecution).where(ActivityExecution.execution_id.in_(exec_ids))
        )
        await db.execute(
            sql_delete(WorkflowExecution).where(WorkflowExecution.id.in_(exec_ids))
        )


async def delete_workflows_by_ids(
    db: AsyncSession,
    ids: list[int],
) -> WorkflowDeleteResponse:
    """Delete one or multiple workflows by their IDs in a single SQL delete operation.

    Handles single and batch deletion with graceful non-existing ID handling.
    """
    unique_ids = list(dict.fromkeys(ids))
    if not unique_ids:
        return WorkflowDeleteResponse(
            status="success",
            message="No workflows found for deletion",
            deleted_count=0,
            deleted_ids=[],
        )

    result = await db.execute(select(Workflow).where(Workflow.id.in_(unique_ids)))
    workflows = list(result.scalars().all())

    if not workflows:
        return WorkflowDeleteResponse(
            status="success",
            message="No workflows found for deletion",
            deleted_count=0,
            deleted_ids=[],
        )

    found_id_set = {wf.id for wf in workflows}
    found_ids = [wf_id for wf_id in unique_ids if wf_id in found_id_set]

    await _delete_workflow_cascade(db, found_ids)
    await db.execute(sql_delete(Workflow).where(Workflow.id.in_(found_ids)))
    await db.commit()

    return WorkflowDeleteResponse(
        status="success",
        message="Workflows deleted successfully",
        deleted_count=len(found_ids),
        deleted_ids=found_ids,
    )


# Alias for architecture diagram naming
delete_by_ids = delete_workflows_by_ids

