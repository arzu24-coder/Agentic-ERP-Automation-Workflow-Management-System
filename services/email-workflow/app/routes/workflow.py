"""Workflow routes for workflow-service."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.workflow import Workflow
from app.schemas.execution import RunWorkflowResponse
from app.schemas.workflow import (
    WorkflowCreate,
    WorkflowDeleteRequest,
    WorkflowDeleteResponse,
    WorkflowOut,
    WorkflowUpdate,
)
from app.services import workflow as workflow_service

router = APIRouter(tags=["Workflows"])


@router.get("/", response_model=list[WorkflowOut])
async def get_workflows(
    db: AsyncSession = Depends(get_db),
) -> list[Workflow]:
    """GET all workflows, newest first."""
    return await workflow_service.list_workflows(db)


@router.get("/{workflow_id}", response_model=WorkflowOut)
async def get_workflow(
    workflow_id: int,
    db: AsyncSession = Depends(get_db),
) -> Workflow:
    """GET a single workflow by id."""
    return await workflow_service.get_workflow_by_id(db, workflow_id)


@router.post("/", response_model=WorkflowOut, status_code=status.HTTP_201_CREATED)
async def create_workflow(
    workflow: WorkflowCreate,
    db: AsyncSession = Depends(get_db),
) -> Workflow:
    """POST create a new (generic) workflow — validated nodes/edges graph."""
    return await workflow_service.create_workflow(db, workflow)


@router.put("/{workflow_id}", response_model=WorkflowOut)
async def update_workflow(
    workflow_id: int,
    workflow: WorkflowUpdate,
    db: AsyncSession = Depends(get_db),
) -> Workflow:
    """PUT update an existing workflow — only fields provided are changed."""
    return await workflow_service.update_workflow(db, workflow_id, workflow)


@router.post("/{workflow_id}/run", response_model=RunWorkflowResponse, status_code=status.HTTP_202_ACCEPTED)
async def run_workflow(
    workflow_id: int,
    db: AsyncSession = Depends(get_db),
) -> RunWorkflowResponse:
    """POST start a Temporal DynamicWorkflow execution for this workflow."""
    return await workflow_service.run_workflow(db, workflow_id)


@router.delete("/", response_model=WorkflowDeleteResponse)
async def delete_workflows(
    payload: WorkflowDeleteRequest,
    db: AsyncSession = Depends(get_db),
) -> WorkflowDeleteResponse:
    return await workflow_service.delete_workflows_by_ids(
        db, payload.ids
    )
