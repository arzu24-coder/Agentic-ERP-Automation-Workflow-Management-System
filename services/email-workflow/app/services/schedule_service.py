"""Advanced Workflow Schedule Service.

Orchestrates schedule persistence in PostgreSQL and schedule lifecycle
in Temporal's native Schedule engine.
Supports ONCE and RECURRING schedules, multi-slot calendars,
retries, execution history, and upcoming execution queries.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
import uuid

from docforensic_common.exceptions.http import (
    BadRequestException,
    ConflictException,
    InternalServerErrorException,
    NotFoundException,
)
from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.temporal_scheduler import (
    build_advanced_schedule_spec,
    temporal_scheduler,
    validate_timezone,
)
from app.config import logger
from app.models.execution import WorkflowExecution
from app.models.workflow import Workflow
from app.models.workflow_schedule import WorkflowSchedule
from app.schemas.schedule import (
    ExecutionHistoryItem,
    NotificationConfig,
    ScheduleCreate,
    ScheduleOut,
    ScheduleUpdate,
    UpcomingRunsResponse,
)
from app.services.graph import validate_workflow_definition
from app.services.registry import registered_types


def to_schedule_out(sched: WorkflowSchedule) -> ScheduleOut:
    """Transform ORM WorkflowSchedule into ScheduleOut schema with nested notification."""
    notif: NotificationConfig | None = None
    if sched.notification_email:
        notif = NotificationConfig(
            email=sched.notification_email,
            on_success=sched.notify_on_success,
            on_failure=sched.notify_on_failure,
        )

    now_utc = datetime.now(timezone.utc)
    fallback_date = sched.created_at.date() if sched.created_at else now_utc.date()
    return ScheduleOut(
        id=sched.id or 0,
        schedule_name=sched.schedule_name,
        workflow_id=sched.workflow_id,
        workflow_version=sched.workflow_version or 1,
        schedule_type=sched.schedule_type or "ONCE",
        start_date=sched.start_date or fallback_date,
        end_date=sched.end_date,
        no_end_date=sched.no_end_date if sched.no_end_date is not None else False,
        selected_days=sched.selected_days,
        days_of_week=sched.selected_days,
        time_slots=sched.time_slots or [],
        timezone=sched.timezone,
        automatic_retry=sched.automatic_retry if sched.automatic_retry is not None else False,
        max_retries=sched.max_retries if sched.max_retries is not None else 3,
        notification=notif,
        notification_email=sched.notification_email,
        input_payload=sched.input_payload,
        status=sched.status,
        temporal_schedule_id=sched.temporal_schedule_id,
        last_execution_at=sched.last_execution_at,
        next_execution_at=sched.next_execution_at,
        created_at=sched.created_at or now_utc,
        updated_at=sched.updated_at or now_utc,
    )


async def get_schedule_or_404(db: AsyncSession, schedule_id: int) -> WorkflowSchedule:
    """Retrieve schedule by ID or raise NotFoundException."""
    try:
        result = await db.execute(
            select(WorkflowSchedule).where(WorkflowSchedule.id == schedule_id)
        )
        schedule = result.scalar_one_or_none()
    except SQLAlchemyError as exc:
        logger.exception("Database error while retrieving schedule: %s", schedule_id)
        raise InternalServerErrorException(
            message="Database error",
            detail="An error occurred while retrieving the schedule.",
        ) from exc

    if schedule is None:
        raise NotFoundException(
            message="Schedule not found",
            detail=f"Workflow schedule with ID '{schedule_id}' was not found.",
        )
    return schedule


async def create_schedule(
    db: AsyncSession,
    data: ScheduleCreate,
) -> ScheduleOut:
    """Create a new schedule in database and register with Temporal Schedule API."""
    # 1. Validate Workflow exists
    try:
        wf_result = await db.execute(
            select(Workflow).where(Workflow.id == data.workflow_id)
        )
        workflow = wf_result.scalar_one_or_none()
    except SQLAlchemyError as exc:
        logger.exception("Database error while checking workflow: %s", data.workflow_id)
        raise InternalServerErrorException(
            message="Database error",
            detail="An error occurred while validating the workflow.",
        ) from exc

    if workflow is None:
        raise NotFoundException(
            message="Workflow not found",
            detail=f"Workflow with ID '{data.workflow_id}' was not found.",
        )

    # 2. Validate version
    if data.workflow_version is not None and data.workflow_version > workflow.version:
        raise BadRequestException(
            message="Invalid workflow version",
            detail=f"Requested version {data.workflow_version} exceeds current workflow version {workflow.version}.",
        )
    actual_version = data.workflow_version or workflow.version

    # 3. Validate workflow definition graph
    try:
        validate_workflow_definition(workflow.workflow_json, registered_types())
    except Exception as exc:
        raise BadRequestException(
            message="Invalid workflow definition",
            detail=str(exc),
        ) from exc

    # 4. Validate timing, timezone and build Temporal Spec
    try:
        spec, state = build_advanced_schedule_spec(
            schedule_type=data.schedule_type,
            start_date=data.start_date,
            end_date=data.end_date,
            no_end_date=data.no_end_date,
            selected_days=data.selected_days,
            time_slots=data.time_slots,
            timezone_str=data.timezone,
        )
    except ValueError as exc:
        raise BadRequestException(
            message="Invalid schedule configuration",
            detail=str(exc),
        ) from exc

    # 5. Persist to DB with unique temporal_schedule_id
    temporal_schedule_id = f"sched_wf_{data.workflow_id}_{uuid.uuid4().hex[:12]}"

    notif_email = data.notification.email if data.notification else None
    notif_success = data.notification.on_success if data.notification else False
    notif_failure = data.notification.on_failure if data.notification else True

    schedule = WorkflowSchedule(
        schedule_name=data.schedule_name.strip(),
        workflow_id=data.workflow_id,
        workflow_version=actual_version,
        schedule_type=data.schedule_type,
        start_date=data.start_date,
        end_date=data.end_date,
        no_end_date=data.no_end_date,
        selected_days=data.selected_days,
        time_slots=data.time_slots,
        timezone=data.timezone,
        automatic_retry=data.automatic_retry,
        max_retries=data.max_retries,
        notification_email=notif_email,
        notify_on_success=notif_success,
        notify_on_failure=notif_failure,
        input_payload=data.input_payload,
        status="ACTIVE",
        temporal_schedule_id=temporal_schedule_id,
    )

    try:
        db.add(schedule)
        await db.flush()  # Populates schedule.id
    except IntegrityError as exc:
        await db.rollback()
        logger.exception("Integrity error while creating schedule: %s", exc)
        raise ConflictException(
            message="Duplicate schedule",
            detail="A schedule with this configuration already exists.",
        ) from exc
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.exception("Database error while creating schedule: %s", exc)
        raise InternalServerErrorException(
            message="Database error",
            detail="An error occurred while creating the schedule record.",
        ) from exc

    # 6. Create Temporal Schedule
    try:
        await temporal_scheduler.create_schedule(
            schedule_id=temporal_schedule_id,
            workflow_id=workflow.id,
            workflow_version=actual_version,
            workflow_definition=workflow.workflow_json,
            input_payload=data.input_payload,
            spec=spec,
            state=state,
            automatic_retry=data.automatic_retry,
            max_retries=data.max_retries,
            db_schedule_id=schedule.id,
        )
    except Exception as exc:
        await db.rollback()
        logger.exception("Failed to create Temporal schedule: %s", temporal_schedule_id)
        raise InternalServerErrorException(
            message="Temporal schedule creation failed",
            detail=f"Unable to register schedule with Temporal server: {exc}",
        ) from exc

    # 7. Optionally fetch next_execution_at
    try:
        desc_info = await temporal_scheduler.describe_schedule(temporal_schedule_id)
        if desc_info.info.next_action_times:
            schedule.next_execution_at = desc_info.info.next_action_times[0]
    except Exception as exc:
        logger.warning("Could not query next execution time from Temporal: %s", exc)

    await db.commit()
    await db.refresh(schedule)

    logger.info(
        "Workflow schedule created successfully",
        schedule_id=schedule.id,
        temporal_schedule_id=temporal_schedule_id,
        workflow_id=data.workflow_id,
    )
    return to_schedule_out(schedule)


async def list_schedules(
    db: AsyncSession,
    workflow_id: int | None = None,
    status: str | None = None,
    schedule_type: str | None = None,
) -> list[ScheduleOut]:
    """List schedules with optional filtering."""
    try:
        query = select(WorkflowSchedule).order_by(desc(WorkflowSchedule.created_at))
        if workflow_id is not None:
            query = query.where(WorkflowSchedule.workflow_id == workflow_id)
        if status is not None:
            query = query.where(WorkflowSchedule.status == status.upper())
        if schedule_type is not None:
            query = query.where(WorkflowSchedule.schedule_type == schedule_type.upper())

        result = await db.execute(query)
        schedules = list(result.scalars().all())
        return [to_schedule_out(s) for s in schedules]
    except SQLAlchemyError as exc:
        logger.exception("Database error while listing schedules: %s", exc)
        raise InternalServerErrorException(
            message="Database error",
            detail="An error occurred while fetching the schedules list.",
        ) from exc


async def get_schedule(
    db: AsyncSession,
    schedule_id: int,
) -> ScheduleOut:
    """Get schedule by ID, synchronizing latest execution metadata from Temporal."""
    schedule = await get_schedule_or_404(db, schedule_id)

    # Sync from Temporal if active
    try:
        desc_info = await temporal_scheduler.describe_schedule(schedule.temporal_schedule_id)
        if desc_info.info.next_action_times:
            schedule.next_execution_at = desc_info.info.next_action_times[0]
        if desc_info.info.recent_actions:
            schedule.last_execution_at = desc_info.info.recent_actions[-1].actual_time
        if desc_info.schedule.state.paused and schedule.status == "ACTIVE":
            schedule.status = "PAUSED"
        elif not desc_info.schedule.state.paused and schedule.status == "PAUSED":
            schedule.status = "ACTIVE"
        await db.commit()
        await db.refresh(schedule)
    except Exception as exc:
        logger.warning(
            "Temporal describe sync failed for schedule %s: %s",
            schedule.temporal_schedule_id,
            exc,
        )

    return to_schedule_out(schedule)


async def update_schedule(
    db: AsyncSession,
    schedule_id: int,
    data: ScheduleUpdate,
) -> ScheduleOut:
    """Update an existing schedule and synchronize changes to Temporal."""
    schedule = await get_schedule_or_404(db, schedule_id)

    # Validate workflow if changed
    new_workflow_id = data.workflow_id or schedule.workflow_id
    wf_result = await db.execute(select(Workflow).where(Workflow.id == new_workflow_id))
    workflow = wf_result.scalar_one_or_none()
    if workflow is None:
        raise NotFoundException(
            message="Workflow not found",
            detail=f"Workflow with ID '{new_workflow_id}' was not found.",
        )

    new_version = data.workflow_version or schedule.workflow_version
    new_name = data.schedule_name.strip() if data.schedule_name is not None else schedule.schedule_name
    new_type = data.schedule_type or schedule.schedule_type
    new_start_date = data.start_date if data.start_date is not None else schedule.start_date
    new_end_date = data.end_date if data.end_date is not None else schedule.end_date
    new_no_end_date = data.no_end_date if data.no_end_date is not None else schedule.no_end_date
    new_days = data.selected_days if data.selected_days is not None else schedule.selected_days
    new_slots = data.time_slots if data.time_slots is not None else schedule.time_slots
    new_timezone = data.timezone or schedule.timezone
    new_retry = data.automatic_retry if data.automatic_retry is not None else schedule.automatic_retry
    new_max_retries = data.max_retries if data.max_retries is not None else schedule.max_retries
    new_payload = data.input_payload if data.input_payload is not None else schedule.input_payload

    # Rebuild Temporal Spec
    try:
        spec, state = build_advanced_schedule_spec(
            schedule_type=new_type,
            start_date=new_start_date,
            end_date=new_end_date,
            no_end_date=new_no_end_date,
            selected_days=new_days,
            time_slots=new_slots,
            timezone_str=new_timezone,
        )
    except ValueError as exc:
        raise BadRequestException(
            message="Invalid schedule configuration",
            detail=str(exc),
        ) from exc

    # Update Temporal
    try:
        await temporal_scheduler.update_schedule(
            schedule_id=schedule.temporal_schedule_id,
            spec=spec,
            state=state,
            workflow_id=new_workflow_id,
            workflow_version=new_version,
            workflow_definition=workflow.workflow_json,
            input_payload=new_payload,
            automatic_retry=new_retry,
            max_retries=new_max_retries,
            db_schedule_id=schedule.id,
        )
    except Exception as exc:
        logger.exception("Failed to update Temporal schedule: %s", schedule.temporal_schedule_id)
        raise InternalServerErrorException(
            message="Temporal schedule update failed",
            detail=f"Unable to update schedule in Temporal: {exc}",
        ) from exc

    # Update DB fields
    schedule.workflow_id = new_workflow_id
    schedule.workflow_version = new_version
    schedule.schedule_name = new_name
    schedule.schedule_type = new_type
    schedule.start_date = new_start_date
    schedule.end_date = new_end_date
    schedule.no_end_date = new_no_end_date
    schedule.selected_days = new_days
    schedule.time_slots = new_slots
    schedule.timezone = new_timezone
    schedule.automatic_retry = new_retry
    schedule.max_retries = new_max_retries
    schedule.input_payload = new_payload

    if data.notification is not None:
        schedule.notification_email = data.notification.email
        schedule.notify_on_success = data.notification.on_success
        schedule.notify_on_failure = data.notification.on_failure

    try:
        desc_info = await temporal_scheduler.describe_schedule(schedule.temporal_schedule_id)
        if desc_info.info.next_action_times:
            schedule.next_execution_at = desc_info.info.next_action_times[0]
    except Exception:
        pass

    try:
        await db.commit()
        await db.refresh(schedule)
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.exception("Database error updating schedule: %s", exc)
        raise InternalServerErrorException(
            message="Database error",
            detail="Failed to persist schedule updates in database.",
        ) from exc

    return to_schedule_out(schedule)


async def pause_schedule(
    db: AsyncSession,
    schedule_id: int,
) -> ScheduleOut:
    """Pause an active schedule."""
    schedule = await get_schedule_or_404(db, schedule_id)
    if schedule.status == "PAUSED":
        raise ConflictException(
            message="Schedule already paused",
            detail=f"Schedule '{schedule_id}' is already in PAUSED state.",
        )

    try:
        await temporal_scheduler.pause_schedule(
            schedule.temporal_schedule_id,
            note=f"Schedule paused via API by user at {datetime.now(timezone.utc).isoformat()}",
        )
    except Exception as exc:
        logger.exception("Failed to pause Temporal schedule: %s", schedule.temporal_schedule_id)
        raise InternalServerErrorException(
            message="Temporal pause failed",
            detail=str(exc),
        ) from exc

    schedule.status = "PAUSED"
    try:
        await db.commit()
        await db.refresh(schedule)
    except SQLAlchemyError as exc:
        await db.rollback()
        raise InternalServerErrorException(message="Database error updating status", detail=str(exc)) from exc

    return to_schedule_out(schedule)


async def resume_schedule(
    db: AsyncSession,
    schedule_id: int,
) -> ScheduleOut:
    """Resume a paused schedule."""
    schedule = await get_schedule_or_404(db, schedule_id)
    if schedule.status == "ACTIVE":
        raise ConflictException(
            message="Schedule already active",
            detail=f"Schedule '{schedule_id}' is already in ACTIVE state.",
        )

    try:
        await temporal_scheduler.resume_schedule(
            schedule.temporal_schedule_id,
            note=f"Schedule resumed via API by user at {datetime.now(timezone.utc).isoformat()}",
        )
    except Exception as exc:
        logger.exception("Failed to resume Temporal schedule: %s", schedule.temporal_schedule_id)
        raise InternalServerErrorException(
            message="Temporal resume failed",
            detail=str(exc),
        ) from exc

    schedule.status = "ACTIVE"
    try:
        desc_info = await temporal_scheduler.describe_schedule(schedule.temporal_schedule_id)
        if desc_info.info.next_action_times:
            schedule.next_execution_at = desc_info.info.next_action_times[0]
    except Exception:
        pass

    try:
        await db.commit()
        await db.refresh(schedule)
    except SQLAlchemyError as exc:
        await db.rollback()
        raise InternalServerErrorException(message="Database error updating status", detail=str(exc)) from exc

    return to_schedule_out(schedule)


async def delete_schedule(
    db: AsyncSession,
    schedule_id: int,
) -> dict[str, Any]:
    """Delete a schedule from Temporal and mark as CANCELLED or delete in database."""
    schedule = await get_schedule_or_404(db, schedule_id)

    # Delete in Temporal first
    try:
        await temporal_scheduler.delete_schedule(schedule.temporal_schedule_id)
    except Exception as exc:
        logger.warning(
            "Could not delete schedule %s in Temporal (may have already completed): %s",
            schedule.temporal_schedule_id,
            exc,
        )

    # Delete in DB
    try:
        await db.delete(schedule)
        await db.commit()
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.exception("Database error deleting schedule: %s", exc)
        raise InternalServerErrorException(
            message="Database error",
            detail="Failed to delete schedule record from database.",
        ) from exc

    return {
        "status": "success",
        "message": f"Schedule '{schedule_id}' deleted successfully.",
        "schedule_id": schedule_id,
    }


async def trigger_schedule(
    db: AsyncSession,
    schedule_id: int,
) -> dict[str, Any]:
    """Manually trigger an immediate execution of a scheduled workflow."""
    schedule = await get_schedule_or_404(db, schedule_id)

    try:
        await temporal_scheduler.trigger_schedule(schedule.temporal_schedule_id)
    except Exception as exc:
        logger.exception("Failed to trigger Temporal schedule: %s", schedule.temporal_schedule_id)
        raise InternalServerErrorException(
            message="Temporal trigger failed",
            detail=f"Unable to trigger scheduled workflow: {exc}",
        ) from exc

    schedule.last_execution_at = datetime.now(timezone.utc)
    try:
        await db.commit()
        await db.refresh(schedule)
    except SQLAlchemyError:
        pass

    return {
        "status": "success",
        "message": f"Schedule '{schedule_id}' triggered successfully.",
        "schedule_id": schedule_id,
        "temporal_schedule_id": schedule.temporal_schedule_id,
    }


async def get_schedule_history(
    db: AsyncSession,
    schedule_id: int,
) -> list[ExecutionHistoryItem]:
    """Retrieve execution history for a schedule."""
    # Ensure schedule exists
    await get_schedule_or_404(db, schedule_id)

    try:
        result = await db.execute(
            select(WorkflowExecution)
            .where(WorkflowExecution.schedule_id == schedule_id)
            .order_by(desc(WorkflowExecution.started_at))
        )
        executions = result.scalars().all()

        history_items: list[ExecutionHistoryItem] = []
        for e in executions:
            history_items.append(
                ExecutionHistoryItem(
                    execution_id=e.execution_key,
                    schedule_id=e.schedule_id,
                    workflow_id=e.workflow_id,
                    scheduled_time=e.started_at,
                    started_at=e.started_at,
                    completed_at=e.completed_at,
                    status=e.status,
                    retry_count=0,
                    error_message=e.error,
                )
            )
        return history_items
    except SQLAlchemyError as exc:
        logger.exception("Database error retrieving execution history for schedule: %s", schedule_id)
        raise InternalServerErrorException(
            message="Database error",
            detail="An error occurred while fetching the schedule execution history.",
        ) from exc


async def get_upcoming_runs(
    db: AsyncSession,
    schedule_id: int,
    count: int = 5,
) -> UpcomingRunsResponse:
    """Retrieve next upcoming execution timestamps for a schedule."""
    schedule = await get_schedule_or_404(db, schedule_id)

    try:
        runs = await temporal_scheduler.get_upcoming_runs(schedule.temporal_schedule_id, count=count)
    except Exception as exc:
        logger.warning("Failed to query upcoming runs from Temporal: %s", exc)
        runs = []

    return UpcomingRunsResponse(
        schedule_id=schedule.id,
        timezone=schedule.timezone,
        upcoming_runs=runs,
    )
