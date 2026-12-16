"""Workflow schedule API routes.

Exposes endpoints for creating, retrieving, updating, deleting, pausing,
resuming, manually triggering, viewing execution history, and previewing
upcoming runs for Temporal workflow schedules.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.schedule import (
    ExecutionHistoryItem,
    ScheduleActionResponse,
    ScheduleCreate,
    ScheduleOut,
    ScheduleUpdate,
    UpcomingRunsResponse,
)
from app.services import schedule_service

router = APIRouter(tags=["Schedules"])


@router.post(
    "",
    response_model=ScheduleOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create workflow schedule",
    description="Register an advanced alarm-based (ONCE) or recurring (RECURRING) schedule with Temporal.",
)
async def create_schedule(
    payload: ScheduleCreate,
    db: AsyncSession = Depends(get_db),
) -> ScheduleOut:
    return await schedule_service.create_schedule(db, payload)


@router.get(
    "",
    response_model=list[ScheduleOut],
    summary="List all workflow schedules",
    description="Retrieve all workflow schedules, optionally filtered by workflow_id, status, or schedule_type.",
)
async def list_schedules(
    workflow_id: int | None = Query(default=None, description="Filter by workflow ID"),
    schedule_status: str | None = Query(default=None, alias="status", description="Filter by status (ACTIVE, PAUSED, etc.)"),
    schedule_type: str | None = Query(default=None, description="Filter by schedule_type (ONCE, RECURRING)"),
    db: AsyncSession = Depends(get_db),
) -> list[ScheduleOut]:
    return await schedule_service.list_schedules(
        db, workflow_id=workflow_id, status=schedule_status, schedule_type=schedule_type
    )


@router.get(
    "/{schedule_id}",
    response_model=ScheduleOut,
    summary="Get schedule details",
    description="Retrieve a single schedule by ID, synchronized with Temporal's live metadata.",
)
async def get_schedule(
    schedule_id: int,
    db: AsyncSession = Depends(get_db),
) -> ScheduleOut:
    return await schedule_service.get_schedule(db, schedule_id)


@router.put(
    "/{schedule_id}",
    response_model=ScheduleOut,
    summary="Update workflow schedule",
    description="Update an existing schedule definition and propagate changes to Temporal.",
)
async def update_schedule(
    schedule_id: int,
    payload: ScheduleUpdate,
    db: AsyncSession = Depends(get_db),
) -> ScheduleOut:
    return await schedule_service.update_schedule(db, schedule_id, payload)


@router.delete(
    "/{schedule_id}",
    response_model=ScheduleActionResponse,
    summary="Delete workflow schedule",
    description="Delete a schedule from Temporal and remove its record from the database.",
)
async def delete_schedule(
    schedule_id: int,
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await schedule_service.delete_schedule(db, schedule_id)


@router.post(
    "/{schedule_id}/pause",
    response_model=ScheduleOut,
    summary="Pause workflow schedule",
    description="Pause an active Temporal schedule without deleting it.",
)
async def pause_schedule(
    schedule_id: int,
    db: AsyncSession = Depends(get_db),
) -> ScheduleOut:
    return await schedule_service.pause_schedule(db, schedule_id)


@router.post(
    "/{schedule_id}/resume",
    response_model=ScheduleOut,
    summary="Resume workflow schedule",
    description="Resume a paused Temporal schedule.",
)
async def resume_schedule(
    schedule_id: int,
    db: AsyncSession = Depends(get_db),
) -> ScheduleOut:
    return await schedule_service.resume_schedule(db, schedule_id)


@router.post(
    "/{schedule_id}/trigger",
    response_model=ScheduleActionResponse,
    summary="Trigger workflow schedule immediately",
    description="Execute the scheduled workflow immediately without waiting for the next slot.",
)
async def trigger_schedule(
    schedule_id: int,
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await schedule_service.trigger_schedule(db, schedule_id)


@router.get(
    "/{schedule_id}/history",
    response_model=list[ExecutionHistoryItem],
    summary="Get schedule execution history",
    description="Retrieve execution runs triggered by this schedule.",
)
async def get_schedule_history(
    schedule_id: int,
    db: AsyncSession = Depends(get_db),
) -> list[ExecutionHistoryItem]:
    return await schedule_service.get_schedule_history(db, schedule_id)


@router.get(
    "/{schedule_id}/next-runs",
    response_model=UpcomingRunsResponse,
    summary="Get upcoming execution times",
    description="Retrieve the next upcoming execution timestamps computed by Temporal.",
)
async def get_upcoming_runs(
    schedule_id: int,
    count: int = Query(default=5, ge=1, le=20, description="Number of upcoming execution times to return"),
    db: AsyncSession = Depends(get_db),
) -> UpcomingRunsResponse:
    return await schedule_service.get_upcoming_runs(db, schedule_id, count=count)
