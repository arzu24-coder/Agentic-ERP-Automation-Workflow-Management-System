"""Business logic for the activity catalog."""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity import WorkflowActivity
from app.models.email import EmailConnection
from app.schemas.activity import ActivityCreate

ACTIVITY_CONNECTION_MODELS = {
    "email_receive": EmailConnection,
    "email_send": EmailConnection,
    "outlook_email_receive": EmailConnection,
    "outlook_email_send": EmailConnection,
}


def populate_connection_fields(activity: WorkflowActivity) -> WorkflowActivity:
    """Attach the public fields of the activity's connection model."""
    connection_model = ACTIVITY_CONNECTION_MODELS.get(activity.activity_key)
    excluded_fields = {"id", "created_at", "updated_at"}
    activity.fields = (
        [column.name for column in connection_model.__table__.columns if column.name not in excluded_fields]
        if connection_model
        else []
    )
    return activity


async def list_activities(db: AsyncSession) -> list[WorkflowActivity]:
    """Return all active activity catalog entries."""
    result = await db.execute(
        select(WorkflowActivity)
        .where(WorkflowActivity.is_active.is_(True))
        .order_by(WorkflowActivity.id)
    )
    return [populate_connection_fields(activity) for activity in result.scalars().all()]


async def get_activity_by_key(db: AsyncSession, activity_key: str) -> WorkflowActivity:
    result = await db.execute(
        select(WorkflowActivity).where(WorkflowActivity.activity_key == activity_key)
    )
    activity = result.scalar_one_or_none()
    if not activity:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Activity not found")
    return populate_connection_fields(activity)


async def create_activity(db: AsyncSession, payload: ActivityCreate) -> WorkflowActivity:
    result = await db.execute(
        select(WorkflowActivity).where(WorkflowActivity.activity_key == payload.activity_key)
    )
    if result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Activity with key '{payload.activity_key}' already exists.",
        )

    activity = WorkflowActivity(**payload.model_dump())
    db.add(activity)
    await db.commit()
    await db.refresh(activity)
    return activity
