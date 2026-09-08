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

    # New connection activity.
    "email_connection": [
        "connection_id",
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

    # Gmail provider activities.
    # connection_id and provider are NOT shown here (backend-injected).
    "gmail_search": [
        "folder",
        "uid",
        "subject_contains",
        "from_email",
        "since",
        "before",
        "unseen",
        "has_attachment",
    ],
    "gmail_reply": [
        "folder",
        "uid",
        "subject_contains",
        "from_email",
        "comment",
        "reply_all",
    ],
    "gmail_forward": [
        "folder",
        "uid",
        "subject_contains",
        "from_email",
        "to",
        "comment",
    ],
    "gmail_move": [
        "folder",
        "uid",
        "subject_contains",
        "from_email",
        "dest_folder",
    ],
    "gmail_delete": [
        "folder",
        "uid",
        "subject_contains",
        "from_email",
        "hard",
    ],

    # S3 activities
    "s3_connection": [
        "connection_id",
    ],
    "s3_upload": [
        "object_key",
        "file_path",
        "content",
        "bucket_name",
        "content_type",
    ],
    "s3_download": [
        "object_key",
        "dest_path",
        "bucket_name",
    ],
    "s3_list_objects": [
        "prefix",
        "max_keys",
        "bucket_name",
    ],
    "s3_delete_object": [
        "object_key",
        "bucket_name",
    ],
    "s3_create_presigned_url": [
        "object_key",
        "expires_in",
        "client_method",
        "bucket_name",
    ],
    "s3_get_object": [
        "object_key",
        "bucket_name",
    ],
    "s3_copy_object": [
        "source_key",
        "dest_key",
        "source_bucket",
        "dest_bucket",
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