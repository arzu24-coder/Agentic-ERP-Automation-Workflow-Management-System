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


ACTIVITY_STATIC_FIELDS: dict[
    str,
    list[str],
] = {

    # Connection activity — always created from real credential fields
    # (never a bare connection_id). Verified, then stored encrypted.
    "email_connection": [
        "connection_name",
        "email_address",
        "provider",
        "app_password",
    ],

    # Send email fields.
    "email_send": [
        "to",
        "subject",
        "body",
    ],

    # Receive email configuration.
    # connection_id and provider are NOT shown here.
    "email_receive": [
        "folder",
        "search",
        "attachment",
        "attachment_directory",
    ],

    "attachment_selector": [
        "selection_mode",
        "filename_contains",
    ],

    "document_router": [],

    # Mailbox action activities.
    # connection_id and provider are backend-injected, not shown here.
    "email_search": [
        "folder",
        "search",
    ],
    "email_reply": [
        "message_id",
        "body",
        "reply_all",
        "html",
    ],
    "email_forward": [
        "message_id",
        "to",
        "comment",
        "include_attachments",
    ],
    "email_move": [
        "message_id",
        "dest_folder",
        "folder",
    ],
    "email_delete": [
        "message_id",
        "folder",
        "hard",
    ],
}


def populate_activity_fields(
    activity: WorkflowActivity,
) -> WorkflowActivity:
    """Attach frontend fields for an activity."""

    activity.fields = (
        ACTIVITY_STATIC_FIELDS.get(
            activity.activity_key,
            [],
        )
    )

    return activity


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

    return [
        populate_activity_fields(activity)
        for activity in result.scalars().all()
    ]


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

    return populate_activity_fields(
        activity
    )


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

    return populate_activity_fields(
        activity
    )