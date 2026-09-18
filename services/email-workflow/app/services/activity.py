<<<<<<< HEAD
"""Business logic for the activity catalog."""

from __future__ import annotations

import logging

from fastapi import (
    HTTPException,
    status,
)
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from docforensic_common.exceptions.http import InternalServerErrorException
from docforensic_common.exceptions.http import NotFoundException

from app.models.activity import WorkflowActivity
from app.schemas.activity import ActivityCreate

logger = logging.getLogger(__name__)

async def list_activities(
    db: AsyncSession,
) -> list[WorkflowActivity]:
    try:
        result = await db.execute(
            select(WorkflowActivity)
            .where(WorkflowActivity.is_active.is_(True))
            .order_by(WorkflowActivity.id)
        )

        activities = list(result.scalars().all())

    except SQLAlchemyError:
        logger.exception(
            "Database error while retrieving activity list"
        )

        raise InternalServerErrorException(
            message="Unable to retrieve activities",
            detail="An error occurred while retrieving activities.",
        )

    if not activities:
        raise NotFoundException(
            message="Activities not found",
            detail="No active activities were found.",
        )

    return activities



async def get_activity_by_key(
    db: AsyncSession,
    activity_key: str,
) -> WorkflowActivity:

    try:
        result = await db.execute(
            select(WorkflowActivity)
            .where(
                WorkflowActivity.activity_key == activity_key
            )
        )

        activity = result.scalar_one_or_none()

    except SQLAlchemyError:
        logger.exception(
            "Database error while retrieving activity: %s",
            activity_key,
        )

        raise InternalServerErrorException(
            message="Unable to retrieve activity",
            detail="An error occurred while retrieving the activity.",
        )

    if activity is None:
        raise NotFoundException(
            message="Activity not found",
            detail=f"Activity with key '{activity_key}' was not found.",
        )

    return activity


async def create_activity(
    db: AsyncSession,
    payload: ActivityCreate,
) -> WorkflowActivity:
    """Create a new activity in the activity catalog."""

    try:
        # Check whether the activity already exists.
        result = await db.execute(
            select(WorkflowActivity).where(
                WorkflowActivity.activity_key
                == payload.activity_key
            )
        )

        existing_activity = result.scalar_one_or_none()

        if existing_activity:
            raise ConflictException(
                message="Activity already exists",
                detail=(
                    f"Activity with key "
                    f"'{payload.activity_key}' "
                    f"already exists."
                ),
            )

        # Create the activity.
        activity = WorkflowActivity(
            **payload.model_dump()
        )

        db.add(activity)

        # Persist the activity.
        await db.commit()

        # Load generated fields from the database.
        await db.refresh(activity)

        return activity

    except ConflictException:
        # Re-raise the controlled business exception.
        raise

    except IntegrityError:
        # Handles database-level unique constraint violations.
        await db.rollback()

        logger.exception(
            "Integrity error while creating activity: %s",
            payload.activity_key,
        )

        raise ConflictException(
            message="Activity already exists",
            detail=(
                f"Activity with key "
                f"'{payload.activity_key}' "
                f"already exists."
            ),
        )

    except SQLAlchemyError:
        # Handles other database/SQLAlchemy errors.
        await db.rollback()

        logger.exception(
            "Database error while creating activity: %s",
            payload.activity_key,
        )

        raise InternalServerErrorException(
            message="Unable to create activity",
            detail="An error occurred while creating the activity.",
        )
=======
"""Business logic for the activity catalog."""

from __future__ import annotations

from fastapi import (
    HTTPException,
    status,
)
from sqlalchemy import delete as sql_delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import WorkflowActivity
from app.schemas.activity import (
    ActivityCreate,
    ActivityDeleteRequest,
    ActivityDeleteResponse,
)


async def list_activities(
    db: AsyncSession,
) -> list[WorkflowActivity]:

    result = await db.execute(
        select(WorkflowActivity)
        .where(
            WorkflowActivity.is_active.is_(True)
        )
        .order_by(
            WorkflowActivity.id
        )
    )

    return list(result.scalars().all())


async def get_activity_by_key(
    db: AsyncSession,
    activity_key: str,
) -> WorkflowActivity:

    result = await db.execute(
        select(WorkflowActivity)
        .where(
            WorkflowActivity.activity_key
            == activity_key
        )
    )

    activity = result.scalar_one_or_none()

    if not activity:

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Activity not found",
        )

    return activity


async def create_activity(
    db: AsyncSession,
    payload: ActivityCreate,
) -> WorkflowActivity:

    result = await db.execute(
        select(WorkflowActivity)
        .where(
            WorkflowActivity.activity_key
            == payload.activity_key
        )
    )

    if result.scalar_one_or_none():

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Activity with key "
                f"'{payload.activity_key}' "
                f"already exists."
            ),
        )

    activity = WorkflowActivity(
        **payload.model_dump()
    )

    db.add(activity)

    await db.commit()

    await db.refresh(activity)

    return activity


async def delete_activities_by_ids(
    db: AsyncSession,
    ids: list[int],
) -> ActivityDeleteResponse:
    """Delete one or multiple activities by their IDs in a single SQL delete operation.

    Handles single and batch deletion with graceful non-existing ID handling.
    """
    unique_ids = list(dict.fromkeys(ids))
    if not unique_ids:
        return ActivityDeleteResponse(
            status="success",
            message="No activities found for deletion",
            deleted_count=0,
            deleted_ids=[],
        )

    result = await db.execute(
        select(WorkflowActivity).where(WorkflowActivity.id.in_(unique_ids))
    )
    activities = list(result.scalars().all())

    if not activities:
        return ActivityDeleteResponse(
            status="success",
            message="No activities found for deletion",
            deleted_count=0,
            deleted_ids=[],
        )

    found_id_set = {act.id for act in activities}
    found_ids = [act_id for act_id in unique_ids if act_id in found_id_set]

    await db.execute(
        sql_delete(WorkflowActivity).where(WorkflowActivity.id.in_(found_ids))
    )
    await db.commit()

    return ActivityDeleteResponse(
        status="success",
        message="Activities deleted successfully",
        deleted_count=len(found_ids),
        deleted_ids=found_ids,
    )


# Alias for architecture diagram naming
delete_by_ids = delete_activities_by_ids
>>>>>>> arzu
