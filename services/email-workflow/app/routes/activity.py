# """Activity catalog routes for workflow-service."""

# from __future__ import annotations

# from fastapi import APIRouter, Depends, status
# from sqlalchemy.ext.asyncio import AsyncSession

# from app.db.session import get_db
# from app.models.activity import WorkflowActivity
# from app.schemas.activity import ActivityCreate, ActivityOut
# from app.services import activity as activity_service

# router = APIRouter(tags=["Activities"])


# @router.get("/", response_model=list[ActivityOut])
# async def list_activities(
#     db: AsyncSession = Depends(get_db),
# ) -> list[WorkflowActivity]:
#     """GET all active activities in the catalog (what the workflow engine can run)."""
#     return await activity_service.list_activities(db)


# @router.get("/{activity_key}", response_model=ActivityOut)
# async def get_activity(
#     activity_key: str,
#     db: AsyncSession = Depends(get_db),
# ) -> WorkflowActivity:
#     """GET a single activity catalog entry by its key."""
#     return await activity_service.get_activity_by_key(db, activity_key)


# @router.post("/", response_model=ActivityOut, status_code=status.HTTP_201_CREATED)
# async def create_activity(
#     payload: ActivityCreate,
#     db: AsyncSession = Depends(get_db),
# ) -> WorkflowActivity:
#     """Register a new activity type in the catalog."""
#     return await activity_service.create_activity(db, payload)



"""Activity workflow routes for workflow-service."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.activity import Activity
from app.schemas.activity import ActivityCreate, ActivityOut

router = APIRouter(tags=["Activities"])


@router.get("/", response_model=list[ActivityOut])
async def list_activities(
    db: AsyncSession = Depends(get_db),
) -> list[Activity]:
    """GET all workflow activities."""
    result = await db.execute(select(Activity).order_by(Activity.id))
    return list(result.scalars().all())



@router.post("/", response_model=ActivityOut, status_code=status.HTTP_201_CREATED)
async def create_activity(
    payload: ActivityCreate,
    db: AsyncSession = Depends(get_db),
) -> Activity:
    """Create a new workflow activity."""

    # Check for duplicate activity name
    result = await db.execute(
        select(Activity).where(Activity.activity_name == payload.activity_name)
    )
    existing_activity = result.scalar_one_or_none()

    if existing_activity:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Activity with name '{payload.activity_name}' already exists.",
        )

    activity = Activity(
        activity_name=payload.activity_name,
        get_url=payload.get_url,
        post_url=payload.post_url,
        fields=payload.fields,
    )

    db.add(activity)
    await db.commit()
    await db.refresh(activity)

    return activity