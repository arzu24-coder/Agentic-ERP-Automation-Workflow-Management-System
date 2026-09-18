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
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.activity import WorkflowActivity
from app.schemas.activity import ActivityCreate, ActivityOut
from app.services import activity as activity_service

router = APIRouter(tags=["Activities"])


@router.get("/", response_model=list[ActivityOut])
async def list_activities(
    db: AsyncSession = Depends(get_db),
) -> list[WorkflowActivity]:
    """GET all active activities in the catalog."""

    return await activity_service.list_activities(db)


@router.get("/{activity_key}", response_model=ActivityOut)
async def get_activity(
    activity_key: str,
    db: AsyncSession = Depends(get_db),
) -> WorkflowActivity:
    """GET a single activity catalog entry by its key."""

    return await activity_service.get_activity_by_key(
        db,
        activity_key,
    )


@router.post("/", response_model=ActivityOut, status_code=status.HTTP_201_CREATED)
async def create_activity(
    payload: ActivityCreate,
    db: AsyncSession = Depends(get_db),
) -> WorkflowActivity:
    """Register a new activity type in the catalog."""
    return await activity_service.create_activity(db, payload)



