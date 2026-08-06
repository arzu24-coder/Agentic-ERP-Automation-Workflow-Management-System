"""Business logic for workflow-service workflows."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.email import EmailConnection
from app.models.workflow import Workflow
from app.schemas.workflow import WorkflowCreate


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


async def create_workflow(db: AsyncSession, workflow: WorkflowCreate) -> Workflow:
    """Create a workflow after validating name uniqueness and email connection existence."""
    result = await db.execute(
        select(Workflow).where(Workflow.workflow_name == workflow.workflow_name)
    )
    if result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Workflow with name '{workflow.workflow_name}' already exists.",
        )

    email_connection = await db.execute(
        select(EmailConnection).where(EmailConnection.id == workflow.email_connection_id)
    )
    if not email_connection.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Email connection with id '{workflow.email_connection_id}' does not exist.",
        )

    new_workflow = Workflow(
        workflow_name=workflow.workflow_name,
        email_connection_id=workflow.email_connection_id,
        workflow_json=workflow.workflow_json,
        status=workflow.status,
        created_by=workflow.created_by,
    )

    db.add(new_workflow)
    await db.commit()
    await db.refresh(new_workflow)

    return new_workflow
