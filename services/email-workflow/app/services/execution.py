"""Business logic for reading workflow/activity execution status."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.execution import ActivityExecution, WorkflowExecution
from app.schemas.execution import ActivityExecutionOut, WorkflowExecutionOut


async def get_execution(db: AsyncSession, execution_key: str) -> WorkflowExecutionOut:
    """Return a workflow execution (with its per-node activity executions) by its public key."""
    result = await db.execute(
        select(WorkflowExecution).where(WorkflowExecution.execution_key == execution_key)
    )
    execution = result.scalar_one_or_none()
    if not execution:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found")

    activities_result = await db.execute(
        select(ActivityExecution)
        .where(ActivityExecution.execution_id == execution.id)
        .order_by(ActivityExecution.id)
    )
    activities = list(activities_result.scalars().all())

    return WorkflowExecutionOut(
        execution_id=execution.execution_key,
        workflow_id=execution.workflow_id,
        workflow_version=execution.workflow_version,
        temporal_workflow_id=execution.temporal_workflow_id,
        temporal_run_id=execution.temporal_run_id,
        status=execution.status,
        result=execution.output_data,
        error=execution.error,
        started_at=execution.started_at,
        completed_at=execution.completed_at,
        activities=[ActivityExecutionOut.model_validate(a) for a in activities],
    )
