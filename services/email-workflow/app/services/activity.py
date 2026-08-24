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


ACTIVITY_STATIC_FIELDS: dict[str, list[str]] = {
    "attachment_selector": [
        "selection_mode",
        "filename_contains",
    ],
    "document_router": [],
}


def populate_activity_fields(
    activity: WorkflowActivity,
) -> WorkflowActivity:
    """Attach frontend fields for an activity."""

    connection_model = ACTIVITY_CONNECTION_MODELS.get(
        activity.activity_key
    )

    if connection_model:
        excluded_fields = {
            "id",
            "created_at",
            "updated_at",
        }

        activity.fields = [
            column.name
            for column in connection_model.__table__.columns
            if column.name not in excluded_fields
        ]

        return activity

    activity.fields = ACTIVITY_STATIC_FIELDS.get(
        activity.activity_key,
        [],
    )

    return activity


async def list_activities(
    db: AsyncSession,
) -> list[WorkflowActivity]:
    """Return all active activity catalog entries."""

    result = await db.execute(
        select(WorkflowActivity)
        .where(WorkflowActivity.is_active.is_(True))
        .order_by(WorkflowActivity.id)
    )

    return [
        populate_activity_fields(activity)
        for activity in result.scalars().all()
    ]


async def get_activity_by_key(
    db: AsyncSession,
    activity_key: str,
) -> WorkflowActivity:
    """Return one activity catalog entry."""

    result = await db.execute(
        select(WorkflowActivity)
        .where(
            WorkflowActivity.activity_key == activity_key
        )
    )

    activity = result.scalar_one_or_none()

    if not activity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Activity not found",
        )

    return populate_activity_fields(activity)


async def create_activity(
    db: AsyncSession,
    payload: ActivityCreate,
) -> WorkflowActivity:
    """Create a new activity catalog entry."""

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
                f"'{payload.activity_key}' already exists."
            ),
        )

    activity = WorkflowActivity(
        **payload.model_dump()
    )

    db.add(activity)

    await db.commit()
    await db.refresh(activity)

    return populate_activity_fields(activity)