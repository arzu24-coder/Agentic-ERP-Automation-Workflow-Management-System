"""Business logic for the activity catalog."""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import WorkflowActivity
from docforensic_common.exceptions.http import InternalServerErrorException
from docforensic_common.exceptions.http import NotFoundException

#from app.schemas.activity import ActivityCreate, ActivityOut

logger = logging.getLogger(__name__)


async def list_activities(
    db: AsyncSession,
) -> list[WorkflowActivity]:
    """Return all active activities from the activity catalog."""

    try:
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

    except SQLAlchemyError:
        logger.exception(
            "Database error while retrieving activity list"
        )

        raise InternalServerErrorException(
            message="Unable to retrieve activities",
            detail="An error occurred while retrieving activities.",
        )


async def get_activity_by_key(
    db: AsyncSession,
    activity_key: str,
) -> WorkflowActivity:
    """Return an activity by its activity key."""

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