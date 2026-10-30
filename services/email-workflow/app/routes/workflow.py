"""Workflow routes for workflow-service."""

from __future__ import annotations

import io

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from fastapi import File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from app.services.workflow_import import (
    MAX_FILE_SIZE,
    make_export_payload,
    parse_workflow_file,
    serialize_workflow_export,
)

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

@router.get("/{workflow_id}/export")
async def export_workflow(
    workflow_id: int,
    export_format: str = "json",
    db: AsyncSession = Depends(get_db),
):
    """Download an existing workflow in a supported portable format."""
    workflow = await workflow_service.get_workflow_by_id(
        db, workflow_id
    )

    payload = make_export_payload(workflow)

    try:
        content, filename, media_type = serialize_workflow_export(
            payload,
            export_format,
            workflow.workflow_name,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    return StreamingResponse(
        io.BytesIO(content),
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"'
        },
    )


@router.post(
    "/import",
    response_model=WorkflowOut,
    status_code=status.HTTP_201_CREATED,
)
async def import_workflow(
    file: UploadFile = File(...),
    workflow_name: str = Form(..., min_length=1, max_length=255),
    description: str | None = Form(default=None, max_length=5000),
    db: AsyncSession = Depends(get_db),
) -> Workflow:
    """Import a workflow file and create a new workflow record."""
    try:
        # Read at most one byte above the limit to detect oversized files.
        data = await file.read(MAX_FILE_SIZE + 1)

        workflow_json = parse_workflow_file(
            file.filename or "",
            data,
        )

        new_workflow = WorkflowCreate(
            workflow_name=workflow_name.strip(),
            description=description,
            workflow_json=workflow_json,
            status="DRAFT",
        )

        # Reuse existing uniqueness checks, graph validation and DB creation.
        return await workflow_service.create_workflow(
            db,
            new_workflow,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    finally:
        await file.close()
