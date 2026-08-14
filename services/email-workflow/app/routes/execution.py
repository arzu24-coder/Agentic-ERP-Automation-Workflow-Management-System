"""Execution status routes for workflow-service."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.execution import WorkflowExecutionOut
from app.services import execution as execution_service

router = APIRouter(tags=["Executions"])


@router.get("/{execution_id}", response_model=WorkflowExecutionOut)
async def get_execution(
    execution_id: str,
    db: AsyncSession = Depends(get_db),
) -> WorkflowExecutionOut:
    """GET the status/result of a workflow execution, including per-node activity status."""
    return await execution_service.get_execution(db, execution_id)
