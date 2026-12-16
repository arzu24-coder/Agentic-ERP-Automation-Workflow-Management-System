"""Dashboard API routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.dashboard import DashboardCountsOut
from app.services.dashboard import get_dashboard_counts

router = APIRouter(tags=["Dashboard"])


@router.get(
    "/counts",
    response_model=DashboardCountsOut,
    summary="Total workflows, projects, users and active (unpublished) projects",
)
async def dashboard_counts(db: AsyncSession = Depends(get_db)) -> DashboardCountsOut:
    """Return summary counts for the dashboard."""
    return await get_dashboard_counts(db)
