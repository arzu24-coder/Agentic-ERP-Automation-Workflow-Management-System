"""Business logic for workflow-service workflows."""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from sqlalchemy import delete as sql_delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import logger, settings
from app.models.execution import ActivityExecution, WorkflowExecution
from app.models.workflow import Workflow
from app.schemas.execution import RunWorkflowResponse
from app.schemas.workflow import (
    WorkflowCreate,
    WorkflowDeleteRequest,
    WorkflowDeleteResponse,
)
from app.services.graph import WorkflowValidationError, validate_workflow_definition
from app.services.registry import registered_types


async def list_workflows(db: AsyncSession) -> list[Workflow]:
    """Return all workflows, newest first."""
    result = await db.execute(select(Workflow).order_by(Workflow.created_at.desc()))
    return list(result.scalars().all())


async def get_workflow_by_id(db: AsyncSession, workflow_id: int) -> Workflow:
    """Return a single workflow, raising 404 if it doesn't exist."""
    result = await db.execute(select(Workflow).where(Workflow.id == workflow_id))
    workflow = result.scalar_one_or_none()

    if not workflow:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")

    return workflow


def _validate_or_400(workflow_json: dict) -> list[str]:
    try:
        return validate_workflow_definition(workflow_json, registered_types())
    except WorkflowValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


async def create_workflow(db: AsyncSession, workflow: WorkflowCreate) -> Workflow:
    """Create a generic workflow after validating name uniqueness and the graph itself."""
    result = await db.execute(
        select(Workflow).where(Workflow.workflow_name == workflow.workflow_name)
    )
    if result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Workflow with name '{workflow.workflow_name}' already exists.",
        )

    _validate_or_400(workflow.workflow_json)

    new_workflow = Workflow(
        workflow_name=workflow.workflow_name,
        description=workflow.description,
        workflow_json=workflow.workflow_json,
        status=workflow.status,
        version=1,
        created_by=workflow.created_by,
    )

    db.add(new_workflow)
    await db.commit()
    await db.refresh(new_workflow)

    return new_workflow


async def run_workflow(db: AsyncSession, workflow_id: int) -> RunWorkflowResponse:
    """Validate, persist an execution record, and start the Temporal DynamicWorkflow."""
    # Imported lazily so importing this module never requires a Temporal connection.
    from app.temporal.client import get_temporal_client

    workflow = await get_workflow_by_id(db, workflow_id)
    _validate_or_400(workflow.workflow_json)

    execution_key = f"exec_{uuid.uuid4().hex[:12]}"
    temporal_workflow_id = f"workflow_{workflow_id}_{execution_key}"

    execution = WorkflowExecution(
        execution_key=execution_key,
        workflow_id=workflow_id,
        workflow_version=workflow.version,
        temporal_workflow_id=temporal_workflow_id,
        status="PENDING",
        input_data=workflow.workflow_json,
    )
    db.add(execution)
    await db.commit()
    await db.refresh(execution)

    logger.info("[WORKFLOW] starting workflow", workflow_id=workflow_id, execution_id=execution_key)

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
        execution.status = "FAILED"
        execution.error = f"Failed to start Temporal workflow: {exc}"
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Could not start Temporal workflow: {exc}",
        ) from exc

    execution.status = "RUNNING"
    execution.temporal_run_id = handle.first_execution_run_id
    await db.commit()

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

