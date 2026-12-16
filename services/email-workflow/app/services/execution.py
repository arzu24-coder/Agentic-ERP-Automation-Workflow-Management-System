"""Business logic for reading workflow/activity execution status."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from docforensic_common.exceptions.http import (
    InternalServerErrorException,
    NotFoundException,
)

from app.models.execution import ActivityExecution, WorkflowExecution
from app.schemas.execution import ActivityExecutionOut, WorkflowExecutionOut

from app.config import logger


async def get_execution(db: AsyncSession, execution_key: str) -> WorkflowExecutionOut:
    """Return a workflow execution (with its per-node activity executions) by its public key."""
    try:
        # Get workflow execution.
        result = await db.execute(
            select(WorkflowExecution).where(
                WorkflowExecution.execution_key == execution_key
            )
        )

        execution = result.scalar_one_or_none()

    except SQLAlchemyError:
        logger.exception(
            "Database error while retrieving execution: %s",
            execution_key,
        )

        raise InternalServerErrorException(
            message="Unable to retrieve execution",
            detail="An error occurred while retrieving the execution.",
        )

    if execution is None:
        raise NotFoundException(
            message="Execution not found",
            detail=(
                f"Execution with key "
                f"'{execution_key}' was not found."
            ),
        )

    try:
        # Get activity executions belonging to the workflow execution.
        activities_result = await db.execute(
            select(ActivityExecution)
            .where(
                ActivityExecution.execution_id == execution.id
            )
            .order_by(ActivityExecution.id)
        )

        activities = list(
            activities_result.scalars().all()
        )

    except SQLAlchemyError:
        logger.exception(
            "Database error while retrieving activities "
            "for execution: %s",
            execution_key,
        )

        raise InternalServerErrorException(
            message="Unable to retrieve execution activities",
            detail=(
                "An error occurred while retrieving "
                "the execution activities."
            ),
        )

    return WorkflowExecutionOut(
        execution_id=execution.execution_key,
        workflow_id=execution.workflow_id,
        project_id=execution.project_id,
        published_workflow_id=execution.published_workflow_id,
        published_version=execution.published_version,
        workflow_version=execution.workflow_version,
        temporal_workflow_id=execution.temporal_workflow_id,
        temporal_run_id=execution.temporal_run_id,
        status=execution.status,
        result=execution.output_data,
        error=execution.error,
        started_at=execution.started_at,
        completed_at=execution.completed_at,
        activities=[
            ActivityExecutionOut.model_validate(activity)
            for activity in activities
        ],
    )
