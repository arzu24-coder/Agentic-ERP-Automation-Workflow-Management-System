"""Business logic for the activity catalog."""

from __future__ import annotations

from fastapi import (
    HTTPException,
    status,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import WorkflowActivity
from app.schemas.activity import ActivityCreate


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